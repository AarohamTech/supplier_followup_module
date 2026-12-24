"""Payment requests (requester side) and the Account Workload Report.

Three surfaces over one service (services/payment_request_service.py):

  /api/payment-requests          staff requester (writes need role `user`+)
  /api/eportal/payment-requests  employee-portal requester (own POs only)
  /api/account-workload          Account Department (role `account`) + admin

Requesters only ever see their own requests. Every rule lives in the service;
these handlers parse input, enforce who may call, and map errors to HTTP.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Callable, Iterator, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from ..core.deps import get_account_processor, get_current_employee, get_current_user
from ..core.tenant import get_current_schema, use_company
from ..database import SessionLocal, engine, get_db
from ..models.user import User
from ..schemas.payment_request import CellEditIn, PaymentRequestCreate, PaymentRequestUpdate, VersionIn
from ..services import attachment_service, company_service
from ..services import payment_request_service as svc
from .attachments import attachment_response

log = logging.getLogger(__name__)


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


# Every company keeps its own requests (one schema each), but Accounts works one
# sheet: the list, summary, live-update token and export read every active
# company. A row action sends `company_key` (the row's company) so it reaches
# that company's schema.
def _company_session(schema: str) -> Session:
    """A session pinned to one company's schema for its whole life. It owns one
    connection (search_path is set when that connection is checked out), so a
    commit can't hand later queries a connection set to another company."""
    with use_company(schema):
        conn = engine.connect()
    s = SessionLocal(bind=conn)
    s.info["own_connection"] = conn
    return s


def _close_company_session(s: Session) -> None:
    s.close()
    conn = s.info.get("own_connection")
    if conn is not None:
        conn.close()


def _current_company(db: Session):
    return company_service.get_by_schema(db, get_current_schema()) or company_service.get_default(db)


def _single_schema(db: Session) -> bool:
    # SQLite (tests) has no schemas: every "company" is the same database.
    return db.get_bind().dialect.name == "sqlite"


def _sheet_sources(db: Session = Depends(get_db)) -> Iterator[list[svc.SheetSource]]:
    current = _current_company(db)
    if _single_schema(db) or current is None:
        yield [svc.SheetSource(current.code if current else None, current.display_name if current else None, db)]
        return
    opened: list[Session] = []
    try:
        srcs = []
        for c in company_service.list_active(db):
            if c.schema_name == current.schema_name:
                srcs.append(svc.SheetSource(c.code, c.display_name, db))
                continue
            try:
                s = _company_session(c.schema_name)
            except Exception:  # noqa: BLE001 — one company unreachable must not blank the sheet
                log.exception("Account sheet: could not open company %s; showing the others", c.code)
                continue
            opened.append(s)
            srcs.append(svc.SheetSource(c.code, c.display_name, s))
        if not any(src.db is db for src in srcs):  # the current company was switched off
            srcs.insert(0, svc.SheetSource(current.code, current.display_name, db))
        yield srcs
    finally:
        for s in opened:
            _close_company_session(s)


def _row_source(
    company_key: Optional[str] = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
) -> Iterator[svc.SheetSource]:
    current = _current_company(db)
    here = svc.SheetSource(current.code if current else None, current.display_name if current else None, db)
    if not company_key or current is None or company_key == current.code or _single_schema(db):
        yield here
        return
    c = company_service.get_by_code(db, company_key)
    if c is None or not c.is_active:
        raise HTTPException(404, "Unknown company.")
    s = _company_session(c.schema_name)
    try:
        yield svc.SheetSource(c.code, c.display_name, s)
    finally:
        _close_company_session(s)


@account_router.get("/summary")
def summary(f: dict = Depends(_filters), srcs: list = Depends(_sheet_sources)) -> dict:
    return _run(lambda: svc.summary_for_sheet(srcs, f))


@account_router.get("/requests")
def list_requests(
    f: dict = Depends(_filters),
    page: int = 1,
    size: int = Query(100, le=500),
    sort: str = "-timestamp",
    srcs: list = Depends(_sheet_sources),
) -> dict:
    return _run(lambda: svc.list_for_sheet(srcs, f, page=page, size=size, sort=sort))


@account_router.get("/changes")
def changes(srcs: list = Depends(_sheet_sources)) -> dict:
    return {"token": svc.sheet_change_token(srcs)}


@account_router.get("/export")
def export(f: dict = Depends(_filters), srcs: list = Depends(_sheet_sources)) -> StreamingResponse:
    data = _run(lambda: svc.export_sheet(srcs, f))
    name = f"advance-payment-sheet-{date.today().isoformat()}.xlsx"
    return StreamingResponse(
        iter([data]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@account_router.get("/requests/{request_id}")
def account_detail(request_id: int, user: User = Depends(get_account_processor),
                   src: svc.SheetSource = Depends(_row_source)) -> dict:
    db = src.db
    r = _run(lambda: svc.get_on_sheet(db, request_id))
    return svc.tag_row(svc.detail_out(db, r, user, as_account=True), src)


@account_router.patch("/requests/{request_id}")
def edit_cell(request_id: int, body: CellEditIn, user: User = Depends(get_account_processor),
              src: svc.SheetSource = Depends(_row_source)) -> dict:
    """Edit one sheet cell. `expected` is the value the user saw; if the cell
    changed since, 409 (the client reloads the sheet)."""
    check = "expected" in body.model_fields_set
    db = src.db
    r = _run(lambda: svc.update_cell(db, user, request_id, body.field, body.value,
                                     expected=body.expected, check_expected=check))
    db.refresh(r)
    return svc.tag_row(svc.row_out(r, svc.attachments_for(db, [r.id]).get(r.id, [])), src)


@account_router.post("/requests/{request_id}/attachments", status_code=201)
async def account_upload(
    request_id: int,
    doc_kind: str = Form("PO"),
    file: UploadFile = File(...),
    user: User = Depends(get_account_processor),
    src: svc.SheetSource = Depends(_row_source),
) -> dict:
    db = src.db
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
def account_download(request_id: int, attachment_id: int, src: svc.SheetSource = Depends(_row_source)) -> Response:
    db = src.db
    _run(lambda: svc.get_on_sheet(db, request_id))
    att = _run(lambda: svc.attachment_of(db, request_id, attachment_id))
    return attachment_response(att)
