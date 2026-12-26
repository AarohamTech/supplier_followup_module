"""Commitment-date approval workflow.

Portal dates become PENDING requests; an approver (PO owner employee, scoped
staff, or admin) approves or rejects them. Approval writes the date to the
official commitment (SupplierMaterialCommitment + ProcurementRecord); a line
with an approved request is frozen and only changes through a new CHANGE
request. Email dates for frozen lines are logged as NOT_APPLIED.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models.commitment_request import CommitmentRequest
from ..models.procurement import ProcurementRecord
from ..models.user import User
from . import po_followup_service


class CommitmentError(ValueError):
    """A request the workflow refuses (shown to the caller as a 400)."""


def _now() -> datetime:
    return datetime.utcnow()


def _as_date(v) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    return v


def _actor(user: Optional[User]) -> Optional[str]:
    if user is None:
        return None
    return (user.full_name or user.email or user.username or f"user {user.id}")[:255]


def history(db: Session, record_ids: Iterable[int]) -> dict[int, list[CommitmentRequest]]:
    ids = sorted({int(i) for i in record_ids})
    out: dict[int, list[CommitmentRequest]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = db.scalars(
        select(CommitmentRequest)
        .where(CommitmentRequest.procurement_record_id.in_(ids))
        .order_by(CommitmentRequest.procurement_record_id, CommitmentRequest.iteration, CommitmentRequest.id)
    ).all()
    for r in rows:
        out.setdefault(r.procurement_record_id, []).append(r)
    return out


def state_of(rows: list[CommitmentRequest]) -> dict:
    """Summarise one line's history: frozen?, pending row, last approved/rejected."""
    approved = [r for r in rows if r.status == "APPROVED"]
    pending = next((r for r in reversed(rows) if r.status == "PENDING"), None)
    decided = [r for r in rows if r.status in ("APPROVED", "REJECTED")]
    last_decided = decided[-1] if decided else None
    if pending is not None:
        state = "PENDING"
    elif last_decided is not None:
        state = last_decided.status
    else:
        state = "NONE"
    return {
        "state": state,
        "frozen": bool(approved),
        "pending": pending,
        "approved": approved[-1] if approved else None,
        "last_rejected": last_decided if last_decided is not None and last_decided.status == "REJECTED" else None,
    }


def is_frozen(db: Session, record_id: int) -> bool:
    return bool(
        db.scalar(
            select(func.count(CommitmentRequest.id)).where(
                CommitmentRequest.procurement_record_id == record_id,
                CommitmentRequest.status == "APPROVED",
            )
        )
    )


def _next_iteration(rows: list[CommitmentRequest]) -> int:
    return (max((r.iteration for r in rows), default=0) or 0) + 1


def _base_row(rec: ProcurementRecord, rows: list[CommitmentRequest]) -> CommitmentRequest:
    st = state_of(rows)
    approved = st["approved"]
    return CommitmentRequest(
        procurement_record_id=rec.id,
        supplier_name=rec.supplier_name,
        supplier_po_no=rec.supplier_po_no,
        po_short_ref=rec.po_short_ref,
        material_name=rec.material_name,
        crm_no=rec.crm_no,
        uom=rec.uom,
        owner_emp_code=rec.owner_emp_code,
        need_date=_as_date(rec.shipment_date),
        iteration=_next_iteration(rows),
        kind="CHANGE" if approved is not None else "INITIAL",
        previous_date=approved.proposed_date if approved is not None else None,
    )


def submit_from_portal(
    db: Session,
    rec: ProcurementRecord,
    *,
    user: Optional[User],
    supplier_id: Optional[int],
    proposed_date: date,
    proposed_qty: Optional[float],
    supplier_status: Optional[str],
    supplier_remark: Optional[str],
    source: str = "PORTAL",
    requested_by: Optional[str] = None,
) -> CommitmentRequest:
    """A supplier-entered date → a PENDING request for the buyer to approve.
    From the portal (`user` = the supplier login) or from the signed no-login
    link in a follow-up mail (`user` None, source LINK, `requested_by` names it)."""
    rows = history(db, [rec.id])[rec.id]
    st = state_of(rows)
    if st["pending"] is not None:
        raise CommitmentError(f"{rec.material_name}: a date is already waiting for approval")
    remark = (supplier_remark or "").strip() or None
    if st["frozen"]:
        if not remark:
            raise CommitmentError(f"{rec.material_name}: give a reason for changing the approved date")
        if st["approved"] is not None and st["approved"].proposed_date == proposed_date:
            raise CommitmentError(f"{rec.material_name}: that is already the approved date")
    row = _base_row(rec, rows)
    row.supplier_id = supplier_id
    row.source = source
    row.status = "PENDING"
    row.proposed_date = proposed_date
    row.proposed_qty = proposed_qty
    row.supplier_status = supplier_status or "CONFIRMED"
    row.supplier_remark = remark
    row.requested_by_user_id = user.id if user is not None else None
    row.requested_by = requested_by or _actor(user)
    row.requested_at = _now()
    db.add(row)
    db.flush()
    return row


