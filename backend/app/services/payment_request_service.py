"""Payment requests + the Account Department workflow (single source of truth).

Requester side (staff user, or employee-portal login for their own POs):
    create (DRAFT) → edit → submit → [correction] → edit → resubmit

Account side (role `account`, or admin):
    verify supplier / PO / amount / documents + GST → mark verified
    → approve (approved amount kept separate) | reject (reason) | request correction
    → payment: initiate → record payments (partial allowed) → PAID | FAILED

Rules enforced here (routers only translate errors to HTTP):
  * Nothing is ever auto-verified: every check, GST included, is set by a person.
  * "Mark verified" needs all four checks + GST verified.
  * Approval needs a verified request, records the approver + time, and never
    touches the requested amount (approved amount ≤ requested amount).
  * Reject needs a reason; correction needs remarks; a rejected request can only
    move again through an explicit, audited reopen.
  * Approval is not payment: money is only "paid" once a payment row with a
    reference is recorded; PAID means paid amount == approved amount.
  * Every change writes a PaymentRequestEvent in the same transaction, and the
    row's optimistic-lock version turns a concurrent double-action into a 409.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from sqlalchemy import func, or_, select, true
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ..core.account_kind import account_user_clause, is_account_user, is_employee_account
from ..core.tenant import get_current_schema
from ..models.message_attachment import MessageAttachment
from ..models.payment_request import (
    CHECK_KEYS,
    CHECK_STATUSES,
    DOC_KINDS,
    GST_STATUSES,
    PaymentRequest,
    PaymentRequestEvent,
    PaymentRequestPayment,
)
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.user import User
from . import company_service, notification_service

log = logging.getLogger(__name__)

PR = PaymentRequest

# Stages a request is "open" in (still work for the Account Department).
OPEN_STAGES = (
    "NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED", "APPROVAL_PENDING", "APPROVED", "PAYMENT_PROCESSING",
)
# Stages where the account team may still change checks / GST.
VERIFYING_STAGES = ("NEW", "IN_VERIFICATION", "APPROVAL_PENDING")
# Stages from which a request may be rejected (nothing paid yet).
REJECTABLE_STAGES = ("NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED", "APPROVAL_PENDING", "APPROVED")
# Stages the requester may still edit / upload into.
REQUESTER_EDITABLE = ("DRAFT", "CORRECTION_REQUIRED")
BEFORE_APPROVAL = ("NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED", "APPROVAL_PENDING")

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
MAX_AMOUNT = Decimal("999999999999.99")
CENT = Decimal("0.01")


# ── Errors ────────────────────────────────────────────────────────────────────
class PaymentRequestError(ValueError):
    """A request the workflow refuses. `status_code` is what the router returns."""

    status_code = 400


class NotFoundError(PaymentRequestError):
    status_code = 404


class ForbiddenError(PaymentRequestError):
    status_code = 403


class ConflictError(PaymentRequestError):
    status_code = 409


# ── Small helpers ─────────────────────────────────────────────────────────────
def _now() -> datetime:
    return datetime.utcnow()


def _actor(user: Optional[User]) -> Optional[str]:
    if user is None:
        return None
    return (user.full_name or user.username or user.email or f"user {user.id}")[:255]


def _actor_kind(user: User) -> str:
    if is_account_user(user):
        return "account"
    if is_employee_account(user):
        return "employee"
    return "admin" if user.role == "admin" else "staff"


def _clean(text: Any, limit: int = 4000) -> Optional[str]:
    if text is None:
        return None
    s = str(text).strip()
    return s[:limit] or None


def _require_text(text: Any, what: str) -> str:
    s = _clean(text)
    if not s:
        raise PaymentRequestError(f"{what} is required.")
    return s


def money(value: Any, what: str = "Amount") -> Decimal:
    try:
        d = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        raise PaymentRequestError(f"{what} must be a number.")
    if not d.is_finite() or d <= 0:
        raise PaymentRequestError(f"{what} must be greater than zero.")
    if d > MAX_AMOUNT:
        raise PaymentRequestError(f"{what} is too large.")
    return d


def _dec(v: Any) -> Decimal:
    return Decimal(str(v or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _f(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _aware(obj: Any) -> Any:
    """Mark stored (naive, UTC) datetimes as UTC on the way out, so the browser
    shows them in local time — the app's convention (see po_ack_service)."""
    if isinstance(obj, datetime):
        return obj if obj.tzinfo else obj.replace(tzinfo=timezone.utc)
    if isinstance(obj, dict):
        return {k: _aware(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_aware(v) for v in obj]
    return obj


def _ist(dt: Any) -> Any:
    """UTC → India time, naive, for Excel cells (openpyxl can't store tz)."""
    if not isinstance(dt, datetime):
        return dt
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Kolkata")
    except Exception:  # noqa: BLE001 — no tzdata on the host
        tz = timezone(timedelta(hours=5, minutes=30))
    return dt.replace(tzinfo=timezone.utc).astimezone(tz).replace(tzinfo=None, microsecond=0)


def normalize_gstin(value: Any) -> Optional[str]:
    s = _clean(value, 20)
    return s.replace(" ", "").upper() if s else None


def validate_gstin(value: Optional[str]) -> None:
    """Format check only (15 chars, GSTIN pattern). This is NOT verification —
    the Account Department marks GST verified by hand."""
    if value and not GSTIN_RE.match(value):
        raise PaymentRequestError(
            "Supplier GST number must be a valid 15-character GSTIN (e.g. 27ABCDE1234F1Z5)."
        )


def compute_stage(r: PaymentRequest) -> str:
    if r.submitted_at is None:
        return "DRAFT"
    if r.approval_status == "REJECTED":
        return "REJECTED"
    if r.payment_status == "PAID":
        return "COMPLETED"
    if r.payment_status in ("PAYMENT_INITIATED", "PARTIALLY_PAID", "FAILED"):
        return "PAYMENT_PROCESSING"
    if r.approval_status == "APPROVED":
        return "APPROVED"
    if r.verification_status == "CORRECTION_REQUIRED":
        return "CORRECTION_REQUIRED"
    if r.verification_status == "VERIFIED":
        return "APPROVAL_PENDING"
    if r.verification_status == "IN_REVIEW":
        return "IN_VERIFICATION"
    return "NEW"


def _blank_checks() -> dict[str, dict[str, Any]]:
    return {k: {"status": "PENDING", "remarks": None, "by": None, "by_user_id": None, "at": None} for k in CHECK_KEYS}


def checks_of(r: PaymentRequest) -> dict[str, dict[str, Any]]:
    base = _blank_checks()
    for k, v in (r.checks or {}).items():
        if k in base and isinstance(v, dict):
            base[k].update(v)
            at = base[k].get("at")
            if isinstance(at, str) and at and not at.endswith("Z") and "+" not in at[10:]:
                base[k]["at"] = at + "Z"  # stored UTC without a marker
    return base


def _event(
    db: Session,
    r: PaymentRequest,
    user: Optional[User],
    action: str,
    *,
    field: Optional[str] = None,
    from_status: Optional[str] = None,
    to_status: Optional[str] = None,
    remarks: Optional[str] = None,
    amount: Optional[Decimal] = None,
) -> None:
    db.add(
        PaymentRequestEvent(
            payment_request_id=r.id,
            action=action,
            field=field,
            from_status=from_status,
            to_status=to_status,
            remarks=remarks,
            amount=amount,
            actor_user_id=user.id if user else None,
            actor_name=_actor(user) if user else "System",
            actor_kind=_actor_kind(user) if user else "system",
        )
    )


def _restage(db: Session, r: PaymentRequest, user: Optional[User]) -> None:
    """Recompute the stored stage; log the move when it changes."""
    new = compute_stage(r)
    if new != r.stage:
        _event(db, r, user, "STAGE", field="stage", from_status=r.stage, to_status=new)
        r.stage = new


def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise ConflictError("This request was just changed by someone else. Reload it and try again.")


def _current_company(db: Session) -> tuple[Optional[str], Optional[str]]:
    try:
        c = company_service.get_by_schema(db, get_current_schema()) or company_service.get_default(db)
    except Exception:  # noqa: BLE001
        c = None
    if c is None:
        return None, None
    return c.code, c.display_name


# ── Loading / locking ─────────────────────────────────────────────────────────
def get(db: Session, request_id: int) -> PaymentRequest:
    r = db.get(PR, request_id)
    if r is None:
        raise NotFoundError("Payment request not found.")
    return r


def get_for_update(db: Session, request_id: int, expected_version: Optional[int] = None) -> PaymentRequest:
    """Load a request for a state change: row lock on Postgres, plus the
    optimistic version check the client sends (the version it was looking at)."""
    stmt = select(PR).where(PR.id == request_id)
    if db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    r = db.scalar(stmt)
    if r is None:
        raise NotFoundError("Payment request not found.")
    if expected_version is not None and r.version != expected_version:
        raise ConflictError("This request was changed by someone else. Reload it and try again.")
    return r


def get_own(db: Session, user: User, request_id: int, *, for_update: bool = False,
            expected_version: Optional[int] = None) -> PaymentRequest:
    r = get_for_update(db, request_id, expected_version) if for_update else get(db, request_id)
    if r.requested_by_user_id != user.id:
        # Same answer as "missing": a requester can't probe other people's ids.
        raise NotFoundError("Payment request not found.")
    return r


# ── PO lookup (requester scope) ──────────────────────────────────────────────
def _po_scope_clause(db: Session, user: User):
    R = ProcurementRecord
    if is_employee_account(user):
        return R.owner_emp_code == user.emp_code
    from . import staff_scope

    scope = staff_scope.for_user(db, user)
    return true() if scope is None else scope.record_clause(R)


def _po_lines(db: Session, supplier_name: Optional[str], supplier_po_no: str, extra=None) -> list[ProcurementRecord]:
    R = ProcurementRecord
    stmt = select(R).where(R.supplier_po_no == supplier_po_no)
    if supplier_name:
        stmt = stmt.where(func.upper(func.trim(R.supplier_name)) == supplier_name.strip().upper())
    if extra is not None:
        stmt = stmt.where(extra)
    return list(db.scalars(stmt.order_by(R.id)).all())


def _po_summary(lines: list[ProcurementRecord]) -> dict[str, Any]:
    first = lines[0]
    materials = []
    for ln in lines:
        name = (ln.material_name or "").strip()
        if name and name not in materials:
            materials.append(name)
    value = Decimal(0)
    has_value = False
    for ln in lines:
        if ln.quantity is not None and ln.rate is not None:
            value += Decimal(str(ln.quantity)) * Decimal(str(ln.rate))
            has_value = True
    lead = [ln.lead_time for ln in lines if ln.lead_time is not None]
    return {
        "supplier_po_no": first.supplier_po_no,
        "po_no": first.po_no,
        "supplier_name": first.supplier_name,
        "customer_name": next((ln.customer_name for ln in lines if ln.customer_name), None),
        "materials": materials,
        "line_count": len(lines),
        "po_value": float(value.quantize(CENT)) if has_value else None,
        "lead_time_days": max(lead) if lead else None,
        "procurement_record_id": first.id,
    }


def search_pos(db: Session, user: User, q: Optional[str], limit: int = 20) -> list[dict[str, Any]]:
    """POs the requester may raise a payment request against, grouped per
    (supplier, PO counter) — the CRM counter alone is recycled across suppliers."""
    R = ProcurementRecord
    stmt = select(R.supplier_name, R.supplier_po_no).where(_po_scope_clause(db, user))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(R.supplier_po_no.ilike(like), R.po_no.ilike(like), R.supplier_name.ilike(like),
                              R.customer_name.ilike(like), R.material_name.ilike(like)))
    pairs = db.execute(
        stmt.group_by(R.supplier_name, R.supplier_po_no).order_by(func.max(R.id).desc()).limit(limit)
    ).all()
    out = []
    for name, po in pairs:
        lines = _po_lines(db, name, po)
        if lines:
            out.append(_po_summary(lines))
    return out


