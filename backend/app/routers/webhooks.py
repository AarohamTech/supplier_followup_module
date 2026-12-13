"""Webhook router for invoking mail workers from external systems.

Machine-to-machine: every call must present the shared secret in the
`X-Webhook-Secret` header, matched against `settings.WEBHOOK_SECRET`. If no
secret is configured the endpoints fail closed (reject all calls).
"""
from __future__ import annotations

import hmac
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.config import settings
from ..database import get_db
from ..services import po_cancel_service
from ..workers import mail_fetch_worker, mail_send_worker

log = logging.getLogger(__name__)


def require_webhook_secret(x_webhook_secret: str | None = Header(default=None)) -> None:
    expected = settings.WEBHOOK_SECRET
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook secret not configured (set WEBHOOK_SECRET).",
        )
    if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook secret.",
        )


router = APIRouter(
    prefix="/api/webhooks",
    tags=["webhooks"],
    dependencies=[Depends(require_webhook_secret)],
)


def _summarize_fetch_result(result: dict[str, Any]) -> dict[str, Any]:
    processed = result.get("processed") or []
    matched_supplier_count = sum(1 for row in processed if row.get("supplier_id") is not None)
    matched_procurement_count = sum(
        1 for row in processed if row.get("procurement_record_id") is not None
    )
    skipped_count = sum(1 for row in processed if row.get("skipped"))
    status_change_count = sum(1 for row in processed if row.get("status_change_applied"))

    return {
        "enabled": result.get("enabled", False),
        "protocol": result.get("protocol"),
        "fetched": result.get("fetched", 0),
        "processed_count": len(processed),
        "skipped_count": skipped_count,
        "matched_supplier_count": matched_supplier_count,
        "matched_procurement_count": matched_procurement_count,
        "status_change_applied_count": status_change_count,
        "error": result.get("error"),
        "sample": processed[:5],
    }


@router.post("/mail-fetch")
def trigger_mail_fetch(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    """Trigger the mailbox fetch worker. Safe when MAIL_INBOX_ENABLED=false."""
    return mail_fetch_worker.fetch_supplier_mails(limit=limit)


@router.post("/mail-fetch/test")
def test_mail_fetch(limit: int = Query(5, ge=1, le=50)) -> dict[str, Any]:
    """Run the mailbox fetch worker and return a compact testing summary."""
    result = mail_fetch_worker.fetch_supplier_mails(limit=limit)
    return _summarize_fetch_result(result)


@router.post("/mail-send")
def trigger_mail_send(limit: int = Query(25, ge=1, le=500)) -> dict[str, Any]:
    """Trigger the SMTP send worker for any READY outgoing messages.

    Safe when SMTP_ENABLED=false.
    """
    return mail_send_worker.send_ready_messages(limit=limit)


@router.post("/mail-send/test")
def test_mail_send() -> dict[str, Any]:
    """Validate SMTP connectivity and credentials without sending a message."""
    return mail_send_worker.test_smtp_connection()


class PoCancelDecisionLine(BaseModel):
    LineId: int
    Status: str  # APPROVED | REJECTED
    Remark: str | None = None


class PoCancelConfirmIn(BaseModel):
    """ERP decision on a cancel request we sent (docs/PO_CANCEL_ERP_API_v2.md)."""
    RequestId: str = Field(min_length=1, max_length=40)
    ErpRequestNo: str | None = None
    ActionBy: str | None = None
    ActionAt: datetime | None = None
    Lines: list[PoCancelDecisionLine] = Field(min_length=1)


def _apply_decision(db: Session, payload: PoCancelConfirmIn) -> dict[str, Any]:
    return po_cancel_service.apply_erp_decision(
        db,
        request_id=payload.RequestId,
        lines=[ln.model_dump() for ln in payload.Lines],
        erp_request_no=payload.ErpRequestNo,
        action_by=payload.ActionBy,
        action_at=payload.ActionAt,
    )


@router.post("/po-cancel-confirm")
def po_cancel_confirm(payload: PoCancelConfirmIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """ERP approval / rejection of a PO cancel request, per line.

    APPROVED -> the line is Cancelled; REJECTED -> the line shows the ERP's
    reason and returns to normal. The request is looked up by RequestId in the
    default company first, then in every other active company's schema.
    """
    try:
        try:
            return _apply_decision(db, payload)
        except LookupError:
            pass
        from ..core.tenant import use_company
        from ..database import SessionLocal
        from ..services import company_service

        schemas = [
            c.schema_name for c in company_service.list_active(db)
            if c.schema_name and c.schema_name != "public"
        ]
        for schema in schemas:
            with use_company(schema), SessionLocal() as cdb:
                try:
                    return _apply_decision(cdb, payload)
                except LookupError:
                    continue
    except po_cancel_service.CancelRequestError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    raise HTTPException(404, f"Unknown RequestId {payload.RequestId}")
