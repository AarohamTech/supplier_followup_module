"""Payment requests + the Account Workload Report (single source of truth).

The Account Workload Report is the Account Department's advance payment sheet,
moved off Google Sheets. Same columns, same dropdown values, and any account
user edits cells in place.

Requester side (staff user, or employee-portal login for their own POs):
    create (DRAFT) → edit → submit → a row appears on the Account sheet.
    If Accounts sets ACCOUNT STATUS = Wrong Details, the requester may correct
    the request and resubmit it (which clears ACCOUNT STATUS for a fresh look).

Account side (role `account`, or admin): edit sheet cells, one at a time.

Rules enforced here (routers only translate errors to HTTP):
  * Every cell change writes a PaymentRequestEvent (who, column, old → new,
    when) in the same transaction. History is never edited or deleted.
  * A cell edit carries the value the user was looking at. If someone else
    changed that cell in the meantime the edit is refused with 409, so
    nobody silently overwrites a colleague. Edits to *different* cells of
    the same row don't block each other.
  * Drafts are the requester's own business and never appear on the sheet.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ..core.account_kind import account_user_clause, is_account_user, is_employee_account
from ..core.tenant import get_current_schema
from ..models.message_attachment import MessageAttachment
from ..models.payment_request import (
    DOC_KINDS,
    GST_STATUSES,
    PAYMENT_STATUSES,
    SUNIL_STATUSES,
    PaymentRequest,
    PaymentRequestEvent,
)
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.user import User
from . import company_service, notification_service

log = logging.getLogger(__name__)

PR = PaymentRequest
EV = PaymentRequestEvent

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
MAX_AMOUNT = Decimal("999999999999.99")
CENT = Decimal("0.01")
BLANK = "BLANK"  # filter token for an empty dropdown cell

CHOICES: dict[str, dict[str, str]] = {
    "gst_status": GST_STATUSES,
    "sunil_status": SUNIL_STATUSES,
    "payment_status": PAYMENT_STATUSES,
}

# Sheet columns an account user may edit in the grid → how the value is read.
CELL_FIELDS: dict[str, tuple[str, int]] = {
    "supplier_name": ("text", 255),
    "requested_amount": ("amount", 0),
    "material_description": ("text", 4000),
    "delivery_days": ("days", 0),
    "customer_name": ("text", 255),
    "customer_po_no": ("text", 64),
    "sale_bill_no": ("text", 64),
    "customer_contact_person": ("text", 255),
    "cust_bill_status": ("text", 255),
    "gst_status": ("choice", 0),
    "gst_remarks": ("text", 4000),
    "sunil_status": ("choice", 0),
    "sunil_remarks": ("text", 4000),
    "payment_status": ("choice", 0),
}
# Changes the requester hears about (their request moved on the sheet).
NOTIFY_REQUESTER = ("sunil_status", "payment_status")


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


def _days(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        days = int(str(value).strip())
    except (TypeError, ValueError):
        raise PaymentRequestError("Delivery time must be a whole number of days.")
    if days < 0 or days > 3650:
        raise PaymentRequestError("Delivery time must be between 0 and 3650 days.")
    return days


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
    """Format check only (15 chars, GSTIN pattern). GST STATUS on the sheet is
    what Accounts decides; nothing is marked GST OK automatically."""
    if value and not GSTIN_RE.match(value):
        raise PaymentRequestError(
            "Supplier GST number must be a valid 15-character GSTIN (e.g. 27ABCDE1234F1Z5)."
        )


def label(field: str, code: Optional[str]) -> Optional[str]:
    """Sheet label for a stored dropdown code ("NOT_DONE" → "NOT Done")."""
    if code is None:
        return None
    return CHOICES.get(field, {}).get(code, code)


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


def _commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError:
        db.rollback()
        raise ConflictError("This request was just changed by someone else. Reload and try again.")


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
    """Load a request for a change: row lock on Postgres, plus the optimistic
    version check the client sends (the version it was looking at)."""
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


def get_on_sheet(db: Session, request_id: int) -> PaymentRequest:
    r = get(db, request_id)
    if r.stage == "DRAFT":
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
REQUESTER_TEXT = {
    "customer_name": 255, "customer_po_no": 64, "sale_bill_no": 64, "customer_contact_person": 255,
    "hariom_person": 255,
    "material_description": 4000, "request_remarks": 4000,
}


def requester_can_edit(r: PaymentRequest) -> bool:
    """A draft, or a submitted row Accounts flagged as Wrong Details (and not paid)."""
    if r.stage == "DRAFT":
        return True
    return r.sunil_status == "WRONG_DETAILS" and r.payment_status != "DONE"


def _apply_requester_fields(db: Session, user: User, r: PaymentRequest, data: dict[str, Any]) -> None:
    for key, limit in REQUESTER_TEXT.items():
        if key in data:
            setattr(r, key, _clean(data.get(key), limit))
    if "delivery_days" in data:
        r.delivery_days = _days(data.get("delivery_days"))
    if data.get("requested_amount") not in (None, ""):
        r.requested_amount = money(data["requested_amount"])
    if "supplier_gst_number" in data:
        gst = normalize_gstin(data.get("supplier_gst_number"))
        validate_gstin(gst)
        r.supplier_gst_number = gst
    if "supplier_name" in data:
        r.supplier_name = _clean(data.get("supplier_name"), 255)
    # Company picked on the form; a blank pick keeps the current company.
    if _clean(data.get("company_name"), 255):
        r.company_name = _clean(data.get("company_name"), 255)
    if "supplier_po_no" in data:
        po = _clean(data.get("supplier_po_no"), 64)
        if po:
            summ = _po_summary(_resolve_po(db, user, po, data.get("supplier_name")))
            r.procurement_record_id = summ["procurement_record_id"]
            r.supplier_po_no = summ["supplier_po_no"]
            r.po_no = summ["po_no"]
            r.supplier_name = summ["supplier_name"]  # the PO decides the supplier
            # Prefill from the PO only what the requester left empty.
            if not r.customer_name:
                r.customer_name = summ["customer_name"]
            if not r.material_description:
                r.material_description = "; ".join(summ["materials"])[:4000] or None
            if r.delivery_days is None:
                r.delivery_days = summ["lead_time_days"]
        else:
            r.procurement_record_id = None
            r.supplier_po_no = None
            r.po_no = None
    r.supplier_id = _supplier_id(db, r.supplier_name)


# The Advance Payment form's required questions, in the form's order.
REQUIRED_TO_SUBMIT: tuple[tuple[str, str], ...] = (
    ("material_description", "the material description"),
    ("delivery_days", "the delivery time (days)"),
    ("customer_contact_person", "the customer contact person"),
    ("customer_name", "the customer name"),
    ("customer_po_no", "the customer PO number"),
    ("sale_bill_no", "the sale bill number"),
)

# PO / PI attachments: at most 5 files of at most 10 MB each, documents only.
MAX_DOCS = 5
MAX_DOC_MB = 10
DOC_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx", ".xls", ".xlsx")


def _check_ready_to_submit(db: Session, r: PaymentRequest) -> None:
    from . import attachment_service

    if not r.supplier_name:
        raise PaymentRequestError("Enter the supplier name before submitting.")
    if r.requested_amount is None or _dec(r.requested_amount) <= 0:
        raise PaymentRequestError("Enter the amount before submitting.")
    for field, what in REQUIRED_TO_SUBMIT:
        value = getattr(r, field)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise PaymentRequestError(f"Enter {what} before submitting.")
    # The PO / PI is required wherever file storage is set up (it can't be
    # uploaded at all without it).
    if attachment_service.storage_enabled() and not _doc_count(db, r.id):
        raise PaymentRequestError("Attach the PO / PI document before submitting.")


def _doc_count(db: Session, request_id: Optional[int]) -> int:
    if request_id is None:
        return 0
    return db.scalar(
        select(func.count()).select_from(MessageAttachment)
        .where(MessageAttachment.payment_request_id == request_id)
    ) or 0


def _check_duplicate(db: Session, r: PaymentRequest) -> None:
    """Refuse a second submitted request for the same supplier, amount and
    document (customer PO, sale bill or supplier PO): a double submit, or the
    same bill raised twice. Rows Accounts marked NOT Done don't count."""
    same_doc = [
        getattr(PR, col) == getattr(r, col)
        for col in ("customer_po_no", "sale_bill_no", "supplier_po_no")
        if getattr(r, col)
    ]
    if not same_doc:
        return
    dup = db.scalar(
        select(PR.request_no).where(
            PR.id != r.id,
            PR.stage == "SUBMITTED",
            func.upper(func.coalesce(PR.supplier_name, "")) == (r.supplier_name or "").upper(),
            PR.requested_amount == r.requested_amount,
            or_(*same_doc),
            or_(PR.payment_status.is_(None), PR.payment_status != "NOT_DONE"),
        ).limit(1)
    )
    if dup:
        raise ConflictError(f"A payment request ({dup}) already exists for this supplier, amount and PO / bill.")


