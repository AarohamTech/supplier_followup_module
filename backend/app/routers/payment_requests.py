"""Payment requests (requester side) and the Account Workload Report.

Three surfaces over one service (services/payment_request_service.py):

  /api/payment-requests          staff requester (writes need role `user`+)
  /api/eportal/payment-requests  employee-portal requester (own POs only)
  /api/account-workload          Account Department (role `account`) + admin

Requesters only ever see their own requests. Every rule lives in the service;
these handlers parse input, enforce who may call, and map errors to HTTP.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from ..core.deps import get_account_processor, get_current_employee, get_current_user
from ..database import get_db
from ..models.user import User
from ..schemas.payment_request import CellEditIn, PaymentRequestCreate, PaymentRequestUpdate, VersionIn
from ..services import attachment_service
from ..services import payment_request_service as svc
from .attachments import attachment_response


def _run(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except svc.PaymentRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))


def _fields(body) -> dict[str, Any]:
    return body.model_dump(exclude_unset=True, exclude={"submit", "version"})


async def _read_upload(file: UploadFile) -> bytes:
    if not attachment_service.storage_enabled():
        raise HTTPException(503, attachment_service.disabled_reason())
    return await file.read()


# ── Requester surfaces (same handlers, different login type) ─────────────────
def _requester_router(prefix: str, user_dep: Callable[..., User], tags: list[str]) -> APIRouter:
    router = APIRouter(prefix=prefix, tags=tags)

    @router.get("")
    def list_mine(
        view: Optional[str] = None,
        q: Optional[str] = None,
        page: int = 1,
        size: int = 50,
        user: User = Depends(user_dep),
        db: Session = Depends(get_db),
    ) -> dict:
        return svc.list_own(db, user, view=(view or "").upper() or None, q=q, page=page, size=size)

    @router.get("/po-options")
    def po_options(q: Optional[str] = None, user: User = Depends(user_dep), db: Session = Depends(get_db)) -> list:
        return svc.search_pos(db, user, q)

    @router.post("", status_code=201)
    def create(body: PaymentRequestCreate, user: User = Depends(user_dep), db: Session = Depends(get_db)) -> dict:
        r = _run(lambda: svc.create(db, user, _fields(body), submit=body.submit))
        return svc.detail_out(db, r, user, as_account=False)

    @router.get("/{request_id}")
    def detail(request_id: int, user: User = Depends(user_dep), db: Session = Depends(get_db)) -> dict:
        r = _run(lambda: svc.get_own(db, user, request_id))
        return svc.detail_out(db, r, user, as_account=False)

    @router.patch("/{request_id}")
    def update(request_id: int, body: PaymentRequestUpdate, user: User = Depends(user_dep),
               db: Session = Depends(get_db)) -> dict:
        r = _run(lambda: svc.update_own(db, user, request_id, _fields(body), body.version))
        return svc.detail_out(db, r, user, as_account=False)

    @router.post("/{request_id}/submit")
    def submit(request_id: int, body: VersionIn, user: User = Depends(user_dep), db: Session = Depends(get_db)) -> dict:
        r = _run(lambda: svc.submit(db, user, request_id, body.version))
        return svc.detail_out(db, r, user, as_account=False)

    @router.delete("/{request_id}")
    def delete(request_id: int, user: User = Depends(user_dep), db: Session = Depends(get_db)) -> dict:
        _run(lambda: svc.delete_draft(db, user, request_id))
        return {"ok": True}

    @router.post("/{request_id}/attachments", status_code=201)
    async def upload(
        request_id: int,
        doc_kind: str = Form("PO"),
        file: UploadFile = File(...),
        user: User = Depends(user_dep),
        db: Session = Depends(get_db),
    ) -> dict:
        data = await _read_upload(file)
        r = _run(lambda: svc.get_own(db, user, request_id))
        if not svc.requester_can_edit(r):
            raise HTTPException(400, "Documents can be added while the request is a draft or marked Wrong Details.")
        try:
            att = svc.add_attachment(db, user, r, kind=doc_kind, data=data, filename=file.filename,
                                     content_type=file.content_type)
        except svc.PaymentRequestError as exc:
            raise HTTPException(exc.status_code, str(exc))
        except ValueError as exc:  # attachment_service validation (size / empty)
            raise HTTPException(422, str(exc))
        return {**attachment_service.out(att), "doc_kind": att.doc_kind}

    @router.get("/{request_id}/attachments/{attachment_id}/download")
    def download(request_id: int, attachment_id: int, user: User = Depends(user_dep),
                 db: Session = Depends(get_db)) -> Response:
        _run(lambda: svc.get_own(db, user, request_id))
        att = _run(lambda: svc.attachment_of(db, request_id, attachment_id))
        return attachment_response(att)

    return router


# Staff requesters: mounted in main.py behind `require_writer_for_writes`
# (staff only; viewers read-only, so they can't raise requests).
router = _requester_router("/api/payment-requests", get_current_user, ["payment-requests"])
# Employee-portal requesters: own POs only (enforced in the service's PO scope).
eportal_router = _requester_router("/api/eportal/payment-requests", get_current_employee, ["eportal-payment-requests"])


# ── Account Workload Report ──────────────────────────────────────────────────
account_router = APIRouter(
    prefix="/api/account-workload",
    tags=["account-workload"],
    dependencies=[Depends(get_account_processor)],
)


def _filters(
    q: Optional[str] = None,
    request_no: Optional[str] = None,
    requested_by: Optional[str] = None,
    company: Optional[str] = None,
    supplier: Optional[str] = None,
    customer: Optional[str] = None,
    po: Optional[str] = None,
    sale_bill: Optional[str] = None,
    edited_by: Optional[str] = None,
    gst_status: Optional[str] = None,
    sunil_status: Optional[str] = None,
    payment_status: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
) -> dict[str, Any]:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "'From' date is after the 'To' date.")
    return {k: v for k, v in locals().items() if v not in (None, "")}


@account_router.get("/summary")
def summary(f: dict = Depends(_filters), db: Session = Depends(get_db)) -> dict:
    return _run(lambda: svc.summary(db, f))


@account_router.get("/requests")
def list_requests(
    f: dict = Depends(_filters),
    page: int = 1,
    size: int = Query(100, le=500),
    sort: str = "-timestamp",
    db: Session = Depends(get_db),
) -> dict:
    return _run(lambda: svc.list_for_account(db, f, page=page, size=size, sort=sort))


@account_router.get("/changes")
def changes(db: Session = Depends(get_db)) -> dict:
    return {"token": svc.change_token(db)}


@account_router.get("/export")
def export(f: dict = Depends(_filters), db: Session = Depends(get_db)) -> StreamingResponse:
    data = _run(lambda: svc.export_xlsx(db, f))
    name = f"advance-payment-sheet-{date.today().isoformat()}.xlsx"
    return StreamingResponse(
        iter([data]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@account_router.get("/requests/{request_id}")
def account_detail(request_id: int, user: User = Depends(get_account_processor), db: Session = Depends(get_db)) -> dict:
    r = _run(lambda: svc.get_on_sheet(db, request_id))
    return svc.detail_out(db, r, user, as_account=True)


@account_router.patch("/requests/{request_id}")
def edit_cell(request_id: int, body: CellEditIn, user: User = Depends(get_account_processor),
              db: Session = Depends(get_db)) -> dict:
    """Edit one sheet cell. `expected` is the value the user saw; if the cell
    changed since, 409 (the client reloads the sheet)."""
    check = "expected" in body.model_fields_set
    r = _run(lambda: svc.update_cell(db, user, request_id, body.field, body.value,
                                     expected=body.expected, check_expected=check))
    db.refresh(r)
    return svc.row_out(r, svc.attachments_for(db, [r.id]).get(r.id, []))


@account_router.post("/requests/{request_id}/attachments", status_code=201)
async def account_upload(
    request_id: int,
    doc_kind: str = Form("PO"),
    file: UploadFile = File(...),
    user: User = Depends(get_account_processor),
    db: Session = Depends(get_db),
) -> dict:
    data = await _read_upload(file)
    r = _run(lambda: svc.get_on_sheet(db, request_id))
    try:
        att = svc.add_attachment(db, user, r, kind=doc_kind, data=data, filename=file.filename,
                                 content_type=file.content_type)
    except svc.PaymentRequestError as exc:
        raise HTTPException(exc.status_code, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {**attachment_service.out(att), "doc_kind": att.doc_kind}


@account_router.get("/requests/{request_id}/attachments/{attachment_id}/download")
def account_download(request_id: int, attachment_id: int, db: Session = Depends(get_db)) -> Response:
    _run(lambda: svc.get_on_sheet(db, request_id))
    att = _run(lambda: svc.attachment_of(db, request_id, attachment_id))
    return attachment_response(att)
