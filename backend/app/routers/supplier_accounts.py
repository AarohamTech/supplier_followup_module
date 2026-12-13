"""Management of supplier portal logins (Email Master). Every route requires an
internal account with role `user` or higher (user, manager, admin).

Supplier logins are `User` rows with `role="supplier"` and a `supplier_id`. They
are provisioned from Email Master mappings (see services/supplier_account_service);
this router lets an admin review them and reset passwords / toggle access.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..core.deps import require_staff_writer
from ..database import get_db
from ..models.user import User
from ..models.supplier import SupplierMaster
from ..schemas.user import UserOut
from ..services import supplier_account_service as svc
from ..services.staff_scope import StaffScopeDep

router = APIRouter(
    prefix="/api/supplier-accounts",
    tags=["supplier-accounts"],
    dependencies=[Depends(require_staff_writer)],
)


def _allowed(db: Session, scope, supplier_id: int | None) -> bool:
    """Admins (scope None) see every supplier; others only their own."""
    if scope is None:
        return True
    sup = db.get(SupplierMaster, supplier_id) if supplier_id is not None else None
    return sup is not None and scope.allows_supplier(sup.supplier_name, sup.id)


def _load_supplier_user(db: Session, user_id: int, scope=None) -> User:
    user = db.get(User, user_id)
    # `users` is shared by every company: only touch logins of the company the
    # caller is switched into — and only supplier logins, never staff accounts.
    if (user is None or user.supplier_id is None or not svc.login_in_active_company(db, user)
            or not _allowed(db, scope, user.supplier_id)):
        raise HTTPException(status_code=404, detail="Supplier login not found")
    return user


@router.get("", response_model=list[UserOut])
def list_logins(
    db: Session = Depends(get_db),
    supplier_id: int | None = Query(default=None),
    scope: StaffScopeDep = None,
) -> list[User]:
    if supplier_id is not None:
        if not _allowed(db, scope, supplier_id):
            return []
        return svc.list_supplier_logins(db, supplier_id)
    from sqlalchemy import select

    rows = db.scalars(
        select(User)
        .where(User.supplier_id.is_not(None), svc.active_company_filter(db))
        .order_by(User.email)
    ).all()
    return [u for u in rows if _allowed(db, scope, u.supplier_id)]


@router.post("/{user_id}/reset-password")
def reset_password(user_id: int, db: Session = Depends(get_db), scope: StaffScopeDep = None) -> dict:
    user = _load_supplier_user(db, user_id, scope)
    result = svc.reset_supplier_login_password(db, user)
    return {"ok": True, **result}


@router.post("/{user_id}/deactivate", response_model=UserOut)
def deactivate(user_id: int, db: Session = Depends(get_db), scope: StaffScopeDep = None) -> User:
    user = _load_supplier_user(db, user_id, scope)
    user.is_active = False
    db.commit()
    db.refresh(user)
    return user


@router.post("/{user_id}/activate", response_model=UserOut)
def activate(user_id: int, db: Session = Depends(get_db), scope: StaffScopeDep = None) -> User:
    user = _load_supplier_user(db, user_id, scope)
    user.is_active = True
    db.commit()
    db.refresh(user)
    return user