def _resolve_po(db: Session, user: User, supplier_po_no: str, supplier_name: Optional[str]) -> list[ProcurementRecord]:
    po = (supplier_po_no or "").strip()
    if not po:
        raise PaymentRequestError("Select a PO.")
    lines = _po_lines(db, supplier_name, po, _po_scope_clause(db, user))
    if not lines:
        raise PaymentRequestError("PO not found, or it is not one of your POs.")
    names = {(ln.supplier_name or "").strip().upper() for ln in lines}
    if len(names) > 1:
        raise PaymentRequestError("This PO number belongs to more than one supplier — select the supplier too.")
    return lines


def _supplier_id(db: Session, name: Optional[str]) -> Optional[int]:
    if not name:
        return None
    return db.scalar(
        select(SupplierMaster.id).where(func.upper(func.trim(SupplierMaster.supplier_name)) == name.strip().upper())
    )


# ── Requester actions ─────────────────────────────────────────────────────────
def _apply_requester_fields(db: Session, user: User, r: PaymentRequest, data: dict[str, Any]) -> None:
    if "supplier_po_no" in data and data["supplier_po_no"] is not None:
        lines = _resolve_po(db, user, data["supplier_po_no"], data.get("supplier_name"))
        summ = _po_summary(lines)
        r.procurement_record_id = summ["procurement_record_id"]
        r.supplier_po_no = summ["supplier_po_no"]
        r.po_no = summ["po_no"]
        r.supplier_name = summ["supplier_name"]
        r.supplier_id = _supplier_id(db, summ["supplier_name"])
        r.customer_name = summ["customer_name"]
        if not _clean(data.get("material_description")) and not r.material_description:
            r.material_description = "; ".join(summ["materials"])[:4000] or None
        if data.get("delivery_days") is None and r.delivery_days is None:
            r.delivery_days = summ["lead_time_days"]
    if "supplier_gst_number" in data:
        gst = normalize_gstin(data.get("supplier_gst_number"))
        validate_gstin(gst)
        r.supplier_gst_number = gst
    if _clean(data.get("material_description")):
        r.material_description = _clean(data.get("material_description"))
    if data.get("delivery_days") is not None:
        try:
            days = int(data["delivery_days"])
        except (TypeError, ValueError):
            raise PaymentRequestError("Delivery days must be a whole number.")
        if days < 0 or days > 3650:
            raise PaymentRequestError("Delivery days must be between 0 and 3650.")
        r.delivery_days = days
    if data.get("requested_amount") is not None:
        r.requested_amount = money(data["requested_amount"], "Requested amount")
    if "request_remarks" in data:
        r.request_remarks = _clean(data.get("request_remarks"))


def _check_ready_to_submit(r: PaymentRequest) -> None:
    if not r.supplier_po_no:
        raise PaymentRequestError("Select a PO before submitting.")
    if r.requested_amount is None:
        raise PaymentRequestError("Enter the requested amount before submitting.")
    if not r.supplier_gst_number:
        raise PaymentRequestError("Enter the supplier GST number before submitting.")
    if not r.material_description:
        raise PaymentRequestError("Enter the material description before submitting.")


