"""Authentication router: login, current user, self password change."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_current_user, get_token_claims
from ..core.security import create_access_token, verify_password
from ..database import get_db
from ..models.supplier import SupplierMaster
from ..models.user import User
from ..schemas.company import CompanyBrief
from ..schemas.user import ChangePasswordRequest, LoginRequest, Token, UserOut
from ..services import company_service, user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_out(db: Session, user: User) -> UserOut:
    """UserOut with `supplier_name` populated for supplier portal accounts."""
    out = UserOut.model_validate(user)
    if user.supplier_id is not None:
        supplier = db.get(SupplierMaster, user.supplier_id)
        if supplier is not None:
            out.supplier_name = supplier.supplier_name
    return out


#: `client` claim on tokens issued to the Android app.
MOBILE_CLIENT = "mobile"


def _mobile_expire_minutes() -> int:
    return settings.MOBILE_TOKEN_EXPIRE_DAYS * 24 * 60


def _issue_login(
    payload: LoginRequest,
    db: Session,
    *,
    expires_minutes: int,
    extra: dict | None = None,
) -> Token:
    """Check credentials and issue a token. Shared by web and mobile login."""
    if payload.username:
        user = user_service.authenticate_by_username(db, payload.username, payload.password)
    else:
        user = user_service.authenticate(db, payload.email, payload.password, payload.company)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )
    active = company_service.resolve_login_company(db, user, payload.company)
    claims = dict(extra or {})
    if active is not None:
        claims["company"] = active.code
    token = create_access_token(
        subject=user.id, role=user.role, email=user.email,
        expires_minutes=expires_minutes, extra=claims or None,
    )
    return Token(
        access_token=token,
        expires_in=expires_minutes * 60,
        user=user_out(db, user),
        company=CompanyBrief.model_validate(active) if active is not None else None,
    )


@router.post("/login", response_model=Token)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> Token:
    return _issue_login(payload, db, expires_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)


@router.post("/mobile/login", response_model=Token)
def mobile_login(payload: LoginRequest, db: Session = Depends(get_db)) -> Token:
    """Android app login: same credentials as /login, a 7-day bearer token."""
    return _issue_login(
        payload, db,
        expires_minutes=_mobile_expire_minutes(),
        extra={"client": MOBILE_CLIENT},
    )


@router.get("/companies", response_model=list[CompanyBrief])
def list_companies(db: Session = Depends(get_db)) -> list[CompanyBrief]:
    return [CompanyBrief.model_validate(c) for c in company_service.list_active(db)]


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> UserOut:
    return user_out(db, user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if not verify_password(payload.current_password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    # The user is setting their own password → clear any force-change flag
    # (e.g. a supplier completing the first-login change).
    user_service.set_password(db, user, payload.new_password, must_change=False)
    return {"ok": True}


class SwitchCompanyRequest(BaseModel):
    company: str


@router.post("/switch-company", response_model=Token)
def switch_company(
    payload: SwitchCompanyRequest,
    user: User = Depends(get_current_user),
    claims: dict = Depends(get_token_claims),
    db: Session = Depends(get_db),
) -> Token:
    # Supplier portal accounts are external and scoped to one company's supplier
    # master — they stay pinned. Staff (any role) and employee portal logins are
    # internal to the group and may move between companies.
    if user.supplier_id is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Supplier accounts cannot switch company")
    target = company_service.get_by_code(db, payload.company)
    if target is None or not target.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Unknown or inactive company")
    # A mobile token stays a mobile token, or switching company in the Android
    # app would cut its 7-day session to the 8-hour web lifetime.
    extra: dict = {"company": target.code}
    if claims.get("client") == MOBILE_CLIENT:
        extra["client"] = MOBILE_CLIENT
        minutes = _mobile_expire_minutes()
    else:
        minutes = settings.ACCESS_TOKEN_EXPIRE_MINUTES
    token = create_access_token(subject=user.id, role=user.role, email=user.email,
                                expires_minutes=minutes, extra=extra)
    return Token(
        access_token=token,
        expires_in=minutes * 60,
        user=user_out(db, user),
        company=CompanyBrief.model_validate(target),
    )