def create(db: Session, user: User, data: dict[str, Any], *, submit: bool = False) -> PaymentRequest:
    if data.get("requested_amount") in (None, ""):
        raise PaymentRequestError("Amount is required.")
    code, name = _current_company(db)
    r = PaymentRequest(
        requested_by_user_id=user.id,
        requested_by_name=_actor(user),
        requested_by_kind="employee" if is_employee_account(user) else "staff",
        requester_emp_code=user.emp_code,
        company_code=code,
        company_name=name,
        requested_amount=Decimal(0),
        stage="DRAFT",
    )
    _apply_requester_fields(db, user, r, data)
    if not r.hariom_person:
        r.hariom_person = r.requested_by_name
    if not r.supplier_name:
        raise PaymentRequestError("Enter the supplier name, or pick a PO.")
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
    if not requester_can_edit(r):
        raise PaymentRequestError("Only a draft, or a request Accounts marked Wrong Details, can be edited.")
    before = _dec(r.requested_amount)
    _apply_requester_fields(db, user, r, data)
    after = _dec(r.requested_amount)
    _event(db, r, user, "EDITED", remarks="Request details updated", amount=after if after != before else None)
    _commit(db)
    return r


def _submit(db: Session, user: User, r: PaymentRequest) -> bool:
    """Shared by create(submit=True) and submit(). Returns True for a resubmission."""
    _check_ready_to_submit(db, r)
    _check_duplicate(db, r)
    if r.stage == "DRAFT":
        r.stage = "SUBMITTED"
        r.submitted_at = _now()
        _event(db, r, user, "SUBMITTED", field="stage", from_status="DRAFT", to_status="SUBMITTED",
               amount=_dec(r.requested_amount))
        return False
    # Corrected after "Wrong Details": clear ACCOUNT STATUS so Accounts looks again.
    _event(db, r, user, "RESUBMITTED", field="sunil_status", from_status=r.sunil_status, to_status=None,
           amount=_dec(r.requested_amount))
    r.sunil_status = None
    r.resubmission_count = (r.resubmission_count or 0) + 1
    return True


