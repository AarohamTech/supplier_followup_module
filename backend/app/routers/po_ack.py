"""PO acknowledgement endpoints.

Public (no login) — the signed link in PO follow-up mails:
  GET  /api/po-ack/{token}   → PO + acknowledgement status (read-only)
  POST /api/po-ack/{token}   → record the acknowledgement (idempotent)
  GET  /api/po-ack/{token}/materials    → the PO's lines + commitment state
  POST /api/po-ack/{token}/commitments  → committed dispatch dates, sent to the
                                          buyer for approval (same rules as the portal)
  POST /api/po-ack/{token}/accept-date  → YES to the date the buyer asked for on a
                                          rejection (approved at once)

The company schema comes from the signed token, never from a session, so these
routes work for a supplier who has never logged in.

Supplier portal (logged-in supplier, own POs only):
  GET  /api/portal/po-ack/{supplier_po_no}
  POST /api/portal/po-ack/{supplier_po_no}
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.deps import get_current_supplier
from ..core.tenant import use_company
from ..database import SessionLocal, get_db
from ..models.communication_task import CommunicationTask
from ..models.procurement import ProcurementRecord
from ..models.user import User
from ..schemas.portal import PortalCommitmentSubmit, PortalPoMaterial
from ..services import commitment_approval_service as commitment_svc
from ..services import communication_message_service as msg_service
from ..services import notification_service as notif
from ..services import po_ack_service

public_router = APIRouter(prefix="/api/po-ack", tags=["po-ack"])
portal_router = APIRouter(prefix="/api/portal/po-ack", tags=["po-ack"])


def _client_ip(request: Request) -> str | None:
    # Browser → Vercel rewrite → Cloudflare Tunnel → uvicorn: the first
    # X-Forwarded-For hop is the real client; CF-Connecting-IP is the proxy.
    for header in ("x-forwarded-for", "x-real-ip", "cf-connecting-ip"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
    return request.client.host if request.client else None


def _schema_or_404(token: str) -> str:
    try:
        return str(po_ack_service.verify_token(token)["s"])
    except po_ack_service.InvalidAckToken:
        raise HTTPException(404, "This acknowledgement link is not valid.")


@public_router.get("/{token}")
def public_status(token: str) -> dict[str, Any]:
    schema = _schema_or_404(token)
    with use_company(schema):
        db = SessionLocal()
        try:
            out = po_ack_service.status_by_token(db, token)
        finally:
            db.close()
    if not out["found"]:
        raise HTTPException(404, "This purchase order could not be found.")
    return out


@public_router.post("/{token}")
def public_acknowledge(token: str, request: Request) -> dict[str, Any]:
    schema = _schema_or_404(token)
    with use_company(schema):
        db = SessionLocal()
        try:
            out = po_ack_service.acknowledge_by_token(
                db, token,
                ip=_client_ip(request),
                user_agent=request.headers.get("user-agent"),
            )
        finally:
            db.close()
    if not out["found"]:
        raise HTTPException(404, "This purchase order could not be found.")
    return out


def _token_po(db: Session, token: str) -> tuple[str, str, list[str]]:
    """(supplier name, counter, every counter of the logical PO) for a signed
    link: only that supplier's own PO, whatever is sent in the body."""
    from .portal import _po_group_counters

    data = po_ack_service.verify_token(token)
    anchor, _records, _ref = po_ack_service.resolve_po(
        db,
        supplier_name=str(data["n"]),
        supplier_po_no=str(data.get("p") or "") or None,
        po_ref=str(data.get("r") or "") or None,
        record_id=data.get("i") if isinstance(data.get("i"), int) else None,
    )
    if anchor is None or not anchor.supplier_po_no:
        raise HTTPException(404, "This purchase order could not be found.")
    name = anchor.supplier_name or str(data["n"])
    counters = _po_group_counters(db, name, anchor.supplier_po_no)
    if not counters:
        raise HTTPException(404, "This purchase order could not be found.")
    return name, anchor.supplier_po_no, counters


@public_router.get("/{token}/materials", response_model=list[PortalPoMaterial])
def public_materials(token: str) -> list[PortalPoMaterial]:
    from .portal import _commitments_by_material, _materials_with_approval, _po_lines

    schema = _schema_or_404(token)
    with use_company(schema):
        db = SessionLocal()
        try:
            name, _counter, counters = _token_po(db, token)
            rows = _po_lines(db, name, counters)
            commits = _commitments_by_material(db, counters, name)
            return _materials_with_approval(db, rows, commits)
        finally:
            db.close()