def record_email_not_applied(
    db: Session,
    rec: ProcurementRecord,
    *,
    supplier_id: Optional[int],
    proposed_date: date,
    proposed_qty: Optional[float],
    supplier_status: Optional[str],
    supplier_remark: Optional[str],
) -> CommitmentRequest:
    rows = history(db, [rec.id])[rec.id]
    row = _base_row(rec, rows)
    row.kind = "CHANGE"
    row.supplier_id = supplier_id
    row.source = "EMAIL"
    row.status = "NOT_APPLIED"
    row.proposed_date = proposed_date
    row.proposed_qty = proposed_qty
    row.supplier_status = supplier_status
    row.supplier_remark = (supplier_remark or "").strip() or None
    row.requested_by = "Email reply"
    row.requested_at = _now()
    row.decision_reason = "Date is frozen after approval; email dates are not applied."
    db.add(row)
    db.flush()
    return row


def approve(db: Session, req: CommitmentRequest, *, user: User) -> CommitmentRequest:
    if req.status != "PENDING":
        raise CommitmentError("Only a pending request can be approved")
    return _apply_approval(db, req, decided_by=_actor(user), decided_by_user_id=user.id)


def _apply_approval(
    db: Session, req: CommitmentRequest, *, decided_by: Optional[str], decided_by_user_id: Optional[int],
) -> CommitmentRequest:
    """Write the official commitment for an approved request and freeze it."""
    rec = db.get(ProcurementRecord, req.procurement_record_id)
    if rec is None:
        raise CommitmentError("The PO line no longer exists")
    po_followup_service.upsert_commitment(
        db,
        supplier_po_no=rec.supplier_po_no,
        material_name=rec.material_name,
        procurement_record_id=rec.id,
        supplier_id=req.supplier_id,
        supplier_name=rec.supplier_name,
        material_code=rec.crm_no,
        commitment_qty=float(req.proposed_qty) if req.proposed_qty is not None else None,
        commitment_date_value=req.proposed_date,
        supplier_status=req.supplier_status or "CONFIRMED",
        supplier_remark=req.supplier_remark,
        reply_mail_id=None,
        commit=False,
    )
    rec.commitment_date = req.proposed_date
    req.status = "APPROVED"
    req.decided_by_user_id = decided_by_user_id
    req.decided_by = decided_by
    req.decided_at = _now()
    db.flush()
    return req


def reject(
    db: Session, req: CommitmentRequest, *, user: User, reason: str, asked_date: Optional[date] = None,
) -> CommitmentRequest:
    if req.status != "PENDING":
        raise CommitmentError("Only a pending request can be rejected")
    reason = (reason or "").strip()
    if not reason:
        raise CommitmentError("A reason is required to reject")
    if asked_date is not None and asked_date < date.today():
        raise CommitmentError("The date you need cannot be in the past")
    req.status = "REJECTED"
    req.decision_reason = reason[:2000]
    req.asked_date = asked_date
    req.decided_by_user_id = user.id
    req.decided_by = _actor(user)
    req.decided_at = _now()
    db.flush()
    return req


def accept_asked_date(
    db: Session, rec: ProcurementRecord, *, supplier_id: Optional[int], requested_by: Optional[str],
) -> CommitmentRequest:
    """The supplier answered YES to the date the buyer asked for on a rejection:
    record it and approve it at once (the buyer already chose that date)."""
    rows = history(db, [rec.id])[rec.id]
    st = state_of(rows)
    rejected = st["last_rejected"]
    if st["state"] != "REJECTED" or rejected is None or rejected.asked_date is None:
        raise CommitmentError("There is no date waiting for your answer on this material")
    row = _base_row(rec, rows)
    row.supplier_id = supplier_id
    row.source = "LINK"
    row.proposed_date = rejected.asked_date
    row.supplier_status = "CONFIRMED"
    row.supplier_remark = "Accepted the date asked by the buyer"
    row.requested_by = requested_by
    row.requested_at = _now()
    row.status = "PENDING"
    db.add(row)
    db.flush()
    return _apply_approval(
        db, row, decided_by=rejected.decided_by, decided_by_user_id=rejected.decided_by_user_id,
    )