def _check_duplicate(db: Session, r: PaymentRequest) -> None:
    """Refuse a second open request for the same supplier PO and amount (double
    submit, or the same bill raised twice)."""
    dup = db.scalar(
        select(PR.request_no).where(
            PR.id != r.id,
            PR.supplier_po_no == r.supplier_po_no,
            func.upper(func.coalesce(PR.supplier_name, "")) == (r.supplier_name or "").upper(),
            PR.requested_amount == r.requested_amount,
            PR.stage.in_(OPEN_STAGES),
        ).limit(1)
    )
    if dup:
        raise ConflictError(
            f"An open payment request ({dup}) already exists for this PO and amount."
        )


def create(db: Session, user: User, data: dict[str, Any], *, submit: bool = False) -> PaymentRequest:
    if data.get("supplier_po_no") in (None, ""):
        raise PaymentRequestError("Select a PO.")
    if data.get("requested_amount") in (None, ""):
        raise PaymentRequestError("Requested amount is required.")
    code, name = _current_company(db)
    r = PaymentRequest(
        requested_by_user_id=user.id,
        requested_by_name=_actor(user),
        requested_by_kind="employee" if is_employee_account(user) else "staff",
        requester_emp_code=user.emp_code,
        company_code=code,
        company_name=name,
        supplier_po_no="",
        requested_amount=Decimal(0),
        checks=_blank_checks(),
        stage="DRAFT",
    )
    _apply_requester_fields(db, user, r, data)
    db.add(r)
    db.flush()
    r.request_no = f"PR-{r.id:05d}"
    _event(db, r, user, "CREATED", field="stage", to_status="DRAFT", amount=_dec(r.requested_amount))
    if submit:
        _submit(db, user, r)
    _commit(db)
    if submit:
        _notify_submitted(db, r, resubmitted=False)
    return r


def update_own(db: Session, user: User, request_id: int, data: dict[str, Any], version: Optional[int]) -> PaymentRequest:
    r = get_own(db, user, request_id, for_update=True, expected_version=version)
    if r.stage not in REQUESTER_EDITABLE:
        raise PaymentRequestError("Only a draft or a request sent back for correction can be edited.")
    before = _dec(r.requested_amount)
    _apply_requester_fields(db, user, r, data)
    after = _dec(r.requested_amount)
    _event(db, r, user, "EDITED", remarks="Request details updated",
           amount=after if after != before else None)
    _commit(db)
    return r


def _submit(db: Session, user: User, r: PaymentRequest) -> bool:
    """Shared by create(submit=True) and submit(). Returns True for a resubmission."""
    _check_ready_to_submit(r)
    _check_duplicate(db, r)
    resubmitted = r.stage == "CORRECTION_REQUIRED"
    if resubmitted:
        # Fresh review of the corrected request: nothing carried over as verified.
        r.checks = _blank_checks()
        r.gst_status = "PENDING"
        r.gst_checked_by = r.gst_checked_by_user_id = r.gst_checked_at = None
        r.verification_status = "PENDING"
        r.verified_by = r.verified_by_user_id = r.verified_at = None
        r.approval_status = "PENDING"
        r.resubmission_count = (r.resubmission_count or 0) + 1
        _event(db, r, user, "RESUBMITTED", field="verification", from_status="CORRECTION_REQUIRED",
               to_status="PENDING", amount=_dec(r.requested_amount))
    else:
        r.submitted_at = _now()
        _event(db, r, user, "SUBMITTED", amount=_dec(r.requested_amount))
        if r.assigned_to_user_id is None:
            target = _least_loaded_account_user(db)
            if target is not None:
                _set_assignee(db, r, None, target, auto=True)
    _restage(db, r, user)
    return resubmitted


def submit(db: Session, user: User, request_id: int, version: Optional[int]) -> PaymentRequest:
    r = get_own(db, user, request_id, for_update=True, expected_version=version)
    if r.stage not in REQUESTER_EDITABLE:
        raise ConflictError("This request has already been submitted.")
    resubmitted = _submit(db, user, r)
    _commit(db)
    _notify_submitted(db, r, resubmitted=resubmitted)
    return r


def delete_draft(db: Session, user: User, request_id: int) -> None:
    r = get_own(db, user, request_id, for_update=True)
    if r.stage != "DRAFT":
        raise PaymentRequestError("Only a draft that was never submitted can be deleted.")
    for att in db.scalars(select(MessageAttachment).where(MessageAttachment.payment_request_id == r.id)).all():
        att.payment_request_id = None  # orphan the file row; storage cleanup is best-effort elsewhere
    db.execute(PaymentRequestEvent.__table__.delete().where(PaymentRequestEvent.payment_request_id == r.id))
    db.delete(r)
    _commit(db)


def list_own(db: Session, user: User, *, stage: Optional[str] = None, q: Optional[str] = None,
             page: int = 1, size: int = 50) -> dict[str, Any]:
    stmt = select(PR).where(PR.requested_by_user_id == user.id)
    if stage:
        stmt = stmt.where(PR.stage == stage)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(PR.request_no.ilike(like), PR.supplier_po_no.ilike(like),
                              PR.supplier_name.ilike(like), PR.po_no.ilike(like)))
    return _paged(db, stmt, page, size)


# ── Account: assignment ───────────────────────────────────────────────────────
def account_users(db: Session, *, active_only: bool = True) -> list[User]:
    stmt = select(User).where(account_user_clause(User))
    if active_only:
        stmt = stmt.where(User.is_active.is_(True))
    return list(db.scalars(stmt.order_by(User.full_name, User.id)).all())


def _least_loaded_account_user(db: Session) -> Optional[User]:
    users = account_users(db)
    if not users:
        return None
    counts = dict(
        db.execute(
            select(PR.assigned_to_user_id, func.count(PR.id))
            .where(PR.stage.in_(OPEN_STAGES), PR.assigned_to_user_id.is_not(None))
            .group_by(PR.assigned_to_user_id)
        ).all()
    )
    return min(users, key=lambda u: (counts.get(u.id, 0), u.id))


def _set_assignee(db: Session, r: PaymentRequest, actor: Optional[User], target: Optional[User], *, auto: bool = False) -> None:
    old = r.assigned_to_name
    r.assigned_to_user_id = target.id if target else None
    r.assigned_to_name = _actor(target) if target else None
    r.assigned_at = _now() if target else None
    _event(db, r, actor, "AUTO_ASSIGNED" if auto else "ASSIGNED", field="assignee",
           from_status=old, to_status=r.assigned_to_name or "Unassigned")


def assign(db: Session, actor: User, request_id: int, assignee_id: Optional[int], version: Optional[int]) -> PaymentRequest:
    r = get_for_update(db, request_id, version)
    if r.stage == "DRAFT":
        raise NotFoundError("Payment request not found.")
    target = None
    if assignee_id is not None:
        target = db.get(User, assignee_id)
        if target is None or not target.is_active or not is_account_user(target):
            raise PaymentRequestError("Requests can only be assigned to an active Account Department login.")
    if (r.assigned_to_user_id or None) == (target.id if target else None):
        return r
    _set_assignee(db, r, actor, target)
    _commit(db)
    if target is not None and target.id != actor.id:
        _notify(
            db, [target.id],
            type="payment_request_assigned",
            title=f"Payment request {r.request_no} assigned to you",
            body=f"{r.supplier_name or ''} · PO {r.supplier_po_no} · ₹{_dec(r.requested_amount):,.2f}",
            link=f"/account-workload?request={r.id}",
            supplier_po_no=r.supplier_po_no,
        )
    return r


# ── Account: verification ─────────────────────────────────────────────────────
def _visible_to_account(r: PaymentRequest) -> None:
    if r.stage == "DRAFT":
        raise NotFoundError("Payment request not found.")