@public_router.post("/{token}/commitments", response_model=list[PortalPoMaterial])
def public_commitments(token: str, payload: PortalCommitmentSubmit) -> list[PortalPoMaterial]:
    """Committed dispatch dates from the no-login link. Each changed date becomes
    a PENDING request the buyer approves, exactly like the supplier portal."""
    from .portal import save_commitments

    schema = _schema_or_404(token)
    with use_company(schema):
        db = SessionLocal()
        try:
            name, counter, counters = _token_po(db, token)
            if not po_ack_service.status_by_token(db, token).get("acknowledged"):
                raise HTTPException(409, "Please acknowledge the PO first, then enter the dates.")
            return save_commitments(
                db, name=name, counters=counters, supplier_po_no=counter,
                items=payload.items, user=None,
                supplier_id=msg_service.resolve_supplier_id_by_name(db, name),
                source="LINK", requested_by=f"{name} (email link)"[:200],
            )
        finally:
            db.close()


class AcceptDateIn(BaseModel):
    procurement_record_id: int


@public_router.post("/{token}/accept-date", response_model=list[PortalPoMaterial])
def public_accept_date(token: str, payload: AcceptDateIn) -> list[PortalPoMaterial]:
    """YES: the supplier can dispatch by the date the buyer asked for when
    rejecting. Saved and approved at once — nothing else to fill in."""
    from .portal import _commitments_by_material, _materials_with_approval, _po_lines

    schema = _schema_or_404(token)
    with use_company(schema):
        db = SessionLocal()
        try:
            name, counter, counters = _token_po(db, token)
            if not po_ack_service.status_by_token(db, token).get("acknowledged"):
                raise HTTPException(409, "Please acknowledge the PO first.")
            rec = db.get(ProcurementRecord, payload.procurement_record_id)
            if (
                rec is None
                or rec.supplier_po_no not in counters
                or (rec.supplier_name or "").upper() != (name or "").upper()
            ):
                raise HTTPException(404, "This material is not on your PO.")
            try:
                req = commitment_svc.accept_asked_date(
                    db, rec,
                    supplier_id=msg_service.resolve_supplier_id_by_name(db, name),
                    requested_by=f"{name} (email link)"[:200],
                )
            except commitment_svc.CommitmentError as e:
                db.rollback()
                raise HTTPException(400, str(e))
            # The buyer's "Date rejected — call the supplier" task is answered.
            for task in db.query(CommunicationTask).filter(
                CommunicationTask.procurement_record_id == rec.id,
                CommunicationTask.title.like("Date rejected:%"),
                CommunicationTask.status != "DONE",
            ):
                task.status = "DONE"
            db.commit()
            notif.safe(
                notif.notify_po_owners, db,
                type="COMMITMENT_APPROVAL",
                title=f"{name} accepted the date you asked for",
                body=f"PO {rec.po_short_ref or counter}: {rec.material_name} — {req.proposed_date:%d %b %Y} (approved)",
                link="/commitment-approvals",
                supplier_id=req.supplier_id,
                supplier_po_no=counter,
            )
            rows = _po_lines(db, name, counters)
            commits = _commitments_by_material(db, counters, name)
            return _materials_with_approval(db, rows, commits)
        finally:
            db.close()


def _owned_po(db: Session, user: User, supplier_po_no: str):
    # Reuse the portal's own ownership + visibility rules.
    from .portal import _po_is_owned, _supplier_name

    name = _supplier_name(db, user)
    rec = _po_is_owned(db, name, supplier_po_no)
    if rec is None:
        raise HTTPException(404, "PO not found for your account")
    return rec


@portal_router.get("/{supplier_po_no}")
def portal_status(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _owned_po(db, user, supplier_po_no)
    _anchor, _records, ref = po_ack_service.resolve_po(
        db, supplier_name=rec.supplier_name or "", supplier_po_no=rec.supplier_po_no,
        po_ref=rec.po_short_ref, record_id=rec.id,
    )
    row = po_ack_service.find_ack(db, rec.supplier_name, rec.supplier_po_no, ref)
    return {"po_ref": ref or rec.supplier_po_no, **po_ack_service.ack_out(row)}


@portal_router.post("/{supplier_po_no}")
def portal_acknowledge(
    supplier_po_no: str,
    request: Request,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rec = _owned_po(db, user, supplier_po_no)
    row, created, info = po_ack_service.acknowledge(
        db,
        supplier_name=rec.supplier_name or "",
        supplier_po_no=rec.supplier_po_no,
        po_ref=rec.po_short_ref,
        record_id=rec.id,
        via="portal",
        ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
        user_id=user.id,
    )
    if row is None:
        raise HTTPException(404, "PO not found for your account")
    return {"created": created, "po_ref": info["display_ref"], **po_ack_service.ack_out(row)}