def submit(db: Session, user: User, request_id: int, version: Optional[int]) -> PaymentRequest:
    r = get_own(db, user, request_id, for_update=True, expected_version=version)
    if not requester_can_edit(r):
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


REQUESTER_VIEWS = {
    "DRAFT": lambda: PR.stage == "DRAFT",
    "OPEN": lambda: and_(PR.stage == "SUBMITTED", PR.payment_status.is_(None)),
    "WRONG_DETAILS": lambda: and_(PR.stage == "SUBMITTED", PR.sunil_status == "WRONG_DETAILS"),
    "DONE": lambda: PR.payment_status == "DONE",
}


def list_own(db: Session, user: User, *, view: Optional[str] = None, q: Optional[str] = None,
             page: int = 1, size: int = 50) -> dict[str, Any]:
    stmt = select(PR).where(PR.requested_by_user_id == user.id)
    if view and view in REQUESTER_VIEWS:
        stmt = stmt.where(REQUESTER_VIEWS[view]())
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(PR.request_no.ilike(like), PR.supplier_po_no.ilike(like), PR.supplier_name.ilike(like),
                              PR.customer_name.ilike(like), PR.customer_po_no.ilike(like),
                              PR.sale_bill_no.ilike(like)))
    return _paged(db, stmt, page, size)


# ── Account: edit a sheet cell ────────────────────────────────────────────────
def account_users(db: Session, *, active_only: bool = True) -> list[User]:
    stmt = select(User).where(account_user_clause(User))
    if active_only:
        stmt = stmt.where(User.is_active.is_(True))
    return list(db.scalars(stmt.order_by(User.full_name, User.id)).all())


def _cell_value(field: str, raw: Any) -> Any:
    """Parse a value typed into the grid into what is stored."""
    kind, limit = CELL_FIELDS[field]
    if kind == "text":
        return _clean(raw, limit)
    if kind == "amount":
        return money(raw)
    if kind == "days":
        return _days(raw)
    code = _clean(raw, 32)
    if code is None:
        return None
    code = code.upper()
    if code not in CHOICES[field]:
        # Accept the sheet label too ("NOT Done" → NOT_DONE).
        by_label = {v.upper(): k for k, v in CHOICES[field].items()}
        code = by_label.get(code, code)
    if code not in CHOICES[field]:
        raise PaymentRequestError(f"Choose one of: {', '.join(CHOICES[field].values())}.")
    return code


