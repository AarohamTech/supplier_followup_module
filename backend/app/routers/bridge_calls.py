"""`PUT /api/bridge/calls/{external_ref}`: Call Recording Sync pushes a call.

One request per recorded call, carrying the call, its English summary, mood,
sentiment, Marathi transcript and every task the AI found. Contract:
HCONNECT_HANDOFF.md §3. The storing rules live in `services/callsync_service`.

Machine-to-machine, like the ZanFlow bridge: authenticated by a shared secret in
`X-Webhook-Secret`, here `CALLSYNC_WEBHOOK_SECRET` (its own, so either side can
be rotated alone). Fails closed when it is unset.

**Which company.** Every other route reads the company from the JWT; this one
has none. The push says which company the person signed in to on the phone
(`owner.company_code`); failing that, the owner's pinned company, then
`CALLSYNC_COMPANY`, then the default company. The schema is bound in an *async*
dependency for the reason spelled out on `bridge.use_zanflow_company`.
"""
from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.tenant import reset_current_schema, set_current_schema
from ..database import SessionLocal, get_db
from ..models.company import Company
from ..models.user import User
from ..schemas.callsync import BridgeCallIn, BridgeCallOut
from ..services import callsync_service, company_service

log = logging.getLogger(__name__)


def require_callsync_secret(x_webhook_secret: str | None = Header(default=None)) -> None:
    expected = settings.CALLSYNC_WEBHOOK_SECRET
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Callsync secret not configured (set CALLSYNC_WEBHOOK_SECRET).",
        )
    if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook secret.",
        )


def _pinned_company_code(user_id: int) -> str | None:
    """Company code of a user pinned to one company (`users` is shared)."""
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None or user.company_id is None:
            return None
        company = db.get(Company, user.company_id)
        return company.code if company else None
    finally:
        db.close()


async def use_callsync_company(request: Request):
    code: str | None = None
    user_id = None
    try:
        body = await request.json()
        owner = body.get("owner") if isinstance(body, dict) else None
        if isinstance(owner, dict):
            code = str(owner.get("company_code") or "").strip() or None
            user_id = owner.get("hconnect_user_id")
    except Exception:  # noqa: BLE001 — a bad body is the handler's 422 to give
        pass
    if code is None and isinstance(user_id, int):
        code = await run_in_threadpool(_pinned_company_code, user_id)
    if code is None:
        code = (settings.CALLSYNC_COMPANY or "").strip() or None
    schema = company_service.get_schema_for_code(code)
    token = set_current_schema(schema)
    try:
        yield
    finally:
        reset_current_schema(token)


router = APIRouter(
    prefix="/api/bridge/calls",
    tags=["bridge"],
    dependencies=[Depends(require_callsync_secret), Depends(use_callsync_company)],
)


@router.put("/{external_ref}", response_model=BridgeCallOut, status_code=200)
def put_call(
    external_ref: str, payload: BridgeCallIn, db: Session = Depends(get_db)
) -> BridgeCallOut:
    """Create or update one call and its tasks, in one transaction. Idempotent."""
    if payload.external_ref != external_ref:
        raise HTTPException(
            status_code=422,
            detail="external_ref: the body's external_ref must match the URL",
        )
    try:
        result = callsync_service.upsert_call(db, payload)
        db.commit()
    except IntegrityError:
        # Two pushes of the same call raced and the other one created it first.
        # Run again: this time it is an update.
        db.rollback()
        result = callsync_service.upsert_call(db, payload)
        db.commit()
    if result["unmapped_owner"]:
        log.info("callsync: %s has no matching account; tasks left unassigned", external_ref)
    return BridgeCallOut(**result)