def _start_review_if_new(db: Session, r: PaymentRequest, user: User) -> None:
    if r.verification_status == "PENDING":
        r.verification_status = "IN_REVIEW"
        _event(db, r, user, "REVIEW_STARTED", field="verification", from_status="PENDING", to_status="IN_REVIEW")


def _reopen_verification_if_verified(db: Session, r: PaymentRequest, user: User) -> None:
    """A verified request whose check is changed goes back to review — its
    verification no longer holds."""
    if r.verification_status == "VERIFIED":
        r.verification_status = "IN_REVIEW"
        r.verified_by = r.verified_by_user_id = r.verified_at = None
        _event(db, r, user, "VERIFICATION_REOPENED", field="verification", from_status="VERIFIED",
               to_status="IN_REVIEW", remarks="A check changed after the request was verified")


def start_review(db: Session, user: User, request_id: int, version: Optional[int]) -> PaymentRequest:
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage != "NEW":
        raise PaymentRequestError("Review can only be started on a new request.")
    _start_review_if_new(db, r, user)
    _restage(db, r, user)
    _commit(db)
    return r


def set_check(db: Session, user: User, request_id: int, key: str, status: str,
              remarks: Optional[str], version: Optional[int]) -> PaymentRequest:
    if key not in CHECK_KEYS:
        raise PaymentRequestError(f"Unknown check '{key}'.")
    status = (status or "").upper()
    if status not in CHECK_STATUSES:
        raise PaymentRequestError(f"Check status must be one of {', '.join(CHECK_STATUSES)}.")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage not in VERIFYING_STAGES:
        raise PaymentRequestError("Checks can only be changed while the request is being verified.")
    remarks = _clean(remarks)
    if status == "REJECTED" and not remarks:
        raise PaymentRequestError("Say what is wrong when a check fails.")
    checks = checks_of(r)
    prev = checks[key]["status"]
    if prev == status and (remarks or None) == checks[key].get("remarks"):
        return r
    _start_review_if_new(db, r, user)
    _reopen_verification_if_verified(db, r, user)
    checks[key] = {
        "status": status, "remarks": remarks, "by": _actor(user), "by_user_id": user.id,
        "at": _now().isoformat(timespec="seconds") + "Z",
    }
    r.checks = checks  # reassign so the JSON column is flagged dirty
    _event(db, r, user, "CHECK", field=f"check:{key}", from_status=prev, to_status=status, remarks=remarks)
    _restage(db, r, user)
    _commit(db)
    return r


def set_gst(db: Session, user: User, request_id: int, status: str, remarks: Optional[str],
            version: Optional[int]) -> PaymentRequest:
    status = (status or "").upper()
    if status not in GST_STATUSES:
        raise PaymentRequestError(f"GST status must be one of {', '.join(GST_STATUSES)}.")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage not in VERIFYING_STAGES:
        raise PaymentRequestError("GST can only be changed while the request is being verified.")
    remarks = _clean(remarks)
    if status == "REJECTED" and not remarks:
        raise PaymentRequestError("GST remarks are required when GST is rejected.")
    if status == "VERIFIED" and not r.supplier_gst_number:
        raise PaymentRequestError("There is no GST number on this request to verify.")
    prev = r.gst_status
    if prev == status and remarks == r.gst_remarks:
        return r
    _start_review_if_new(db, r, user)
    _reopen_verification_if_verified(db, r, user)
    r.gst_status = status
    r.gst_remarks = remarks
    r.gst_checked_by_user_id = user.id if status != "PENDING" else None
    r.gst_checked_by = _actor(user) if status != "PENDING" else None
    r.gst_checked_at = _now() if status != "PENDING" else None
    _event(db, r, user, "GST", field="gst", from_status=prev, to_status=status, remarks=remarks)
    _restage(db, r, user)
    _commit(db)
    return r


def mark_verified(db: Session, user: User, request_id: int, remarks: Optional[str], version: Optional[int]) -> PaymentRequest:
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage not in ("NEW", "IN_VERIFICATION"):
        raise PaymentRequestError("Only a request under verification can be marked verified.")
    pending = [k for k, v in checks_of(r).items() if v["status"] != "VERIFIED"]
    if r.gst_status != "VERIFIED":
        pending.append("gst")
    if pending:
        raise PaymentRequestError(
            "Verify every check first. Still open: " + ", ".join(p.upper() if p in ("po", "gst") else p for p in pending) + "."
        )
    prev = r.verification_status
    r.verification_status = "VERIFIED"
    r.verified_by_user_id = user.id
    r.verified_by = _actor(user)
    r.verified_at = _now()
    remarks = _clean(remarks)
    if remarks:
        r.account_remarks = remarks
    _event(db, r, user, "VERIFIED", field="verification", from_status=prev, to_status="VERIFIED", remarks=remarks)
    _restage(db, r, user)
    _commit(db)
    return r


def add_remark(db: Session, user: User, request_id: int, remarks: str, version: Optional[int]) -> PaymentRequest:
    text = _require_text(remarks, "Remarks")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    r.account_remarks = text
    _event(db, r, user, "REMARK", field="remarks", remarks=text)
    _commit(db)
    return r


# ── Account: decisions ────────────────────────────────────────────────────────
def request_correction(db: Session, user: User, request_id: int, remarks: str, version: Optional[int]) -> PaymentRequest:
    text = _require_text(remarks, "Correction remarks")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage not in ("NEW", "IN_VERIFICATION", "APPROVAL_PENDING"):
        raise PaymentRequestError("Correction can only be requested before the request is approved.")
    prev = r.verification_status
    r.verification_status = "CORRECTION_REQUIRED"
    r.correction_remarks = text
    r.correction_requested_by = _actor(user)
    r.correction_requested_at = _now()
    _event(db, r, user, "CORRECTION_REQUESTED", field="verification", from_status=prev,
           to_status="CORRECTION_REQUIRED", remarks=text)
    _restage(db, r, user)
    _commit(db)
    _notify_requester(db, r, "payment_request_correction",
                      f"Correction needed on {r.request_no}", text)
    return r


def approve(db: Session, user: User, request_id: int, approved_amount: Any, remarks: Optional[str],
            version: Optional[int]) -> PaymentRequest:
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.approval_status == "APPROVED":
        raise ConflictError("This request is already approved.")
    if r.stage != "APPROVAL_PENDING":
        raise PaymentRequestError("Only a fully verified request can be approved.")
    amount = money(approved_amount if approved_amount not in (None, "") else r.requested_amount, "Approved amount")
    if amount > _dec(r.requested_amount):
        raise PaymentRequestError("Approved amount cannot be more than the requested amount.")
    r.approval_status = "APPROVED"
    r.approved_amount = amount
    r.approval_remarks = _clean(remarks)
    r.approved_by_user_id = user.id
    r.approved_by = _actor(user)
    r.approved_at = _now()
    prev_pay = r.payment_status
    r.payment_status = "APPROVED"
    _event(db, r, user, "APPROVED", field="approval", from_status="PENDING", to_status="APPROVED",
           remarks=r.approval_remarks, amount=amount)
    _event(db, r, user, "PAYMENT_STATUS", field="payment", from_status=prev_pay, to_status="APPROVED")
    _restage(db, r, user)
    _commit(db)
    _notify_requester(db, r, "payment_request_approved", f"{r.request_no} approved",
                      f"Approved ₹{amount:,.2f}" + (f" — {r.approval_remarks}" if r.approval_remarks else ""))
    return r


