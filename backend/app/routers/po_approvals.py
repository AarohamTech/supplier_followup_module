"""PO release approvals: release a new CRM PO to the supplier, or hold it.

Staff (``/api/po-approvals``): admins see every PO; other staff see only POs
they own (owner_emp_code == their emp_code), not POs of suppliers merely
assigned to them. Employee portal
(``/api/eportal/po-approvals``): only POs whose owner_emp_code is the employee's.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.deps import get_current_employee, get_current_staff
from ..database import get_db
from ..models.procurement import ProcurementRecord
from ..models.user import User
from ..services import po_release_service as svc
from ..services.staff_scope import StaffScopeDep

router = APIRouter(prefix="/api/po-approvals", tags=["po-approvals"])
eportal_router = APIRouter(prefix="/api/eportal/po-approvals", tags=["po-approvals"])

R = ProcurementRecord


class PoReleaseLine(BaseModel):
    id: int
    material_name: str
    crm_no: Optional[str] = None
    qty: Optional[float] = None
    uom: Optional[str] = None
    rate: Optional[float] = None
    need_date: Optional[date] = None
    signal: Optional[str] = None


class PoReleaseGroup(BaseModel):
    key: str
    supplier_name: Optional[str] = None
    po_ref: str
    supplier_po_nos: list[str] = []
    customer_name: Optional[str] = None
    owner_emp_code: Optional[str] = None
    created_by: Optional[str] = None
    po_date: Optional[date] = None
    earliest_need: Optional[date] = None
    value: Optional[float] = None
    signal: Optional[str] = None
    status: str
    requested_at: Optional[datetime] = None
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    reason: Optional[str] = None
    # Email Master (read-only): YES when the supplier has an active mapping.
    email_mapped: bool = False
    supplier_emails: list[str] = []
    lines: list[PoReleaseLine] = []


class PoReleaseList(BaseModel):
    items: list[PoReleaseGroup]
    counts: dict[str, int]


class PoReleaseIn(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=200)


class PoHoldIn(BaseModel):
    key: str
    reason: str


class PoReleaseResult(BaseModel):
    done: list[str] = []
    errors: list[str] = []


def _list(db: Session, conds: list[Any], status: str, search: Optional[str]) -> PoReleaseList:
    status = status.upper()
    if status not in svc.STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(svc.STATUSES)}")
    # Catch lines that became CRM-approved since the last sync.
    svc.sync_pending(db)
    return PoReleaseList(**svc.list_groups(db, conds, status=status, search=search))


def _release(db: Session, keys: list[str], user: User, conds: list[Any]) -> PoReleaseResult:
    res = PoReleaseResult()
    released: list[list[ProcurementRecord]] = []
    for key in keys:
        try:
            released.append(svc.release(db, key, user=user, scope_conds=conds))
            res.done.append(key)
        except svc.ReleaseError as e:
            res.errors.append(str(e))
    db.commit()
    for lines in released:
        svc.notify_supplier_released(db, lines)
    return res


def _hold(db: Session, body: PoHoldIn, user: User, conds: list[Any]) -> PoReleaseResult:
    if not body.reason.strip():
        raise HTTPException(400, "A reason is required to hold a PO")
    try:
        svc.hold(db, body.key, user=user, reason=body.reason, scope_conds=conds)
    except svc.ReleaseError as e:
        return PoReleaseResult(errors=[str(e)])
    db.commit()
    return PoReleaseResult(done=[body.key])


# ── Staff ─────────────────────────────────────────────────────────────────────
def _staff_conds(user: User, scope, mine: bool = False) -> list[Any]:
    conds: list[Any] = []
    if scope is not None:
        # Non-admin: strictly their own POs, whatever suppliers are assigned to them.
        mine = True
    if mine:
        conds.append(R.owner_emp_code == (user.emp_code or "\0"))
    return conds


@router.get("", response_model=PoReleaseList)
def staff_list(status: str = Query("PENDING"), mine: bool = False, search: Optional[str] = None,
               db: Session = Depends(get_db), user: User = Depends(get_current_staff),
               scope: StaffScopeDep = None):
    return _list(db, _staff_conds(user, scope, mine), status, search)


@router.post("/release", response_model=PoReleaseResult)
def staff_release(body: PoReleaseIn, db: Session = Depends(get_db),
                  user: User = Depends(get_current_staff), scope: StaffScopeDep = None):
    return _release(db, body.keys, user, _staff_conds(user, scope))


@router.post("/hold", response_model=PoReleaseResult)
def staff_hold(body: PoHoldIn, db: Session = Depends(get_db),
               user: User = Depends(get_current_staff), scope: StaffScopeDep = None):
    return _hold(db, body, user, _staff_conds(user, scope))


# ── Employee portal ───────────────────────────────────────────────────────────
def _emp_conds(user: User) -> list[Any]:
    return [R.owner_emp_code == (user.emp_code or "\0")]


@eportal_router.get("", response_model=PoReleaseList)
def emp_list(status: str = Query("PENDING"), search: Optional[str] = None,
             db: Session = Depends(get_db), user: User = Depends(get_current_employee)):
    return _list(db, _emp_conds(user), status, search)


@eportal_router.post("/release", response_model=PoReleaseResult)
def emp_release(body: PoReleaseIn, db: Session = Depends(get_db),
                user: User = Depends(get_current_employee)):
    return _release(db, body.keys, user, _emp_conds(user))


@eportal_router.post("/hold", response_model=PoReleaseResult)
def emp_hold(body: PoHoldIn, db: Session = Depends(get_db),
             user: User = Depends(get_current_employee)):
    return _hold(db, body, user, _emp_conds(user))
