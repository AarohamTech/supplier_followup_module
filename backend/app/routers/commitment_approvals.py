"""Commitment-date approvals.

Staff (``/api/commitment-approvals``): admins see and decide every request;
other staff only requests for POs they own or suppliers assigned to them
(StaffScope). Employee portal (``/api/eportal/commitment-approvals``): only
requests for POs whose owner_emp_code is the employee's.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import get_current_employee, get_current_staff
from ..database import get_db
from ..models.commitment_request import CommitmentRequest
from ..models.user import User
from ..schemas.commitment_request import (
    CommitmentApproveIn,
    CommitmentDecisionResult,
    CommitmentRejectIn,
    CommitmentRequestList,
    CommitmentRequestOut,
)
from ..services import commitment_approval_service as svc
from ..services import commitment_notice_service
from ..services import notification_service as notif
from ..services.staff_scope import StaffScopeDep

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/commitment-approvals", tags=["commitment-approvals"])
eportal_router = APIRouter(prefix="/api/eportal/commitment-approvals", tags=["commitment-approvals"])

C = CommitmentRequest
VISIBLE = ("PENDING", "APPROVED", "REJECTED")


def _out(r: CommitmentRequest) -> CommitmentRequestOut:
    o = CommitmentRequestOut.model_validate(r)
    if r.previous_date:
        o.moved_days = (r.proposed_date - r.previous_date).days
    if r.need_date:
        o.late_days = (r.proposed_date - r.need_date).days
    return o


def _fmt(d) -> str:
    return d.strftime("%d %b %Y") if d else "-"


def _list(db: Session, base, status: str, mine_clause, search: Optional[str]) -> CommitmentRequestList:
    stmt = base.where(C.status.in_(VISIBLE))
    if mine_clause is not None:
        stmt = stmt.where(mine_clause)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(C.supplier_name.ilike(like), C.supplier_po_no.ilike(like),
                              C.po_short_ref.ilike(like), C.material_name.ilike(like)))
    counts = {s: 0 for s in VISIBLE}
    # Counting via a grouped copy of the filtered query.
    sub = stmt.subquery()
    for s, n in db.execute(select(sub.c.status, func.count()).group_by(sub.c.status)).all():
        counts[s] = n
    if status != "ALL":
        stmt = stmt.where(C.status == status)
    order = (C.requested_at.asc(),) if status == "PENDING" else (func.coalesce(C.decided_at, C.requested_at).desc(),)
    rows = db.scalars(stmt.order_by(*order).limit(500)).all()
    return CommitmentRequestList(items=[_out(r) for r in rows], counts=counts)


def _notify_supplier(db: Session, req: CommitmentRequest) -> None:
    approved = req.status == "APPROVED"
    po = req.po_short_ref or req.supplier_po_no
    notif.safe(
        notif.notify_supplier, db, req.supplier_id,
        type="COMMITMENT_APPROVED" if approved else "COMMITMENT_REJECTED",
        title=f"Commitment date {'approved' if approved else 'rejected'}: PO {po}",
        body=(f"{req.material_name}: {_fmt(req.proposed_date)} approved. The date is now frozen."
              if approved else
              f"{req.material_name}: {_fmt(req.proposed_date)} rejected. Reason: {req.decision_reason}"),
        link=f"/portal/pos/{req.supplier_po_no}",
        supplier_id=req.supplier_id,
        supplier_po_no=req.supplier_po_no,
    )


def _decide(db: Session, ids: list[int], user: User, allowed: Callable[[CommitmentRequest], bool],
            action: Callable[[CommitmentRequest], None]) -> CommitmentDecisionResult:
    res = CommitmentDecisionResult()
    decided: list[CommitmentRequest] = []
    for rid in ids:
        req = db.get(C, rid)
        if req is None or not allowed(req):
            res.errors.append(f"Request {rid} not found")
            continue
        try:
            action(req)
            res.done.append(rid)
            decided.append(req)
        except svc.CommitmentError as e:
            res.errors.append(str(e))
    db.commit()
    for req in decided:
        _notify_supplier(db, req)
    # Email the supplier (approved / rejected + reason + link for a new date)
    # and open a follow-up task for the buyer on each rejection.
    try:
        commitment_notice_service.after_decision(db, decided, user)
    except Exception:  # noqa: BLE001 — the decision itself is already saved
        log.exception("Commitment decision follow-ups failed")
    return res


# ── Staff ─────────────────────────────────────────────────────────────────────
def _staff_allowed(db: Session, scope):
    def ok(req: CommitmentRequest) -> bool:
        if scope is None:
            return True
        if scope.emp_code and req.owner_emp_code == scope.emp_code:
            return True
        return scope.allows_pair(req.supplier_name, req.supplier_po_no)
    return ok


@router.get("", response_model=CommitmentRequestList)
def staff_list(
    status: str = Query("PENDING"),
    mine: bool = False,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_staff),
    scope: StaffScopeDep = None,
):
    base = select(C)
    if scope is not None:
        base = base.where(scope.record_clause(C))
    mine_clause = (C.owner_emp_code == user.emp_code) if mine else None
    if mine and not user.emp_code:
        mine_clause = C.id < 0
    return _list(db, base, status.upper(), mine_clause, search)


@router.post("/approve", response_model=CommitmentDecisionResult)
def staff_approve(body: CommitmentApproveIn, db: Session = Depends(get_db),
                  user: User = Depends(get_current_staff), scope: StaffScopeDep = None):
    return _decide(db, body.ids, user, _staff_allowed(db, scope), lambda r: svc.approve(db, r, user=user))


@router.post("/{request_id}/reject", response_model=CommitmentDecisionResult)
def staff_reject(request_id: int, body: CommitmentRejectIn, db: Session = Depends(get_db),
                 user: User = Depends(get_current_staff), scope: StaffScopeDep = None):
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required to reject")
    return _decide(db, [request_id], user, _staff_allowed(db, scope),
                   lambda r: svc.reject(db, r, user=user, reason=body.reason, asked_date=body.asked_date))


# ── Employee portal ───────────────────────────────────────────────────────────
def _emp_allowed(user: User):
    return lambda req: bool(user.emp_code) and req.owner_emp_code == user.emp_code


@eportal_router.get("", response_model=CommitmentRequestList)
def emp_list(status: str = Query("PENDING"), search: Optional[str] = None,
             db: Session = Depends(get_db), user: User = Depends(get_current_employee)):
    base = select(C).where(C.owner_emp_code == (user.emp_code or "\0"))
    return _list(db, base, status.upper(), None, search)


@eportal_router.post("/approve", response_model=CommitmentDecisionResult)
def emp_approve(body: CommitmentApproveIn, db: Session = Depends(get_db),
                user: User = Depends(get_current_employee)):
    return _decide(db, body.ids, user, _emp_allowed(user), lambda r: svc.approve(db, r, user=user))


@eportal_router.post("/{request_id}/reject", response_model=CommitmentDecisionResult)
def emp_reject(request_id: int, body: CommitmentRejectIn, db: Session = Depends(get_db),
               user: User = Depends(get_current_employee)):
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required to reject")
    return _decide(db, [request_id], user, _emp_allowed(user),
                   lambda r: svc.reject(db, r, user=user, reason=body.reason, asked_date=body.asked_date))