def reject(db: Session, user: User, request_id: int, reason: str, version: Optional[int]) -> PaymentRequest:
    text = _require_text(reason, "Rejection reason")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage == "REJECTED":
        raise ConflictError("This request is already rejected.")
    if r.stage not in REJECTABLE_STAGES or _dec(r.paid_amount) > 0:
        raise PaymentRequestError("A request whose payment has started cannot be rejected.")
    prev_approval = r.approval_status
    r.approval_status = "REJECTED"
    r.verification_status = "REJECTED"
    r.rejection_reason = text
    r.rejected_by_user_id = user.id
    r.rejected_by = _actor(user)
    r.rejected_at = _now()
    if r.payment_status != "PENDING":
        _event(db, r, user, "PAYMENT_STATUS", field="payment", from_status=r.payment_status, to_status="PENDING")
        r.payment_status = "PENDING"
    _event(db, r, user, "REJECTED", field="approval", from_status=prev_approval, to_status="REJECTED", remarks=text)
    _restage(db, r, user)
    _commit(db)
    _notify_requester(db, r, "payment_request_rejected", f"{r.request_no} rejected", text)
    return r


def reopen(db: Session, user: User, request_id: int, remarks: str, version: Optional[int]) -> PaymentRequest:
    """The only way out of REJECTED: an explicit, audited reopen back to review."""
    text = _require_text(remarks, "Reason for reopening")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.stage != "REJECTED":
        raise PaymentRequestError("Only a rejected request can be reopened.")
    r.approval_status = "PENDING"
    r.verification_status = "IN_REVIEW"
    r.approved_amount = None
    r.approved_by = r.approved_by_user_id = r.approved_at = None
    r.rejection_reason = None
    r.rejected_by = r.rejected_by_user_id = r.rejected_at = None
    _event(db, r, user, "REOPENED", field="approval", from_status="REJECTED", to_status="PENDING", remarks=text)
    _restage(db, r, user)
    _commit(db)
    _notify_requester(db, r, "payment_request_reopened", f"{r.request_no} reopened for review", text)
    return r


# ── Account: payment ──────────────────────────────────────────────────────────
PAYMENT_UPDATE_STATUSES = ("PAYMENT_INITIATED", "PARTIALLY_PAID", "PAID", "FAILED")


def update_payment(
    db: Session,
    user: User,
    request_id: int,
    *,
    status: str,
    amount: Any = None,
    payment_date: Optional[date] = None,
    reference: Optional[str] = None,
    remarks: Optional[str] = None,
    attachment_ids: Optional[list[int]] = None,
    version: Optional[int] = None,
) -> PaymentRequest:
    status = (status or "").upper()
    if status not in PAYMENT_UPDATE_STATUSES:
        raise PaymentRequestError(f"Payment status must be one of {', '.join(PAYMENT_UPDATE_STATUSES)}.")
    r = get_for_update(db, request_id, version)
    _visible_to_account(r)
    if r.approval_status != "APPROVED":
        raise PaymentRequestError("Payment can only be processed for an approved request.")
    if r.payment_status == "PAID":
        raise ConflictError("This request is already fully paid.")
    remarks = _clean(remarks)
    reference = _clean(reference, 128)
    prev = r.payment_status
    approved = _dec(r.approved_amount)
    paid = _dec(r.paid_amount)
    remaining = approved - paid
    pay_amount: Optional[Decimal] = None

    if status == "PAYMENT_INITIATED":
        if prev == "PAYMENT_INITIATED":
            raise ConflictError("Payment is already initiated.")
    elif status == "FAILED":
        if not remarks:
            raise PaymentRequestError("Say why the payment failed.")
        if prev == "FAILED":
            raise ConflictError("Payment is already marked failed.")
    else:  # PARTIALLY_PAID / PAID → a real payment row
        pay_amount = money(amount, "Paid amount")
        if not reference:
            raise PaymentRequestError("Payment reference / transaction ID is required.")
        if payment_date is None:
            raise PaymentRequestError("Payment date is required.")
        if payment_date > date.today() + timedelta(days=1):
            raise PaymentRequestError("Payment date cannot be in the future.")
        if pay_amount > remaining:
            raise PaymentRequestError(f"Paid amount cannot exceed the remaining ₹{remaining:,.2f}.")
        if status == "PAID" and pay_amount != remaining:
            raise PaymentRequestError(
                f"'Paid' means the full remaining ₹{remaining:,.2f} is paid. Use 'Partially Paid' for less."
            )
        if status == "PARTIALLY_PAID" and pay_amount == remaining:
            status = "PAID"  # the last instalment completes it
        db.add(PaymentRequestPayment(
            payment_request_id=r.id, amount=pay_amount, payment_date=payment_date, reference=reference,
            remarks=remarks, recorded_by_user_id=user.id, recorded_by=_actor(user),
        ))
        r.paid_amount = paid + pay_amount
        r.payment_date = payment_date
        r.payment_reference = reference

    r.payment_status = status
    r.payment_remarks = remarks or r.payment_remarks
    r.payment_updated_by = _actor(user)
    r.payment_updated_at = _now()
    _event(db, r, user, "PAYMENT", field="payment", from_status=prev, to_status=status,
           remarks=" · ".join(x for x in (f"Ref {reference}" if reference and pay_amount else None, remarks) if x) or None,
           amount=pay_amount)
    if attachment_ids:
        _bind_attachments(db, r, attachment_ids, "PAYMENT", user)
    _restage(db, r, user)
    _commit(db)
    if status in ("PAID", "FAILED"):
        _notify_requester(
            db, r, f"payment_request_{status.lower()}",
            f"{r.request_no} {'paid' if status == 'PAID' else 'payment failed'}",
            remarks or (f"Paid ₹{_dec(r.paid_amount):,.2f} · Ref {reference}" if status == "PAID" else None),
        )
    return r


# ── Attachments ───────────────────────────────────────────────────────────────
def attachments_for(db: Session, request_id: int) -> list[MessageAttachment]:
    return list(db.scalars(
        select(MessageAttachment)
        .where(MessageAttachment.payment_request_id == request_id)
        .order_by(MessageAttachment.id)
    ).all())


def _bind_attachments(db: Session, r: PaymentRequest, ids: list[int], kind: str, user: User) -> None:
    rows = db.scalars(select(MessageAttachment).where(
        MessageAttachment.id.in_(ids),
        MessageAttachment.payment_request_id.is_(None),
        MessageAttachment.message_id.is_(None),
        MessageAttachment.task_id.is_(None),
        MessageAttachment.uploaded_by_id == user.id,
    )).all()
    for att in rows:
        att.payment_request_id = r.id
        att.doc_kind = kind


def add_attachment(db: Session, user: User, r: PaymentRequest, *, kind: str, data: bytes,
                   filename: Optional[str], content_type: Optional[str]) -> MessageAttachment:
    from . import attachment_service

    kind = (kind or "").upper()
    if kind not in DOC_KINDS:
        raise PaymentRequestError(f"Document type must be one of {', '.join(DOC_KINDS)}.")
    att = attachment_service.save_upload(
        db, data=data, filename=filename, content_type=content_type,
        uploaded_by_kind=_actor_kind(user), uploaded_by_id=user.id, uploaded_by_label=_actor(user),
        commit=False,
    )
    att.payment_request_id = r.id
    att.doc_kind = kind
    _event(db, r, user, "DOCUMENT_ADDED", field=f"doc:{kind.lower()}", remarks=att.filename)
    _commit(db)
    return att


def attachment_of(db: Session, request_id: int, attachment_id: int) -> MessageAttachment:
    att = db.get(MessageAttachment, attachment_id)
    if att is None or att.payment_request_id != request_id:
        raise NotFoundError("Attachment not found.")
    return att


