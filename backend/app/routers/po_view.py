"""Purchase Orders view (the "Orders" page): POs, material lines, per-PO detail
(materials + communication) and cancellation requests.

Access: any staff ``user`` and above (viewer excluded). Admins see every PO;
users and managers see only their own POs — lines they own (emp code) plus
suppliers assigned to them, the same StaffScope rule as the Hub and PO
Approvals. Users and managers can also request cancellation of their own PO
lines (same flow as admin); the cancel-requests list, owner filter and PO PDF
stay admin-only."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.deps import get_current_user, require_admin, require_writer
from ..database import get_db
from ..models.procurement import ProcurementRecord
from ..models.user import User
from ..services import po_cancel_service, po_view_service
from ..services.staff_scope import StaffScope, StaffScopeDep

router = APIRouter(
    prefix="/api/po-view",
    tags=["po-view"],
    dependencies=[Depends(require_writer)],
)


def _scope(staff: StaffScope | None):
    """SQL filter for the caller's POs (None = admin, no filter)."""
    return staff.record_clause(ProcurementRecord) if staff is not None else None


class PoCancelIn(BaseModel):
    remark: str | None = None


class CancelRequestIn(BaseModel):
    """Lines to cancel (any number of POs) and the reason sent to the ERP."""
    line_ids: list[int] = Field(min_length=1, max_length=po_cancel_service.MAX_LINES)
    remark: str = Field(min_length=1, max_length=500)
    # Optional per-line reason; defaults to `remark`.
    line_remarks: dict[int, str] | None = None


def _cancel_http(exc: po_cancel_service.CancelRequestError) -> HTTPException:
    return HTTPException(exc.status, exc.detail())


def _who(user: User) -> dict:
    return {
        "requested_by": user.emp_code or user.email,
        "requested_by_name": user.full_name or user.email,
        "requested_by_user_id": user.id,
    }


@router.get("/cancel-requests", dependencies=[Depends(require_admin)])
def cancel_requests(db: Session = Depends(get_db)) -> dict:
    items = po_view_service.cancel_requests(db)
    return {"items": items, "total": len(items)}


@router.post("/cancel-requests", status_code=201)
def create_cancel_request(
    payload: CancelRequestIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict:
    """Cancel any set of material lines, across POs, in one ERP request.
    Admins: any line; users/managers: only their own lines (404 otherwise)."""
    who = _who(user)
    try:
        return po_cancel_service.create_cancel_request(
            db,
            line_ids=payload.line_ids,
            created_by=who["requested_by"],
            created_by_name=who["requested_by_name"],
            created_by_user_id=who["requested_by_user_id"],
            remark=payload.remark,
            line_remarks=payload.line_remarks,
            scope_clause=_scope(staff),
        )
    except po_cancel_service.CancelRequestError as exc:
        raise _cancel_http(exc) from exc


@router.get("/cancel-requests/export", dependencies=[Depends(require_admin)])
def cancel_requests_export(db: Session = Depends(get_db)):
    from io import BytesIO

    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font

    items = po_view_service.cancel_requests(db)
    wb = Workbook()
    ws = wb.active
    ws.title = "Cancel Requests"
    headers = [
        "PO No", "PO Ref", "Supplier", "Material", "Qty", "UOM", "Customer",
        "Status", "Requested By", "Requester Code", "Requested At", "Reason", "Request ID",
        "ERP Decision By", "ERP Decision At", "ERP Remark", "Closed",
    ]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in items:
        at = r["cancel_requested_at"]
        ws.append([
            r["supplier_po_no"], r["po_short_ref"], r["supplier_name"],
            r["material_name"], r["qty"], r["uom"], r["customer_name"],
            r["cancellation_status"],
            r["cancel_requested_by_name"] or r["cancel_requested_by"], r["cancel_requested_by"],
            at.strftime("%Y-%m-%d %H:%M") if isinstance(at, datetime) else at,
            r["cancel_remark"], r["cancel_request_id"], r["cancel_decided_by"],
            r["cancel_decided_at"].strftime("%Y-%m-%d %H:%M") if isinstance(r["cancel_decided_at"], datetime) else r["cancel_decided_at"],
            r["cancel_decision_remark"], "YES" if r["closed"] else "",
        ])
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    stamp = date.today().isoformat()
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="po-cancel-requests-{stamp}.xlsx"'},
    )