def _same(field: str, a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if CELL_FIELDS[field][0] == "amount":
        try:
            return _dec(a) == _dec(b)
        except (InvalidOperation, ValueError, TypeError):
            return False
    return a == b


def _expected_value(field: str, raw: Any) -> Any:
    """The value the client says it saw, read leniently (it was valid then)."""
    kind = CELL_FIELDS[field][0]
    try:
        return _cell_value(field, raw)
    except PaymentRequestError:
        return _clean(raw) if kind != "amount" else raw


def _shown(field: str, v: Any) -> Optional[str]:
    """Value as written to the audit log."""
    if v is None:
        return None
    if CELL_FIELDS[field][0] == "amount":
        return f"{_dec(v):,.2f}"
    return str(v)


def update_cell(db: Session, user: User, request_id: int, field: str, value: Any, *,
                expected: Any = None, check_expected: bool = True) -> PaymentRequest:
    if field not in CELL_FIELDS:
        raise PaymentRequestError(f"Column '{field}' can't be edited.")
    new = _cell_value(field, value)
    r = get_for_update(db, request_id)
    if r.stage == "DRAFT":
        raise NotFoundError("Payment request not found.")
    current = getattr(r, field)
    if check_expected and not _same(field, _expected_value(field, expected), current):
        who = f" by {r.last_edited_by}" if r.last_edited_by else ""
        now = (label(field, current) if field in CHOICES else _shown(field, current)) or "blank"
        raise ConflictError(
            f"This cell was just changed{who} to “{now[:80]}”. The sheet has been reloaded — check it and try again."
        )
    if _same(field, new, current):
        return r
    setattr(r, field, new)
    if field == "supplier_name":
        r.supplier_id = _supplier_id(db, new)
    r.last_edited_by_user_id = user.id
    r.last_edited_by = _actor(user)
    r.last_edited_at = _now()
    _event(db, r, user, "CELL", field=field, from_status=_shown(field, current), to_status=_shown(field, new),
           amount=_dec(new) if field == "requested_amount" else None)
    _commit(db)
    if field in NOTIFY_REQUESTER and new is not None and r.requested_by_user_id != user.id:
        col = "ACCOUNT STATUS" if field == "sunil_status" else "PAYMENT STATUS"
        remark = r.sunil_remarks if field == "sunil_status" else None
        _notify(
            db, [r.requested_by_user_id],
            type="payment_request_updated",
            title=f"{r.request_no}: {col} set to {label(field, new)}"[:255],
            body=" · ".join(x for x in (r.supplier_name, f"₹{_dec(r.requested_amount):,.2f}", remark) if x),
            link=_requester_link(r),
            supplier_po_no=r.supplier_po_no,
        )
    return r


# ── Attachments (the sheet's "PO / PI Attachment" column) ─────────────────────
def attachments_for(db: Session, request_ids: list[int]) -> dict[int, list[MessageAttachment]]:
    if not request_ids:
        return {}
    out: dict[int, list[MessageAttachment]] = {}
    for a in db.scalars(
        select(MessageAttachment)
        .where(MessageAttachment.payment_request_id.in_(request_ids))
        .order_by(MessageAttachment.id)
    ).all():
        out.setdefault(a.payment_request_id, []).append(a)
    return out


def add_attachment(db: Session, user: User, r: PaymentRequest, *, kind: str, data: bytes,
                   filename: Optional[str], content_type: Optional[str]) -> MessageAttachment:
    from . import attachment_service

    kind = (kind or "PO").upper()
    if kind not in DOC_KINDS:
        raise PaymentRequestError("Attach the PO / PI document.")
    name = (filename or "").strip().lower()
    if not name.endswith(DOC_EXTENSIONS):
        raise PaymentRequestError("Only PDF, JPG, PNG, Word or Excel files can be attached.")
    if len(data or b"") > MAX_DOC_MB * 1024 * 1024:
        raise PaymentRequestError(f"File too large (max {MAX_DOC_MB} MB).")
    if _doc_count(db, r.id) >= MAX_DOCS:
        raise PaymentRequestError(f"At most {MAX_DOCS} files can be attached.")
    att = attachment_service.save_upload(
        db, data=data, filename=filename, content_type=content_type,
        uploaded_by_kind=_actor_kind(user), uploaded_by_id=user.id, uploaded_by_label=_actor(user),
        commit=False,
    )
    att.payment_request_id = r.id
    att.doc_kind = kind
    _event(db, r, user, "DOCUMENT_ADDED", field="attachment", remarks=att.filename)
    _commit(db)
    return att


def attachment_of(db: Session, request_id: int, attachment_id: int) -> MessageAttachment:
    att = db.get(MessageAttachment, attachment_id)
    if att is None or att.payment_request_id != request_id:
        raise NotFoundError("Attachment not found.")
    return att


# ── Notifications ─────────────────────────────────────────────────────────────
def _notify(db: Session, user_ids: list[Optional[int]], **fields: Any) -> None:
    """Best-effort in-app notification, after the change is committed.
    A failure here is logged and rolled back; it never undoes the change."""
    try:
        notification_service.notify_users(db, [u for u in user_ids if u is not None], **fields)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Payment request notification failed (ignored)")


def _requester_link(r: PaymentRequest) -> str:
    base = "/eportal/payment-requests" if r.requested_by_kind == "employee" else "/payment-requests"
    return f"{base}?request={r.id}"


def _notify_submitted(db: Session, r: PaymentRequest, *, resubmitted: bool) -> None:
    verb = "corrected and resubmitted" if resubmitted else "submitted"
    _notify(
        db, [u.id for u in account_users(db)],
        type="payment_request_submitted",
        title=f"Payment request {r.request_no} {verb}",
        body=f"{r.hariom_person or r.requested_by_name or ''} · {r.supplier_name or ''} · ₹{_dec(r.requested_amount):,.2f}",
        # company: the sheet lists every company, and request ids repeat across them.
        link=f"/account-workload?request={r.id}" + (f"&company={r.company_code}" if r.company_code else ""),
        supplier_po_no=r.supplier_po_no,
    )


# ── Account report: filters, list, summary ────────────────────────────────────
def _edited_by_clause(uid: int):
    return PR.id.in_(select(EV.payment_request_id).where(EV.actor_user_id == uid, EV.action == "CELL"))


def apply_filters(stmt, f: dict[str, Any]):
    """Account report filters. Drafts are the requester's own business — never shown."""
    stmt = stmt.where(PR.stage == "SUBMITTED")

    def like(v: str) -> str:
        return f"%{v.strip()}%"

    if f.get("q"):
        v = like(f["q"])
        stmt = stmt.where(or_(
            PR.request_no.ilike(v), PR.supplier_name.ilike(v), PR.requested_by_name.ilike(v),
            PR.hariom_person.ilike(v), PR.customer_contact_person.ilike(v),
            PR.customer_name.ilike(v), PR.customer_po_no.ilike(v), PR.sale_bill_no.ilike(v),
            PR.material_description.ilike(v), PR.supplier_po_no.ilike(v), PR.cust_bill_status.ilike(v),
            PR.gst_remarks.ilike(v), PR.sunil_remarks.ilike(v),
        ))
    for key, cols in (
        ("request_no", (PR.request_no,)),
        ("requested_by", (PR.requested_by_name, PR.hariom_person)),
        ("company", (PR.company_name, PR.company_code)),
        ("supplier", (PR.supplier_name,)),
        ("customer", (PR.customer_name,)),
        ("po", (PR.customer_po_no, PR.supplier_po_no, PR.po_no)),
        ("sale_bill", (PR.sale_bill_no,)),
    ):
        if f.get(key):
            stmt = stmt.where(or_(*(c.ilike(like(f[key])) for c in cols)))
    if f.get("edited_by") not in (None, ""):
        try:
            stmt = stmt.where(_edited_by_clause(int(f["edited_by"])))
        except (TypeError, ValueError):
            raise PaymentRequestError("Invalid account employee filter.")
    for key in CHOICES:
        if f.get(key):
            # Comma list = any of; BLANK = an empty cell.
            values = [v.strip().upper() for v in str(f[key]).split(",") if v.strip()]
            col = getattr(PR, key)
            codes = [v for v in values if v != BLANK]
            parts = []
            if codes:
                parts.append(col.in_(codes))
            if BLANK in values:
                parts.append(col.is_(None))
            if parts:
                stmt = stmt.where(or_(*parts))
    if f.get("date_from"):
        stmt = stmt.where(PR.submitted_at >= datetime.combine(f["date_from"], datetime.min.time()))
    if f.get("date_to"):
        stmt = stmt.where(PR.submitted_at < datetime.combine(f["date_to"] + timedelta(days=1), datetime.min.time()))
    return stmt


SORTS = {
    "timestamp": PR.submitted_at,
    "updated": PR.updated_at,
    "amount": PR.requested_amount,
    "request_no": PR.id,
    "supplier": PR.supplier_name,
    "customer": PR.customer_name,
}


def _paged(db: Session, stmt, page: int, size: int, sort: str = "-timestamp") -> dict[str, Any]:
    page = max(1, int(page or 1))
    size = max(1, min(int(size or 50), 500))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    desc = sort.startswith("-")
    col = SORTS.get(sort.lstrip("-"), PR.submitted_at)
    stmt = stmt.order_by(col.desc() if desc else col.asc(), PR.id.desc())
    rows = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    atts = attachments_for(db, [r.id for r in rows])
    return {"items": [row_out(r, atts.get(r.id, [])) for r in rows], "total": total, "page": page, "size": size}


def list_for_account(db: Session, f: dict[str, Any], *, page: int = 1, size: int = 100,
                     sort: str = "-timestamp") -> dict[str, Any]:
    return _paged(db, apply_filters(select(PR), f), page, size, sort)


# ── One sheet over every company ──────────────────────────────────────────────
# Each company keeps its requests in its own schema. Accounts works one sheet,
# so the account endpoints read every company they may use and merge the rows.
# Each row carries `company_key` (its company's code); row actions send it back
# so they reach that company's schema.
@dataclass
class SheetSource:
    code: Optional[str]
    name: Optional[str]
    db: Session


SORT_ATTRS = {
    "timestamp": "submitted_at",
    "updated": "updated_at",
    "amount": "requested_amount",
    "request_no": "id",
    "supplier": "supplier_name",
    "customer": "customer_name",
}


def tag_row(out: dict[str, Any], src: SheetSource) -> dict[str, Any]:
    out["company_key"] = src.code
    out["company_label"] = src.name
    return out


def _sheet_rows(srcs: list[SheetSource], f: dict[str, Any]) -> list[tuple[PaymentRequest, SheetSource]]:
    found: list[tuple[PaymentRequest, SheetSource]] = []
    for src in srcs:
        found += [(r, src) for r in src.db.scalars(apply_filters(select(PR), f)).all()]
    return found


def list_for_sheet(srcs: list[SheetSource], f: dict[str, Any], *, page: int = 1, size: int = 100,
                   sort: str = "-timestamp") -> dict[str, Any]:
    if len(srcs) == 1:
        out = list_for_account(srcs[0].db, f, page=page, size=size, sort=sort)
        out["items"] = [tag_row(i, srcs[0]) for i in out["items"]]
        return out
    page = max(1, int(page or 1))
    size = max(1, min(int(size or 50), 500))
    attr = SORT_ATTRS.get(sort.lstrip("-"), "submitted_at")
    found = _sheet_rows(srcs, f)

    def key(item: tuple[PaymentRequest, SheetSource]) -> tuple:
        v = getattr(item[0], attr)
        return (v is None, v.lower() if isinstance(v, str) else v)

    found.sort(key=lambda item: item[0].id, reverse=True)
    found.sort(key=key, reverse=sort.startswith("-"))
    chunk = found[(page - 1) * size: page * size]
    atts: dict[int, dict[int, list[MessageAttachment]]] = {}
    for src in srcs:
        ids = [r.id for r, s in chunk if s is src]
        atts[id(src)] = attachments_for(src.db, ids) if ids else {}
    items = [tag_row(row_out(r, atts[id(s)].get(r.id, [])), s) for r, s in chunk]
    return {"items": items, "total": len(found), "page": page, "size": size}


def sheet_change_token(srcs: list[SheetSource]) -> str:
    return "|".join(change_token(src.db) for src in srcs)


def _merge_employees(lists: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Employee activity per company, added up per person (users are shared)."""
    merged: dict[int, dict[str, Any]] = {}
    for rows in lists:
        for w in rows:
            m = merged.get(w["user_id"])
            if m is None:
                merged[w["user_id"]] = dict(w)
                continue
            for k in ("requests_handled", "edits", "gst_updates", "sunil_updates", "payment_updates", "payments_done"):
                m[k] += w[k]
            m["is_active"] = m["is_active"] or w["is_active"]
            if w["last_activity"] and (m["last_activity"] is None or w["last_activity"] > m["last_activity"]):
                m["last_activity"] = w["last_activity"]
    return list(merged.values())


def change_token(db: Session) -> str:
    """Cheap fingerprint of the whole sheet: any submit / cell edit / upload
    changes it (every change writes an event). The page polls this and only
    reloads the heavy data when it moves."""
    count, last_upd = db.execute(select(func.count(PR.id), func.max(PR.updated_at)).where(PR.stage != "DRAFT")).one()
    last_event = db.scalar(select(func.max(EV.id))) or 0
    return f"{count}:{last_upd.isoformat() if last_upd else '-'}:{last_event}"


def _sum(rows: Iterable[PaymentRequest]) -> float:
    return float(sum((_dec(r.requested_amount) for r in rows), Decimal(0)))


def _breakdown(rows: list[PaymentRequest], field: str) -> list[dict[str, Any]]:
    out = []
    for code in [*CHOICES[field], BLANK]:
        match = [r for r in rows if (getattr(r, field) or BLANK) == code]
        out.append({"value": code, "label": "Blank" if code == BLANK else CHOICES[field][code],
                    "count": len(match), "amount": _sum(match)})
    return out


def employee_activity(db: Session, f: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per Account Department login (read from the DB — never a fixed
    list), plus anyone else (e.g. an admin) who edited rows in this view.
    Counts come from the audit log: who actually changed which cells."""
    scope = apply_filters(select(PR.id), f).subquery()
    events = db.execute(
        select(EV.actor_user_id, EV.actor_name, EV.payment_request_id, EV.field, EV.to_status, EV.created_at)
        .where(EV.action == "CELL", EV.actor_user_id.is_not(None), EV.payment_request_id.in_(select(scope.c.id)))
    ).all()
    stats: dict[int, dict[str, Any]] = {}

    def blank(uid: int, name: str, active: bool) -> dict[str, Any]:
        return {"user_id": uid, "name": name, "is_active": active, "requests_handled": 0, "edits": 0,
                "gst_updates": 0, "sunil_updates": 0, "payment_updates": 0, "payments_done": 0,
                "last_activity": None, "_rows": set()}

    for u in account_users(db, active_only=False):
        stats[u.id] = blank(u.id, _actor(u) or f"user {u.id}", bool(u.is_active))
    for uid, name, rid, field, to, at in events:
        s = stats.setdefault(uid, blank(uid, name or f"user {uid}", True))
        s["_rows"].add(rid)
        s["edits"] += 1
        if field == "gst_status":
            s["gst_updates"] += 1
        elif field == "sunil_status":
            s["sunil_updates"] += 1
        elif field == "payment_status":
            s["payment_updates"] += 1
            if to == "DONE":
                s["payments_done"] += 1
        if s["last_activity"] is None or at > s["last_activity"]:
            s["last_activity"] = at
    out = []
    for s in stats.values():
        if not s["is_active"] and not s["edits"]:
            continue
        s["requests_handled"] = len(s.pop("_rows"))
        out.append(s)
    return _aware(out)


def summary(db: Session, f: dict[str, Any]) -> dict[str, Any]:
    return summary_for_sheet([SheetSource(None, None, db)], f)


def summary_for_sheet(srcs: list[SheetSource], f: dict[str, Any]) -> dict[str, Any]:
    from . import attachment_service

    rows = [r for r, _ in _sheet_rows(srcs, f)]
    pay = {b["value"]: b for b in _breakdown(rows, "payment_status")}
    cards = {
        "total": len(rows),
        "awaiting": pay[BLANK]["count"],
        "done": pay["DONE"]["count"],
        "not_done": pay["NOT_DONE"]["count"],
        "double": pay["DOUBLE"]["count"],
        "gst_blank": sum(1 for r in rows if r.gst_status is None),
        "sunil_blank": sum(1 for r in rows if r.sunil_status is None),
    }
    amounts = {
        "total": _sum(rows),
        "awaiting": pay[BLANK]["amount"],
        "done": pay["DONE"]["amount"],
        "not_done": pay["NOT_DONE"]["amount"],
        "double": pay["DOUBLE"]["amount"],
    }

    # Daily series over the filtered range (default: last 30 days), capped at 92 days.
    end = f.get("date_to") or date.today()
    start = f.get("date_from") or (end - timedelta(days=29))
    if (end - start).days > 91:
        start = end - timedelta(days=91)
    days: dict[date, dict[str, Any]] = {}
    d = start
    while d <= end:
        days[d] = {"day": d.isoformat(), "requests": 0, "amount": 0.0, "done_amount": 0.0}
        d += timedelta(days=1)
    for r in rows:
        bucket = days.get(r.submitted_at.date()) if r.submitted_at else None
        if bucket is None:
            continue
        bucket["requests"] += 1
        bucket["amount"] += float(_dec(r.requested_amount))
        if r.payment_status == "DONE":
            bucket["done_amount"] += float(_dec(r.requested_amount))

    return {
        "cards": cards,
        "amounts": amounts,
        "payment_status": list(pay.values()),
        "gst_status": _breakdown(rows, "gst_status"),
        "sunil_status": _breakdown(rows, "sunil_status"),
        "employees": _merge_employees([employee_activity(src.db, f) for src in srcs]),
        "daily": list(days.values()),
        "attachments_enabled": attachment_service.storage_enabled(),
        "change_token": sheet_change_token(srcs),
    }


# ── Output ────────────────────────────────────────────────────────────────────
def _att_out(a: MessageAttachment) -> dict[str, Any]:
    from . import attachment_service

    return {**attachment_service.out(a), "doc_kind": a.doc_kind, "uploaded_by": a.uploaded_by_label,
            "created_at": a.created_at}


def row_out(r: PaymentRequest, attachments: Optional[list[MessageAttachment]] = None) -> dict[str, Any]:
    return _aware({
        "id": r.id,
        "request_no": r.request_no,
        "stage": r.stage,
        "submitted_at": r.submitted_at,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "version": r.version,
        "requested_by_user_id": r.requested_by_user_id,
        "requested_by_name": r.requested_by_name,
        "hariom_person": r.hariom_person or r.requested_by_name,
        "requested_by_kind": r.requested_by_kind,
        "company_code": r.company_code,
        "company_name": r.company_name,
        "supplier_name": r.supplier_name,
        "supplier_id": r.supplier_id,
        "requested_amount": _f(r.requested_amount),
        "material_description": r.material_description,
        "delivery_days": r.delivery_days,
        "customer_name": r.customer_name,
        "customer_po_no": r.customer_po_no,
        "sale_bill_no": r.sale_bill_no,
        "customer_contact_person": r.customer_contact_person,
        "supplier_po_no": r.supplier_po_no,
        "po_no": r.po_no,
        "supplier_gst_number": r.supplier_gst_number,
        "cust_bill_status": r.cust_bill_status,
        "gst_status": r.gst_status,
        "gst_remarks": r.gst_remarks,
        "sunil_status": r.sunil_status,
        "sunil_remarks": r.sunil_remarks,
        "payment_status": r.payment_status,
        "last_edited_by": r.last_edited_by,
        "last_edited_at": r.last_edited_at,
        "resubmission_count": r.resubmission_count,
        "attachments": [_att_out(a) for a in (attachments or [])],
    })


def allowed_actions(r: PaymentRequest, user: User, *, as_account: bool) -> list[str]:
    if as_account:
        return ["edit_cells", "upload"]
    out = []
    if r.requested_by_user_id == user.id and requester_can_edit(r):
        out += ["edit", "submit", "upload"]
        if r.stage == "DRAFT":
            out.append("delete")
    return out


def detail_out(db: Session, r: PaymentRequest, user: User, *, as_account: bool) -> dict[str, Any]:
    from . import attachment_service

    events = db.scalars(select(EV).where(EV.payment_request_id == r.id).order_by(EV.id)).all()
    return _aware({
        **row_out(r, attachments_for(db, [r.id]).get(r.id, [])),
        "request_remarks": r.request_remarks,
        "history": [
            {"id": e.id, "action": e.action, "field": e.field, "from_status": e.from_status,
             "to_status": e.to_status, "remarks": e.remarks, "amount": _f(e.amount),
             "actor_name": e.actor_name, "actor_kind": e.actor_kind, "created_at": e.created_at}
            for e in events
        ],
        "attachments_enabled": attachment_service.storage_enabled(),
        "allowed_actions": allowed_actions(r, user, as_account=as_account),
    })


# ── Excel export ──────────────────────────────────────────────────────────────
# The sheet's own columns, in its order (Email Address is left out), then the
# app's extra reference columns.
EXPORT_HEADERS = [
    "Timestamp", "COMPANY NAME", "SUPPLIER NAME", "AMOUNT", "MATERIAL DESCRIPTION",
    "DELIVERY TIME (DAYS ONLY)", "HARIOM PERSON", "CUSTOMER CONTACT PERSON", "CUSTOMER NAME", "CUSTOMER PO NUMBER", "SALE BILL NUMBER",
    "CUST BILL STATUS", "GST STATUS", "GST Remark", "ACCOUNT STATUS", "ACCOUNT Remark", "PAYMENT STATUS",
    "PO / PI Attachment",
    "Request ID", "Supplier PO", "Supplier GST Number", "Requester Remarks", "Last Edited By", "Last Updated",
    "H-Connect Company",
]


def export_xlsx(db: Session, f: dict[str, Any]) -> bytes:
    return export_sheet([SheetSource(None, None, db)], f)


def export_sheet(srcs: list[SheetSource], f: dict[str, Any]) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.styles import Font

    found = _sheet_rows(srcs, f)
    found.sort(key=lambda item: (item[0].submitted_at is None, item[0].submitted_at or datetime.min, item[0].id))
    atts: dict[int, dict[int, list[MessageAttachment]]] = {}
    events: list[tuple[PaymentRequest, Any]] = []
    for src in srcs:
        mine = {r.id: r for r, s in found if s is src}
        atts[id(src)] = attachments_for(src.db, list(mine))
        if mine:
            events += [(mine[e.payment_request_id], e) for e in src.db.scalars(
                select(EV).where(EV.payment_request_id.in_(list(mine))).order_by(EV.payment_request_id, EV.id)
            ).all()]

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
        ws.freeze_panes = "B2"
        for i, h in enumerate(headers, start=1):
            width = max([len(str(h))] + [len(str(row[i - 1])) for row in data[:200] if row[i - 1] is not None])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(max(10, width + 2), 50)

    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, "Advance Payment Sheet", EXPORT_HEADERS, [[
        r.submitted_at, r.company_name, r.supplier_name, r.requested_amount, r.material_description,
        r.delivery_days, r.hariom_person or r.requested_by_name, r.customer_contact_person, r.customer_name, r.customer_po_no, r.sale_bill_no,
        r.cust_bill_status, label("gst_status", r.gst_status), r.gst_remarks,
        label("sunil_status", r.sunil_status), r.sunil_remarks, label("payment_status", r.payment_status),
        ", ".join(a.filename for a in atts[id(src)].get(r.id, [])) or None,
        r.request_no, " / ".join(x for x in (r.supplier_po_no, r.po_no) if x) or None, r.supplier_gst_number,
        r.request_remarks, r.last_edited_by, r.updated_at, src.name,
    ] for r, src in found])

    sheet(wb, "Employee Activity", ["Account Employee", "Requests Handled", "GST Updates", "ACCOUNT Status Updates",
                                    "Payment Status Updates", "Payments Marked DONE", "Total Edits",
                                    "Last Activity"],
          [[w["name"], w["requests_handled"], w["gst_updates"], w["sunil_updates"], w["payment_updates"],
            w["payments_done"], w["edits"],
            w["last_activity"].replace(tzinfo=None) if w["last_activity"] else None]
           for w in _merge_employees([employee_activity(src.db, f) for src in srcs])])

    def shown(field: Optional[str], v: Optional[str]) -> Optional[str]:
        return label(field, v) if field in CHOICES else v

    sheet(wb, "Audit History", ["Request ID", "When", "Action", "Column", "Old Value", "New Value", "Amount",
                                "Remarks", "By", "Role"],
          [[r.request_no, e.created_at, e.action, e.field,
            shown(e.field, e.from_status), shown(e.field, e.to_status), e.amount, e.remarks, e.actor_name,
            e.actor_kind] for r, e in events])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