# ── Notifications ─────────────────────────────────────────────────────────────
def _notify(db: Session, user_ids: list[Optional[int]], **fields: Any) -> None:
    """Best-effort in-app notification, after the workflow change is committed.
    A failure here is logged and rolled back; it never undoes the change."""
    try:
        notification_service.notify_users(db, [u for u in user_ids if u is not None], **fields)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Payment request notification failed (ignored)")


def _requester_link(r: PaymentRequest) -> str:
    base = "/eportal/payment-requests" if r.requested_by_kind == "employee" else "/payment-requests"
    return f"{base}?request={r.id}"


def _notify_requester(db: Session, r: PaymentRequest, kind: str, title: str, body: Optional[str]) -> None:
    _notify(
        db, [r.requested_by_user_id],
        type=kind, title=title[:255], body=body, link=_requester_link(r), supplier_po_no=r.supplier_po_no,
    )


def _notify_submitted(db: Session, r: PaymentRequest, *, resubmitted: bool) -> None:
    ids = [r.assigned_to_user_id] if r.assigned_to_user_id else [u.id for u in account_users(db)]
    verb = "resubmitted" if resubmitted else "submitted"
    _notify(
        db, ids,
        type="payment_request_submitted",
        title=f"Payment request {r.request_no} {verb}",
        body=f"{r.requested_by_name or ''} · {r.supplier_name or ''} · PO {r.supplier_po_no} · ₹{_dec(r.requested_amount):,.2f}",
        link=f"/account-workload?request={r.id}",
        supplier_po_no=r.supplier_po_no,
    )


# ── Account report: filters, list, summary ────────────────────────────────────
FILTER_KEYS = (
    "q", "request_no", "requested_by", "company", "supplier", "po", "assigned_to", "gst_status",
    "verification_status", "approval_status", "payment_status", "stage", "date_from", "date_to",
)


def apply_filters(stmt, f: dict[str, Any]):
    """Account report filters. Drafts are the requester's own business — never shown."""
    stmt = stmt.where(PR.stage != "DRAFT")

    def like(v: str) -> str:
        return f"%{v.strip()}%"

    if f.get("q"):
        v = like(f["q"])
        stmt = stmt.where(or_(PR.request_no.ilike(v), PR.supplier_po_no.ilike(v), PR.po_no.ilike(v),
                              PR.supplier_name.ilike(v), PR.requested_by_name.ilike(v),
                              PR.customer_name.ilike(v), PR.supplier_gst_number.ilike(v)))
    if f.get("request_no"):
        stmt = stmt.where(PR.request_no.ilike(like(f["request_no"])))
    if f.get("requested_by"):
        stmt = stmt.where(PR.requested_by_name.ilike(like(f["requested_by"])))
    if f.get("company"):
        stmt = stmt.where(or_(PR.company_name.ilike(like(f["company"])), PR.company_code.ilike(like(f["company"]))))
    if f.get("supplier"):
        stmt = stmt.where(PR.supplier_name.ilike(like(f["supplier"])))
    if f.get("po"):
        stmt = stmt.where(or_(PR.supplier_po_no.ilike(like(f["po"])), PR.po_no.ilike(like(f["po"]))))
    assigned = f.get("assigned_to")
    if assigned not in (None, ""):
        if str(assigned).lower() == "unassigned":
            stmt = stmt.where(PR.assigned_to_user_id.is_(None))
        else:
            try:
                stmt = stmt.where(PR.assigned_to_user_id == int(assigned))
            except (TypeError, ValueError):
                raise PaymentRequestError("Invalid account employee filter.")
    for key in ("gst_status", "verification_status", "approval_status", "payment_status", "stage"):
        if f.get(key):
            # Comma list = any of (the summary cards filter on several stages).
            values = [v.strip().upper() for v in str(f[key]).split(",") if v.strip()]
            col = getattr(PR, key)
            stmt = stmt.where(col == values[0] if len(values) == 1 else col.in_(values))
    if f.get("date_from"):
        stmt = stmt.where(PR.submitted_at >= datetime.combine(f["date_from"], datetime.min.time()))
    if f.get("date_to"):
        stmt = stmt.where(PR.submitted_at < datetime.combine(f["date_to"] + timedelta(days=1), datetime.min.time()))
    return stmt


SORTS = {
    "request_date": PR.submitted_at,
    "updated": PR.updated_at,
    "amount": PR.requested_amount,
    "request_no": PR.id,
    "supplier": PR.supplier_name,
}