@router.get("/pos")
def list_pos(
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    include_closed: bool = Query(default=False),
    staff: StaffScopeDep = None,
) -> dict:
    items, total = po_view_service.grouped_pos(
        db, search=search, page=page, size=size, include_closed=include_closed,
        scope_clause=_scope(staff),
    )
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/lines")
def list_lines(
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    owner: str | None = Query(default=None),
    signal: str | None = Query(default=None),
    po_status: str | None = Query(default=None),
    supplier_name: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    include_closed: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    staff: StaffScopeDep = None,
) -> dict:
    """Material-wise PO lines for the Orders page (one row per material)."""
    items, total = po_view_service.material_lines(
        db, search=search, owner_emp_code=owner, signal=signal, po_status=po_status,
        supplier_name=supplier_name,
        date_from=datetime.combine(date_from, datetime.min.time()) if date_from else None,
        date_to=datetime.combine(date_to, datetime.max.time()) if date_to else None,
        include_closed=include_closed, page=page, size=size,
        scope_clause=_scope(staff),
    )
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/line-owners", dependencies=[Depends(require_admin)])
def list_line_owners(db: Session = Depends(get_db)) -> dict:
    return {"owners": po_view_service.line_owners(db)}


@router.post("/lines/{record_id}/request-cancel")
def request_line_cancel(
    record_id: int,
    payload: PoCancelIn | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict:
    """Material-wise cancellation: one PO line, with the requester's remark.
    Admins can cancel any line; users/managers only their own (404 otherwise)."""
    try:
        result = po_cancel_service.request_line_cancellation(
            db,
            record_id=record_id,
            remark=payload.remark if payload else None,
            scope_clause=_scope(staff),
            **_who(user),
        )
    except po_cancel_service.CancelRequestError as exc:
        raise _cancel_http(exc) from exc
    if result is None:
        raise HTTPException(404, "PO line not found")
    return result


@router.get("/pos/{supplier_po_no}/detail")
def po_detail(
    supplier_po_no: str,
    supplier_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict:
    detail = po_view_service.po_detail(
        db, supplier_po_no=supplier_po_no, supplier_name=supplier_name,
        scope_clause=_scope(staff),
    )
    if detail is None:
        raise HTTPException(404, "PO not found")
    return detail


@router.post("/pos/{supplier_po_no}/request-cancel")
def request_cancel(
    supplier_po_no: str,
    payload: PoCancelIn | None = None,
    supplier_name: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict:
    """Raise a cancellation for the whole PO. Admins: all lines, any owner;
    users/managers: only their own lines of that PO (404 if they own none)."""
    try:
        result = po_cancel_service.request_cancellation(
            db,
            supplier_po_no=supplier_po_no,
            supplier_name=supplier_name,
            owner_emp_code=None,
            remark=payload.remark if payload else None,
            scope_clause=_scope(staff),
            **_who(user),
        )
    except po_cancel_service.CancelRequestError as exc:
        raise _cancel_http(exc) from exc
    if result is None:
        raise HTTPException(404, "PO not found")
    return result


@router.post("/cancel-requests/resend-unsent", dependencies=[Depends(require_admin)])
def resend_unsent_cancel_requests(db: Session = Depends(get_db)) -> dict:
    """Send every open request the ERP has not acknowledged yet, in this company."""
    return po_cancel_service.resend_unsent_requests(db)


@router.get("/cancel-requests/erp-lines", dependencies=[Depends(require_admin)])
def cancel_request_erp_lines(
    status: str = Query(default="PENDING", pattern="(?i)^(PENDING|CANCELLED|REJECTED|ALL)$"),
    include_crm_fields: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """All cancel-request lines of this company in one flat list, with the ERP
    field names (RequestId, PoNo, CustMaterialCode, PoMaterialCode, RefTrnNo ...).
    Nothing is sent. Declared before /{request_id} so "erp-lines" is not an id."""
    want = None if status.upper() == "ALL" else status
    return po_cancel_service.erp_lines(db, status=want, include_crm_fields=include_crm_fields)


@router.get("/cancel-requests/{request_id}", dependencies=[Depends(require_admin)])
def cancel_request_detail(request_id: str, db: Session = Depends(get_db)) -> dict:
    """One request: what was sent, the ERP acknowledgement and each line's decision."""
    detail = po_cancel_service.request_detail(db, request_id)
    if detail is None:
        raise HTTPException(404, f"Unknown RequestId {request_id}")
    return detail


@router.get("/cancel-requests/{request_id}/erp-payload", dependencies=[Depends(require_admin)])
def cancel_request_erp_payload(request_id: str, db: Session = Depends(get_db)) -> dict:
    """The exact JSON body H-Connect POSTs to the ERP for this request (nothing is sent)."""
    try:
        return po_cancel_service.preview_erp_payload(db, request_id)
    except po_cancel_service.CancelRequestError as exc:
        raise _cancel_http(exc) from exc


@router.post("/cancel-requests/{request_id}/resend", dependencies=[Depends(require_admin)])
def resend_cancel_request(request_id: str, db: Session = Depends(get_db)) -> dict:
    """Send a request to the ERP again (e.g. it failed), for its still-pending lines."""
    try:
        return po_cancel_service.resend_cancel_request(db, request_id)
    except po_cancel_service.CancelRequestError as exc:
        raise _cancel_http(exc) from exc