def _paged(db: Session, stmt, page: int, size: int, sort: str = "-updated") -> dict[str, Any]:
    page = max(1, int(page or 1))
    size = max(1, min(int(size or 50), 200))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    desc = sort.startswith("-")
    col = SORTS.get(sort.lstrip("-"), PR.updated_at)
    stmt = stmt.order_by(col.desc() if desc else col.asc(), PR.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    return {"items": [row_out(r) for r in rows], "total": total, "page": page, "size": size}


def list_for_account(db: Session, f: dict[str, Any], *, page: int = 1, size: int = 50, sort: str = "-updated") -> dict[str, Any]:
    return _paged(db, apply_filters(select(PR), f), page, size, sort)


def change_token(db: Session) -> str:
    """Cheap fingerprint of the whole report: any submit / action / payment
    changes it (every change writes an event). The page polls this and only
    reloads the heavy data when it moves."""
    count, last_upd = db.execute(select(func.count(PR.id), func.max(PR.updated_at)).where(PR.stage != "DRAFT")).one()
    last_event = db.scalar(select(func.max(PaymentRequestEvent.id))) or 0
    return f"{count}:{last_upd.isoformat() if last_upd else '-'}:{last_event}"


def _sum(rows: Iterable[PaymentRequest], attr: str) -> float:
    return float(sum((_dec(getattr(r, attr)) for r in rows), Decimal(0)))


def _workload_row(uid: Optional[int], name: str, rows: list[PaymentRequest], active: bool = True) -> dict[str, Any]:
    st = [r.stage for r in rows]
    return {
        "user_id": uid,
        "name": name,
        "is_active": active,
        "assigned": len(rows),
        "in_progress": sum(1 for s in st if s in OPEN_STAGES),
        "pending_verification": sum(1 for s in st if s in ("NEW", "IN_VERIFICATION")),
        "correction_required": sum(1 for s in st if s == "CORRECTION_REQUIRED"),
        "approval_pending": sum(1 for s in st if s == "APPROVAL_PENDING"),
        "approved": sum(1 for r in rows if r.approval_status == "APPROVED"),
        "rejected": sum(1 for s in st if s == "REJECTED"),
        "payment_processing": sum(1 for s in st if s == "PAYMENT_PROCESSING"),
        "completed": sum(1 for s in st if s == "COMPLETED"),
        "requested_amount": _sum(rows, "requested_amount"),
        "paid_amount": _sum(rows, "paid_amount"),
    }


def employee_workload(db: Session, rows: list[PaymentRequest]) -> list[dict[str, Any]]:
    """One row per Account Department login (read from the DB — never a fixed
    list), plus anyone else still holding requests, plus an Unassigned row."""
    by_user: dict[Optional[int], list[PaymentRequest]] = {}
    for r in rows:
        by_user.setdefault(r.assigned_to_user_id, []).append(r)
    out = []
    seen: set[int] = set()
    for u in account_users(db, active_only=False):
        if not u.is_active and u.id not in by_user:
            continue
        seen.add(u.id)
        out.append(_workload_row(u.id, _actor(u) or f"user {u.id}", by_user.get(u.id, []), u.is_active))
    for uid, items in by_user.items():
        if uid is not None and uid not in seen:
            out.append(_workload_row(uid, items[0].assigned_to_name or f"user {uid}", items, False))
    if by_user.get(None):
        out.append(_workload_row(None, "Unassigned", by_user[None]))
    return out


def summary(db: Session, f: dict[str, Any]) -> dict[str, Any]:
    rows = list(db.scalars(apply_filters(select(PR), f)).all())
    stages = [r.stage for r in rows]
    approved_rows = [r for r in rows if r.approval_status == "APPROVED"]
    cards = {
        "total": len(rows),
        "new": stages.count("NEW"),
        "pending_verification": sum(1 for s in stages if s in ("NEW", "IN_VERIFICATION")),
        "in_verification": stages.count("IN_VERIFICATION"),
        "gst_pending": sum(1 for r in rows if r.gst_status == "PENDING" and r.stage in ("NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED")),
        "correction_required": stages.count("CORRECTION_REQUIRED"),
        "approval_pending": stages.count("APPROVAL_PENDING"),
        "approved": len(approved_rows),
        "rejected": stages.count("REJECTED"),
        "payment_processing": stages.count("PAYMENT_PROCESSING"),
        "completed": stages.count("COMPLETED"),
    }
    amounts = {
        "requested": _sum(rows, "requested_amount"),
        "approved": _sum(approved_rows, "approved_amount"),
        "paid": _sum(rows, "paid_amount"),
    }
    amounts["outstanding"] = round(amounts["approved"] - _sum(approved_rows, "paid_amount"), 2)

    # Daily series over the filtered range (default: last 30 days), capped at 92 days.
    end = f.get("date_to") or date.today()
    start = f.get("date_from") or (end - timedelta(days=29))
    if (end - start).days > 91:
        start = end - timedelta(days=91)
    days: dict[date, dict[str, Any]] = {}
    d = start
    while d <= end:
        days[d] = {"day": d.isoformat(), "requests": 0, "requested_amount": 0.0, "approved_amount": 0.0}
        d += timedelta(days=1)
    for r in rows:
        if r.submitted_at is None:
            continue
        bucket = days.get(r.submitted_at.date())
        if bucket is None:
            continue
        bucket["requests"] += 1
        bucket["requested_amount"] += float(_dec(r.requested_amount))
        if r.approval_status == "APPROVED":
            bucket["approved_amount"] += float(_dec(r.approved_amount))

    pay_counts: dict[str, int] = {}
    for r in approved_rows:
        pay_counts[r.payment_status] = pay_counts.get(r.payment_status, 0) + 1

    return {
        "cards": cards,
        "amounts": amounts,
        "by_stage": [{"stage": s, "count": stages.count(s)} for s in
                     ("NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED", "APPROVAL_PENDING", "APPROVED",
                      "PAYMENT_PROCESSING", "COMPLETED", "REJECTED")],
        "pending_vs_approved": {
            "pending": sum(1 for s in stages if s in BEFORE_APPROVAL),
            "approved": len(approved_rows),
            "rejected": cards["rejected"],
        },
        "employees": employee_workload(db, rows),
        "daily": list(days.values()),
        "payment_completion": {
            "by_status": [{"status": k, "count": v} for k, v in sorted(pay_counts.items())],
            "paid_amount": amounts["paid"],
            "outstanding_amount": amounts["outstanding"],
            "fully_paid": cards["completed"],
            "partially_paid": pay_counts.get("PARTIALLY_PAID", 0),
        },
        "account_users": [{"id": u.id, "name": _actor(u)} for u in account_users(db)],
        "change_token": change_token(db),
    }


# ── Output ────────────────────────────────────────────────────────────────────
def row_out(r: PaymentRequest) -> dict[str, Any]:
    return _aware({
        "id": r.id,
        "request_no": r.request_no,
        "stage": r.stage,
        "request_date": r.submitted_at or r.created_at,
        "submitted_at": r.submitted_at,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "version": r.version,
        "requested_by_user_id": r.requested_by_user_id,
        "requested_by_name": r.requested_by_name,
        "requested_by_kind": r.requested_by_kind,
        "company_code": r.company_code,
        "company_name": r.company_name,
        "supplier_id": r.supplier_id,
        "supplier_name": r.supplier_name,
        "supplier_gst_number": r.supplier_gst_number,
        "supplier_po_no": r.supplier_po_no,
        "po_no": r.po_no,
        "customer_name": r.customer_name,
        "material_description": r.material_description,
        "delivery_days": r.delivery_days,
        "requested_amount": _f(r.requested_amount),
        "approved_amount": _f(r.approved_amount),
        "paid_amount": _f(r.paid_amount),
        "gst_status": r.gst_status,
        "verification_status": r.verification_status,
        "approval_status": r.approval_status,
        "payment_status": r.payment_status,
        "assigned_to_user_id": r.assigned_to_user_id,
        "assigned_to_name": r.assigned_to_name,
        "resubmission_count": r.resubmission_count,
    })


def _po_check_info(db: Session, r: PaymentRequest) -> dict[str, Any]:
    """Live PO + supplier facts for the Account team's verification."""
    lines = _po_lines(db, r.supplier_name, r.supplier_po_no)
    sup = db.get(SupplierMaster, r.supplier_id) if r.supplier_id else None
    po = _po_summary(lines) if lines else None
    return {
        "po_found": bool(lines),
        "po": po,
        "po_lines": [
            {
                "id": ln.id, "material_name": ln.material_name, "uom": ln.uom,
                "quantity": _f(ln.quantity), "rate": _f(ln.rate),
                "value": float((Decimal(str(ln.quantity)) * Decimal(str(ln.rate))).quantize(CENT))
                if ln.quantity is not None and ln.rate is not None else None,
                "grn_qty": _f(ln.grn_qty), "pending_qty": _f(ln.pending_qty),
                "receipt_status": ln.receipt_status, "po_status": ln.po_status,
                "po_date": ln.po_date, "shipment_date": ln.shipment_date,
            }
            for ln in lines[:100]
        ],
        "supplier_found": sup is not None,
        "supplier_active": bool(sup.is_active) if sup is not None else None,
        "other_requests_on_po": [
            {"id": o.id, "request_no": o.request_no, "stage": o.stage, "requested_amount": _f(o.requested_amount),
             "approved_amount": _f(o.approved_amount), "paid_amount": _f(o.paid_amount)}
            for o in db.scalars(select(PR).where(
                PR.id != r.id, PR.supplier_po_no == r.supplier_po_no, PR.stage != "DRAFT",
                func.upper(func.coalesce(PR.supplier_name, "")) == (r.supplier_name or "").upper(),
            ).order_by(PR.id.desc()).limit(20)).all()
        ],
    }


def allowed_actions(r: PaymentRequest, user: User, *, as_account: bool) -> list[str]:
    if not as_account:
        out = []
        if r.requested_by_user_id == user.id:
            if r.stage in REQUESTER_EDITABLE:
                out += ["edit", "submit", "upload"]
            if r.stage == "DRAFT":
                out.append("delete")
        return out
    s = r.stage
    acts = ["remark", "assign", "upload"]
    if s == "NEW":
        acts.append("start_review")
    if s in VERIFYING_STAGES:
        acts += ["check", "gst"]
    if s in ("NEW", "IN_VERIFICATION"):
        acts.append("mark_verified")
    if s in ("NEW", "IN_VERIFICATION", "APPROVAL_PENDING"):
        acts.append("request_correction")
    if s == "APPROVAL_PENDING":
        acts.append("approve")
    if s in REJECTABLE_STAGES and _dec(r.paid_amount) == 0:
        acts.append("reject")
    if s == "REJECTED":
        acts.append("reopen")
    if r.approval_status == "APPROVED" and r.payment_status != "PAID":
        acts.append("payment")
    return acts


def detail_out(db: Session, r: PaymentRequest, user: User, *, as_account: bool) -> dict[str, Any]:
    from . import attachment_service

    payments = db.scalars(
        select(PaymentRequestPayment).where(PaymentRequestPayment.payment_request_id == r.id)
        .order_by(PaymentRequestPayment.id)
    ).all()
    events = db.scalars(
        select(PaymentRequestEvent).where(PaymentRequestEvent.payment_request_id == r.id)
        .order_by(PaymentRequestEvent.id)
    ).all()
    out = {
        **row_out(r),
        "request_remarks": r.request_remarks,
        "checks": checks_of(r),
        "gst_remarks": r.gst_remarks,
        "gst_checked_by": r.gst_checked_by,
        "gst_checked_at": r.gst_checked_at,
        "account_remarks": r.account_remarks,
        "verified_by": r.verified_by,
        "verified_at": r.verified_at,
        "approval_remarks": r.approval_remarks,
        "approved_by": r.approved_by,
        "approved_at": r.approved_at,
        "rejection_reason": r.rejection_reason,
        "rejected_by": r.rejected_by,
        "rejected_at": r.rejected_at,
        "correction_remarks": r.correction_remarks,
        "correction_requested_by": r.correction_requested_by,
        "correction_requested_at": r.correction_requested_at,
        "payment_date": r.payment_date,
        "payment_reference": r.payment_reference,
        "payment_remarks": r.payment_remarks,
        "payment_updated_by": r.payment_updated_by,
        "payment_updated_at": r.payment_updated_at,
        "assigned_at": r.assigned_at,
        "remaining_amount": float(_dec(r.approved_amount) - _dec(r.paid_amount)) if r.approved_amount is not None else None,
        "payments": [
            {"id": p.id, "amount": _f(p.amount), "payment_date": p.payment_date, "reference": p.reference,
             "remarks": p.remarks, "recorded_by": p.recorded_by, "created_at": p.created_at}
            for p in payments
        ],
        "history": [
            {"id": e.id, "action": e.action, "field": e.field, "from_status": e.from_status,
             "to_status": e.to_status, "remarks": e.remarks, "amount": _f(e.amount),
             "actor_name": e.actor_name, "actor_kind": e.actor_kind, "created_at": e.created_at}
            for e in events
        ],
        "attachments": [
            {**attachment_service.out(a), "doc_kind": a.doc_kind, "uploaded_by": a.uploaded_by_label,
             "created_at": a.created_at}
            for a in attachments_for(db, r.id)
        ],
        "attachments_enabled": attachment_service.storage_enabled(),
        "allowed_actions": allowed_actions(r, user, as_account=as_account),
    }
    if as_account:
        out["verification_info"] = _po_check_info(db, r)
    return _aware(out)


# ── Excel export ──────────────────────────────────────────────────────────────
def export_xlsx(db: Session, f: dict[str, Any]) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.styles import Font

    rows = list(db.scalars(apply_filters(select(PR), f).order_by(PR.id)).all())
    ids = [r.id for r in rows]

    def fmt(v: Any) -> Any:
        if isinstance(v, Decimal):
            return float(v)
        if isinstance(v, datetime):
            return _ist(v)
        return v

    def sheet(wb, title: str, headers: list[str], data: list[list[Any]]) -> None:
        ws = wb.create_sheet(title)
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(bold=True)
        for row in data:
            ws.append([fmt(v) for v in row])
        ws.freeze_panes = "A2"
        for i, h in enumerate(headers, start=1):
            width = max([len(str(h))] + [len(str(row[i - 1])) for row in data[:200] if row[i - 1] is not None])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(10, width + 2), 50)

    wb = Workbook()
    wb.remove(wb.active)
    check_cols = list(CHECK_KEYS)
    sheet(wb, "Payment Requests", [
        "Request ID", "Request Date", "Stage", "Requested By", "Requester Type", "Company", "Supplier",
        "Supplier GST Number", "PO Number", "CRM PO No", "Customer Name", "Material Description", "Delivery Days",
        "Requested Amount", "GST Status", "GST Remarks", "GST Checked By", "GST Checked At",
        *[f"{k.upper() if k == 'po' else k.title()} Check" for k in check_cols],
        "Account Verification", "Verified By", "Verified At", "Account Remarks",
        "Approval Status", "Approved Amount", "Approved By", "Approved At", "Approval Remarks",
        "Rejection Reason", "Rejected By", "Rejected At", "Correction Remarks", "Resubmissions",
        "Payment Status", "Paid Amount", "Payment Date", "Payment Reference", "Payment Remarks",
        "Assigned Account Employee", "Last Updated",
    ], [[
        r.request_no, r.submitted_at, r.stage, r.requested_by_name, r.requested_by_kind, r.company_name,
        r.supplier_name, r.supplier_gst_number, r.supplier_po_no, r.po_no, r.customer_name,
        r.material_description, r.delivery_days, r.requested_amount, r.gst_status, r.gst_remarks,
        r.gst_checked_by, r.gst_checked_at,
        *[checks_of(r)[k]["status"] for k in check_cols],
        r.verification_status, r.verified_by, r.verified_at, r.account_remarks,
        r.approval_status, r.approved_amount, r.approved_by, r.approved_at, r.approval_remarks,
        r.rejection_reason, r.rejected_by, r.rejected_at, r.correction_remarks, r.resubmission_count,
        r.payment_status, r.paid_amount, r.payment_date, r.payment_reference, r.payment_remarks,
        r.assigned_to_name or "Unassigned", r.updated_at,
    ] for r in rows])

    by_id = {r.id: r for r in rows}
    pays = db.scalars(
        select(PaymentRequestPayment).where(PaymentRequestPayment.payment_request_id.in_(ids))
        .order_by(PaymentRequestPayment.payment_request_id, PaymentRequestPayment.id)
    ).all() if ids else []
    sheet(wb, "Payments", ["Request ID", "Supplier", "PO Number", "Amount", "Payment Date", "Reference",
                           "Remarks", "Recorded By", "Recorded At"],
          [[by_id[p.payment_request_id].request_no, by_id[p.payment_request_id].supplier_name,
            by_id[p.payment_request_id].supplier_po_no, p.amount, p.payment_date, p.reference, p.remarks,
            p.recorded_by, p.created_at] for p in pays])

    sheet(wb, "Employee Workload", ["Account Employee", "Assigned", "In Progress", "Pending Verification",
                                    "Correction Required", "Approval Pending", "Approved", "Rejected",
                                    "Payment Processing", "Completed Payments", "Requested Amount", "Paid Amount"],
          [[w["name"], w["assigned"], w["in_progress"], w["pending_verification"], w["correction_required"],
            w["approval_pending"], w["approved"], w["rejected"], w["payment_processing"], w["completed"],
            w["requested_amount"], w["paid_amount"]] for w in employee_workload(db, rows)])

    events = db.scalars(
        select(PaymentRequestEvent).where(PaymentRequestEvent.payment_request_id.in_(ids))
        .order_by(PaymentRequestEvent.payment_request_id, PaymentRequestEvent.id)
    ).all() if ids else []
    sheet(wb, "Audit History", ["Request ID", "When", "Action", "Field", "From", "To", "Amount", "Remarks",
                                "By", "Role"],
          [[by_id[e.payment_request_id].request_no, e.created_at, e.action, e.field, e.from_status, e.to_status,
            e.amount, e.remarks, e.actor_name, e.actor_kind] for e in events])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
