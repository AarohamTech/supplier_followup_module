"""PO cancellation requests (contract: docs/PO_CANCEL_ERP_API_v2.md).

1. A user picks one or more material lines, across any number of POs, with a
   remark. :func:`create_cancel_request` marks them ``PENDING``, stores a
   :class:`PoCancelRequest` with our ``RequestId`` and POSTs one request to the
   ERP (``CRM_CANCEL_API_PATH``). The ERP only acknowledges it.
2. Once the ERP approves or rejects, it calls ``POST /api/webhooks/po-cancel-confirm``,
   which runs :func:`apply_erp_decision`: APPROVED -> ``CANCELLED``,
   REJECTED -> ``REJECTED`` with the ERP's remark. Nothing is cancelled in
   H-Connect without the ERP's APPROVED.

The request body is ``{"Lines": [...]}``: one flat entry per material line with
the request fields (RequestId, Remark ...), the PO fields (PoNo, CancelType ...)
and the line fields (``LineId`` - our ProcurementRecord id, echoed back by the
ERP - plus ``CancelLevel`` and the ERP line keys RefTrnNo, CustMaterialCode,
PoRefTrnNo, PoMaterialCode; see :mod:`po_line_keys` for which are required).
A line missing a required key is never sent. The keys are frozen on the request
when it is raised, so a resend sends the same values.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.po_cancel_request import PoCancelRequest
from ..models.procurement import ProcurementRecord
from .po_line_keys import line_keys, missing_keys, trn_no
from .po_open_lines import is_open_line

log = logging.getLogger(__name__)

PENDING = "PENDING"
CANCELLED = "CANCELLED"
REJECTED = "REJECTED"
APPROVED = "APPROVED"
DECISIONS = (APPROVED, REJECTED)
MAX_LINES = 500
REQUEST_PREFIX = "HC-CXL"
class CancelRequestError(Exception):
    """A request the caller must fix. ``status`` is the HTTP status to return."""

    def __init__(self, status: int, message: str, lines: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.lines = lines or []

    def detail(self) -> dict[str, Any]:
        out: dict[str, Any] = {"message": self.message}
        if self.lines:
            out["lines"] = self.lines
        return out


def _up(v: str | None) -> str:
    return (v or "").strip().upper()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clip(v: str | None, n: int = 500) -> str | None:
    return (v or "").strip()[:n] or None


# ── what may be cancelled ────────────────────────────────────────────────────
def why_not_cancellable(rec: ProcurementRecord) -> str | None:
    """None when the line can be put in a cancel request, else the reason."""
    status = _up(rec.cancellation_status)
    if status == PENDING:
        return f"already pending cancellation ({rec.cancel_request_id or 'earlier request'})"
    if status == CANCELLED:
        return "already cancelled"
    if not is_open_line(rec):
        return "line is closed"
    return _missing_reason(line_keys(rec))


def _missing_reason(keys: dict[str, Any]) -> str | None:
    missing = missing_keys(keys)
    if not missing:
        return None
    return f"missing {', '.join(missing)} (needed by the ERP to find the line)"


def _line_label(rec: ProcurementRecord) -> dict[str, Any]:
    return {
        "LineId": rec.id,
        "PoNo": rec.supplier_po_no,
        "SupplierName": rec.supplier_name,
        "MaterialName": rec.material_name,
    }


# ── create + send ────────────────────────────────────────────────────────────
def create_cancel_request(
    db: Session,
    *,
    line_ids: Iterable[int],
    created_by: str | None,
    created_by_name: str | None = None,
    created_by_user_id: int | None = None,
    remark: str | None = None,
    line_remarks: dict[int, str] | None = None,
    owner_emp_code: str | None = None,
    scope_clause: Any = None,
) -> dict[str, Any]:
    """Mark the lines PENDING, store the request and send it to the ERP.

    ``owner_emp_code`` (employee portal) or ``scope_clause`` (a staff user's
    StaffScope) limits the lines to the caller's own POs. Raises
    :class:`CancelRequestError` when nothing should be sent: no lines, unknown or
    foreign lines (404), or lines that cannot be cancelled (409). The ERP call
    itself never raises: its outcome is in ``external``.
    """
    ids = list(dict.fromkeys(int(i) for i in line_ids))
    if not ids:
        raise CancelRequestError(422, "Select at least one material line")
    if len(ids) > MAX_LINES:
        raise CancelRequestError(422, f"At most {MAX_LINES} lines per request")

    stmt = select(ProcurementRecord).where(ProcurementRecord.id.in_(ids))
    if scope_clause is not None:
        stmt = stmt.where(scope_clause)
    rows = list(db.scalars(stmt).all())
    by_id = {r.id: r for r in rows}
    missing = [
        i for i in ids
        if i not in by_id or (owner_emp_code and by_id[i].owner_emp_code != owner_emp_code)
    ]
    if missing:
        raise CancelRequestError(
            404, "Some lines were not found among your POs",
            [{"LineId": i, "reason": "not found"} for i in missing],
        )
    blocked = [
        {**_line_label(by_id[i]), "reason": reason}
        for i in ids if (reason := why_not_cancellable(by_id[i]))
    ]
    if blocked:
        raise CancelRequestError(409, "Some lines cannot be cancelled", blocked)

    remark = _clip(remark)
    line_remarks = {int(k): v for k, v in (line_remarks or {}).items()}
    now = _utcnow()
    req = PoCancelRequest(
        created_by_user_id=created_by_user_id,
        created_by=_clip(created_by, 64),
        created_by_name=_clip(created_by_name, 255),
        remark=remark,
        line_ids=ids,
        line_keys={str(i): line_keys(by_id[i]) for i in ids},
        status="OPEN",
    )
    db.add(req)
    db.flush()
    req.request_id = f"{REQUEST_PREFIX}-{now:%Y%m%d}-{req.id:05d}"

    ordered = [by_id[i] for i in ids]
    for r in ordered:
        r.cancellation_status = PENDING
        r.cancel_requested_by = req.created_by
        r.cancel_requested_at = now
        r.cancel_remark = _clip(line_remarks.get(r.id)) or remark
        r.cancel_request_id = req.request_id
        r.cancel_decided_by = None
        r.cancel_decided_at = None
        r.cancel_decision_remark = None
    db.commit()

    external = send_cancel_request(db, req, ordered)
    return {
        "request_id": req.request_id,
        "cancellation_status": PENDING,
        "records_updated": len(ordered),
        "pos": len({(r.supplier_po_no, _up(r.supplier_name)) for r in ordered}),
        "lines": [_line_label(r) for r in ordered],
        "external": external,
    }


def resend_cancel_request(db: Session, request_id: str) -> dict[str, Any]:
    """Send a stored request to the ERP again (e.g. after it failed), with the
    lines that are still pending in it. Same RequestId, so the ERP can de-duplicate."""
    req = get_request(db, request_id)
    if req is None:
        raise CancelRequestError(404, f"Unknown RequestId {request_id}")
    rows = [
        r for r in _request_lines(db, req)
        if _up(r.cancellation_status) == PENDING and r.cancel_request_id == req.request_id
    ]
    if not rows:
        raise CancelRequestError(409, "No line of this request is still pending")
    keys = _freeze_keys(db, req, rows)
    blocked = [
        {**_line_label(r), "reason": reason}
        for r in rows if (reason := _missing_reason(keys[str(r.id)]))
    ]
    if blocked:
        raise CancelRequestError(409, "Some lines are missing the keys the ERP needs", blocked)
    return {"request_id": req.request_id, "external": send_cancel_request(db, req, rows)}


def _freeze_keys(db: Session, req: PoCancelRequest, rows: list[ProcurementRecord]) -> dict[str, Any]:
    """The request's frozen line keys, adding any line not frozen yet (requests
    raised before keys were frozen) from its current values."""
    keys = dict(req.line_keys or {})
    added = False
    for r in rows:
        if str(r.id) not in keys:
            keys[str(r.id)] = line_keys(r)
            added = True
    if added:
        req.line_keys = keys
        db.commit()
    return keys


def preview_erp_payload(db: Session, request_id: str) -> dict[str, Any]:
    """The exact body a (re)send would POST to the ERP for this request, built
    without sending anything: its still-pending lines, or all lines once decided."""
    req = get_request(db, request_id)
    if req is None:
        raise CancelRequestError(404, f"Unknown RequestId {request_id}")
    lines = _request_lines(db, req)
    rows = [
        r for r in lines
        if _up(r.cancellation_status) == PENDING and r.cancel_request_id == req.request_id
    ] or lines
    return build_cancel_payload(db, req, rows, company_id=_preview_company_id(db, req.company_id))


def _preview_company_id(db: Session, fallback: str | None) -> str | None:
    try:
        from .crm_config import get_current_crm_config

        cfg = get_current_crm_config(db)
        if cfg is not None:
            return cfg.desk_id
    except Exception:  # noqa: BLE001 - preview only; fall back to the stored company
        log.warning("PO cancel preview: could not resolve CRM config", exc_info=True)
    return fallback


def erp_lines(
    db: Session, *, status: str | None = PENDING, include_crm_fields: bool = False
) -> dict[str, Any]:
    """Every cancel-request line as one flat list, in the ERP field names: the
    request and PO fields are repeated on each line. ``status`` filters on the
    line's current cancellation status (None = all). Nothing is sent."""
    want = _up(status) if status else None
    reqs = db.scalars(select(PoCancelRequest).order_by(PoCancelRequest.id)).all()
    company = _preview_company_id(db, None)
    out: list[dict[str, Any]] = []
    for req in reqs:
        rows = [
            r for r in _request_lines(db, req)
            if r.cancel_request_id == req.request_id
            and (want is None or _up(r.cancellation_status) == want)
        ]
        if not rows:
            continue
        out.extend(build_cancel_payload(
            db, req, rows, company_id=company or req.company_id,
            include_crm_fields=include_crm_fields,
        )["Lines"])
    return {"total": len(out), "status": want or "ALL", "lines": out}


def resend_unsent_requests(db: Session) -> dict[str, Any]:
    """Send every open request the ERP has not acknowledged yet (never sent, or
    the last attempt failed). For use once the ERP endpoint is live."""
    reqs = db.scalars(
        select(PoCancelRequest)
        .where(PoCancelRequest.status == "OPEN")
        .where((PoCancelRequest.send_status.is_(None)) | (PoCancelRequest.send_status != "SENT"))
        .order_by(PoCancelRequest.id)
    ).all()
    results = []
    for req in reqs:
        try:
            out = resend_cancel_request(db, req.request_id)
        except CancelRequestError as exc:
            results.append({"request_id": req.request_id, "raised": False, "reason": exc.message})
            continue
        ext = out["external"]
        results.append({"request_id": req.request_id, "raised": bool(ext.get("raised")),
                        "reason": ext.get("reason"), "erp_request_no": ext.get("erp_request_no")})
    return {
        "requests": len(results),
        "sent": sum(1 for r in results if r["raised"]),
        "failed": sum(1 for r in results if not r["raised"]),
        "results": results,
    }


def adopt_legacy_pending(db: Session) -> int:
    """Give a RequestId to lines left PENDING by the old single-PO flow (no
    ``cancel_request_id``), so they can be resent and decided by the ERP.

    Lines raised together (same requester, same moment, same PO) become one
    request. Nothing is sent: an admin resends them. Idempotent; returns the
    number of requests created."""
    rows = db.scalars(
        select(ProcurementRecord)
        .where(func.upper(ProcurementRecord.cancellation_status) == PENDING)
        .where(ProcurementRecord.cancel_request_id.is_(None))
        .order_by(ProcurementRecord.cancel_requested_at, ProcurementRecord.id)
    ).all()
    if not rows:
        return 0

    groups: dict[tuple, list[ProcurementRecord]] = {}
    for r in rows:
        at = r.cancel_requested_at.replace(microsecond=0) if r.cancel_requested_at else None
        groups.setdefault((r.cancel_requested_by, at, *_po_key(r)), []).append(r)

    users = _users_by_identity(db, {k[0] for k in groups if k[0]})
    created = 0
    for (by, at, _po, _sup), lines in groups.items():
        lines.sort(key=lambda r: r.id)
        req = PoCancelRequest(
            created_by_user_id=users.get((by or "").lower()),
            created_by=_clip(by, 64),
            remark=next((r.cancel_remark for r in lines if r.cancel_remark), None),
            line_ids=[r.id for r in lines],
            status="OPEN",
            created_at=at or _utcnow(),
        )
        db.add(req)
        db.flush()
        req.request_id = f"{REQUEST_PREFIX}-{(at or _utcnow()):%Y%m%d}-{req.id:05d}"
        for r in lines:
            r.cancel_request_id = req.request_id
        created += 1
    db.commit()
    log.info("PO cancel: adopted %d legacy pending line(s) into %d request(s)", len(rows), created)
    return created


def _users_by_identity(db: Session, identities: set[str]) -> dict[str, int]:
    """Map requester ids (emp code or email, as stored) to user ids."""
    if not identities:
        return {}
    from ..models.user import User

    lowered = {i.lower() for i in identities}
    out: dict[str, int] = {}
    for u in db.scalars(select(User).where(
        func.lower(User.email).in_(lowered) | func.lower(User.emp_code).in_(lowered)
    )).all():
        for key in (u.email, u.emp_code):
            if key and key.lower() in lowered:
                out.setdefault(key.lower(), u.id)
    return out


def send_cancel_request(
    db: Session, req: PoCancelRequest, rows: list[ProcurementRecord]
) -> dict[str, Any]:
    """POST the request to the ERP for the current company and record the outcome
    on ``req``. Never raises: the lines are already pending locally."""
    result = _post_to_erp(db, req, rows)
    req.send_attempts = (req.send_attempts or 0) + 1
    req.send_status = "SENT" if result.get("raised") else "FAILED"
    req.send_error = None if result.get("raised") else result.get("reason")
    req.erp_http_status = result.get("status_code")
    if "response" in result:
        req.erp_response = result["response"]
    if result.get("raised"):
        req.sent_at = _utcnow()
        erp_no = _erp_request_no(result.get("response"))
        if erp_no:
            req.erp_request_no = erp_no
            result["erp_request_no"] = erp_no
    if result.get("company_id"):
        req.company_id = result["company_id"]
    db.commit()
    return result


def _erp_request_no(body: Any) -> str | None:
    """``ErpRequestNo`` at the top level or inside ``data`` (the ERP's envelope:
    ``{"data": {"ErpRequestNo": ...}, "success": true, "message": ...}``).
    0 means the ERP assigned none."""
    if not isinstance(body, dict):
        return None
    for scope in (body, _ci(body, "data")):
        if not isinstance(scope, dict):
            continue
        v = _ci(scope, "erprequestno")
        if v not in (None, "", 0, "0"):
            return str(v)[:64]
    return None


def _ci(d: dict, key: str) -> Any:
    """Case-insensitive dict lookup."""
    for k, v in d.items():
        if isinstance(k, str) and k.lower() == key:
            return v
    return None


def _erp_refused(body: Any) -> str | None:
    """The ERP's reason when a 2xx reply says ``"success": false``."""
    if isinstance(body, dict) and _ci(body, "success") is False:
        return str(_ci(body, "message") or "ERP replied success=false")[:300]
    return None


def _post_to_erp(db: Session, req: PoCancelRequest, rows: list[ProcurementRecord]) -> dict[str, Any]:
    if not rows:
        return {"raised": False, "reason": "no PO lines"}
    if not getattr(settings, "CRM_CANCEL_API_ENABLED", True):
        return {"raised": False, "reason": "CRM_CANCEL_API_ENABLED is false"}

    from .crm_config import get_current_crm_config

    try:
        cfg = get_current_crm_config(db)
    except Exception as exc:  # noqa: BLE001
        log.exception("PO cancel: could not resolve CRM config")
        return {"raised": False, "reason": f"CRM config error: {exc}"}
    if cfg is None:
        return {"raised": False, "reason": "CRM connection is not configured"}

    payload = build_cancel_payload(db, req, rows, company_id=cfg.desk_id)
    path = (getattr(settings, "CRM_CANCEL_API_PATH", "") or "/api/crm/PoCancelRequest").strip()
    url = f"{cfg.base_url.rstrip('/')}/{path.lstrip('/')}"

    import requests

    from . import crm_ingest_service

    def _post(token: str) -> "requests.Response":
        return requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=settings.CRM_HTTP_TIMEOUT_SECONDS,
        )

    base = {"url": url, "lines": len(rows), "company_id": cfg.desk_id}
    try:
        resp = _post(crm_ingest_service.get_token(cfg))
        if resp.status_code == 401:
            resp = _post(crm_ingest_service.get_token(cfg, force_refresh=True))
        try:
            body: Any = resp.json()
        except ValueError:
            body = (resp.text or "")[:500]
        refused = _erp_refused(body) if 200 <= resp.status_code < 300 else None
        ok = 200 <= resp.status_code < 300 and refused is None
        (log.info if ok else log.warning)(
            "PO cancel request %s -> %s HTTP %s (lines=%d)",
            req.request_id, url, resp.status_code, len(rows),
        )
        out = {**base, "raised": ok, "status_code": resp.status_code, "response": body}
        if not ok:
            out["reason"] = f"ERP refused: {refused}" if refused else f"ERP returned HTTP {resp.status_code}"
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("PO cancel request %s to %s failed", req.request_id, url)
        return {**base, "raised": False, "reason": str(exc)[:300]}


# ── payload ──────────────────────────────────────────────────────────────────
def _iso(v: Any) -> str | None:
    if v in (None, ""):
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


def _date_iso(v: Any) -> str | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    return _iso(v)


def _num(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def crm_fields_for(rec: ProcurementRecord) -> dict[str, Any]:
    """Every CRM feed field for a PO line: the stored raw desk row when we have it,
    else the same keys rebuilt from the mapped columns (rows ingested before
    ``crm_raw`` existed). Keys follow the CRM's own names (GetPendingUserDesk)."""
    raw = getattr(rec, "crm_raw", None)
    if isinstance(raw, dict) and raw:
        return dict(raw)
    return {
        "CRMNo": rec.crm_no,
        "PoNo": rec.supplier_po_no,
        "PoShortRefTrnNo": rec.po_short_ref,
        "PoRefTrnNo": rec.po_trn_no,
        "PoRefTrnDate": _iso(rec.supplier_date),
        "PoLongName": rec.supplier_name,
        "PoStatus": rec.po_status,
        "AdvanceStatus": rec.adv_status,
        "PoType": rec.po_type,
        "MaterialName": rec.material_name,
        # Material codes are only kept in the raw record; the next desk sync
        # backfills crm_raw for rows still in the feed.
        "CustMaterialCode": None,
        "PoMaterialCode": None,
        "MaterialUom": rec.uom,
        "Quantity": _num(rec.qty),
        "PoQuantity": _num(rec.quantity),
        "PoQty": _num(rec.po_qty),
        "GrnQty": _num(rec.grn_qty),
        "PendQty": _num(rec.pending_qty),
        "Rate": _num(rec.rate),
        "Stock": _num(rec.stock),
        "Signal": rec.signal,
        "ShipmentDate": _iso(rec.shipment_date),
        "LeadTime": rec.lead_time,
        "UserId": rec.owner_emp_code,
        "LongName": rec.customer_name,
        "RefTrnNo": rec.po_no if rec.po_no != rec.supplier_po_no else None,
        "RefTrnDate": _iso(rec.po_date),
        "Remark": rec.po_remark,
    }


# Line fields that let the ERP find the material line (po_line_keys.py).
LINE_KEY_FIELDS = ("CancelLevel", "TrnNo", "RefTrnNo", "CustMaterialCode", "PoRefTrnNo", "PoMaterialCode")


def _line_payload(r: ProcurementRecord, keys: dict[str, Any] | None = None) -> dict[str, Any]:
    keys = keys or line_keys(r)
    missing = missing_keys(keys)
    if missing:
        log.warning("PO cancel: line %s (po=%s) is missing %s", r.id, r.supplier_po_no, ", ".join(missing))
    return {
        "LineId": r.id,
        "CancelLevel": keys.get("CancelLevel"),
        # Keys frozen before TrnNo existed don't carry it: read the stored desk row.
        "TrnNo": keys["TrnNo"] if "TrnNo" in keys else trn_no(r),
        "RefTrnNo": keys.get("RefTrnNo"),
        "CustMaterialCode": keys.get("CustMaterialCode"),
        "PoRefTrnNo": keys.get("PoRefTrnNo"),
        "PoMaterialCode": keys.get("PoMaterialCode"),
        "MaterialName": r.material_name,
        "Uom": r.uom,
        "Qty": _num(r.qty),
        "CancelRemark": r.cancel_remark,
        "Status": r.cancellation_status,
        "DecisionRemark": r.cancel_decision_remark,
    }


def _po_key(r: ProcurementRecord) -> tuple[str, str]:
    return (r.supplier_po_no or "", _up(r.supplier_name))


def _open_line_ids_of_po(db: Session, supplier_po_no: str, supplier_name: str | None) -> set[int]:
    stmt = select(ProcurementRecord).where(ProcurementRecord.supplier_po_no == supplier_po_no)
    if supplier_name:
        stmt = stmt.where(func.upper(ProcurementRecord.supplier_name) == _up(supplier_name))
    return {
        r.id for r in db.scalars(stmt).all()
        if is_open_line(r) and _up(r.cancellation_status) != CANCELLED
    }


def build_cancel_payload(
    db: Session,
    req: PoCancelRequest,
    rows: list[ProcurementRecord],
    *,
    company_id: str | None,
    include_crm_fields: bool = False,
) -> dict[str, Any]:
    """The ERP cancel request body: ``{"Lines": [...]}``, one flat entry per
    material line carrying the request, PO and line fields together.
    ``CancelType`` is FULL when every open line of the PO is in the request,
    else PARTIAL."""
    created = req.created_at or _utcnow()
    head = {
        "RequestId": req.request_id,
        "CompanyId": company_id,
        "CreatedBy": req.created_by,
        "CreatedByName": req.created_by_name,
        "CreatedAt": created.replace(microsecond=0).isoformat() + "Z",
        "Remark": req.remark,
    }
    frozen = req.line_keys or {}
    groups: dict[tuple[str, str], list[ProcurementRecord]] = {}
    for r in rows:
        groups.setdefault(_po_key(r), []).append(r)

    out: list[dict[str, Any]] = []
    for lines in groups.values():
        first = lines[0]
        sent = {r.id for r in lines}
        full = _open_line_ids_of_po(db, first.supplier_po_no, first.supplier_name) <= sent
        po = {
            "PoNo": first.supplier_po_no,
            "PoShortRefTrnNo": next((r.po_short_ref for r in lines if r.po_short_ref), None),
            "SupplierName": first.supplier_name,
            "PoDate": _date_iso(first.supplier_date),
            "CancelType": "FULL" if full else "PARTIAL",
        }
        for r in lines:
            line = {**head, **po, **_line_payload(r, frozen.get(str(r.id)))}
            if include_crm_fields:
                line["CrmFields"] = crm_fields_for(r)
            out.append(line)
    return {"Lines": out}


# ── ERP decision (webhook) ───────────────────────────────────────────────────
def get_request(db: Session, request_id: str) -> PoCancelRequest | None:
    return db.scalar(select(PoCancelRequest).where(PoCancelRequest.request_id == request_id))


def _request_lines(db: Session, req: PoCancelRequest) -> list[ProcurementRecord]:
    ids = [int(i) for i in (req.line_ids or [])]
    if not ids:
        return []
    found = {r.id: r for r in db.scalars(
        select(ProcurementRecord).where(ProcurementRecord.id.in_(ids))
    ).all()}
    return [found[i] for i in ids if i in found]


def apply_erp_decision(
    db: Session,
    *,
    request_id: str,
    lines: list[dict[str, Any]],
    erp_request_no: str | None = None,
    action_by: str | None = None,
    action_at: datetime | None = None,
) -> dict[str, Any]:
    """Apply the ERP's APPROVED / REJECTED per line.

    APPROVED -> CANCELLED; REJECTED -> REJECTED with the ERP's remark. A line
    that is unknown, belongs to another request or is already decided is
    reported ``applied: False`` and left alone, so a repeated notification
    changes nothing. Raises LookupError for an unknown RequestId and
    CancelRequestError(422) for an invalid line.
    """
    req = get_request(db, request_id)
    if req is None:
        raise LookupError(request_id)

    for ln in lines:
        status = _up(ln.get("Status"))
        if status not in DECISIONS:
            raise CancelRequestError(422, f"LineId {ln.get('LineId')}: Status must be APPROVED or REJECTED")
        if status == REJECTED and not _clip(ln.get("Remark")):
            raise CancelRequestError(422, f"LineId {ln.get('LineId')}: Remark is required when REJECTED")

    if action_at is not None and action_at.tzinfo is not None:
        action_at = action_at.astimezone(timezone.utc).replace(tzinfo=None)
    decided_at = action_at or _utcnow()
    in_request = {int(i) for i in (req.line_ids or [])}
    recs = {r.id: r for r in _request_lines(db, req)}

    results = []
    applied: list[tuple[ProcurementRecord, str]] = []
    for ln in lines:
        line_id = int(ln["LineId"])
        status = _up(ln["Status"])
        rec = recs.get(line_id)
        reason = None
        if line_id not in in_request or rec is None:
            reason = "unknown LineId"
        elif rec.cancel_request_id != req.request_id:
            reason = f"line was sent again in {rec.cancel_request_id}"
        elif _up(rec.cancellation_status) != PENDING:
            reason = "already decided"
        if reason:
            results.append({"LineId": line_id, "applied": False, "Status": status, "reason": reason})
            continue
        rec.cancellation_status = CANCELLED if status == APPROVED else REJECTED
        rec.cancel_decided_by = _clip(action_by, 128)
        rec.cancel_decided_at = decided_at
        rec.cancel_decision_remark = _clip(ln.get("Remark"))
        applied.append((rec, status))
        results.append({"LineId": line_id, "applied": True, "Status": status})

    if erp_request_no:
        req.erp_request_no = str(erp_request_no)[:64]
    if applied:
        req.last_action_by = _clip(action_by, 128)
        req.last_action_at = decided_at
    still_pending = any(
        _up(r.cancellation_status) == PENDING and r.cancel_request_id == req.request_id
        for r in recs.values()
    )
    req.status = "OPEN" if still_pending else "CLOSED"
    db.commit()

    if applied:
        _notify_requester(db, req, applied)
    return {
        "ok": True,
        "RequestId": req.request_id,
        "applied": len(applied),
        "Lines": results,
    }


def _notify_requester(
    db: Session, req: PoCancelRequest, applied: list[tuple[ProcurementRecord, str]]
) -> None:
    if not req.created_by_user_id:
        return
    from . import notification_service

    approved = sum(1 for _, s in applied if s == APPROVED)
    rejected = len(applied) - approved
    parts = []
    if approved:
        parts.append(f"{approved} line{'s' if approved != 1 else ''} cancelled")
    if rejected:
        parts.append(f"{rejected} rejected")
    first = applied[0][0]
    notification_service.safe(
        notification_service.notify_users,
        db,
        [req.created_by_user_id],
        type="po_cancel_decision",
        title=f"ERP decision on cancel request {req.request_id}: {', '.join(parts)}",
        body="; ".join(
            f"PO {r.supplier_po_no} – {r.material_name}: "
            + ("Cancelled" if s == APPROVED else f"Rejected ({r.cancel_decision_remark})")
            for r, s in applied
        )[:2000],
        supplier_po_no=first.supplier_po_no,
        procurement_record_id=first.id,
    )


# ── reads ────────────────────────────────────────────────────────────────────
def request_detail(db: Session, request_id: str) -> dict[str, Any] | None:
    req = get_request(db, request_id)
    if req is None:
        return None
    return {
        "request_id": req.request_id,
        "status": req.status,
        "company_id": req.company_id,
        "created_by": req.created_by,
        "created_by_name": req.created_by_name,
        "created_at": req.created_at,
        "remark": req.remark,
        "send_status": req.send_status,
        "send_error": req.send_error,
        "send_attempts": req.send_attempts,
        "sent_at": req.sent_at,
        "erp_http_status": req.erp_http_status,
        "erp_request_no": req.erp_request_no,
        "erp_response": req.erp_response,
        "last_action_by": req.last_action_by,
        "last_action_at": req.last_action_at,
        "lines": [
            {
                **_line_label(r),
                "po_short_ref": r.po_short_ref,
                "qty": _num(r.qty),
                "uom": r.uom,
                "cancellation_status": r.cancellation_status
                if r.cancel_request_id == req.request_id else "SUPERSEDED",
                "cancel_remark": r.cancel_remark,
                "cancel_decided_by": r.cancel_decided_by,
                "cancel_decided_at": r.cancel_decided_at,
                "cancel_decision_remark": r.cancel_decision_remark,
                "erp_keys": (req.line_keys or {}).get(str(r.id)) or line_keys(r),
            }
            for r in _request_lines(db, req)
        ],
    }


# ── single-PO / single-line shortcuts (existing routes) ──────────────────────
def _records_for_po(
    db: Session,
    supplier_po_no: str,
    supplier_name: str | None,
    owner_emp_code: str | None,
    scope_clause: Any = None,
) -> list[ProcurementRecord]:
    stmt = select(ProcurementRecord).where(ProcurementRecord.supplier_po_no == supplier_po_no)
    # PO numbers are recycled across suppliers, so scope to the supplier when known.
    if supplier_name:
        stmt = stmt.where(func.upper(ProcurementRecord.supplier_name) == _up(supplier_name))
    if owner_emp_code:
        stmt = stmt.where(ProcurementRecord.owner_emp_code == owner_emp_code)
    # Staff users (non-admin) pass their StaffScope clause: only their own lines.
    if scope_clause is not None:
        stmt = stmt.where(scope_clause)
    return list(db.scalars(stmt).all())


def request_cancellation(
    db: Session,
    *,
    supplier_po_no: str,
    supplier_name: str | None,
    requested_by: str | None,
    owner_emp_code: str | None = None,
    remark: str | None = None,
    requested_by_name: str | None = None,
    requested_by_user_id: int | None = None,
    scope_clause: Any = None,
) -> dict[str, Any] | None:
    """Whole-PO cancel: one request with every line of the PO that can be
    cancelled. None if the (owned / in-scope) PO does not exist;
    CancelRequestError(409) if no line of it can be cancelled."""
    rows = _records_for_po(db, supplier_po_no, supplier_name, owner_emp_code, scope_clause)
    if not rows:
        return None
    ids = [r.id for r in rows if why_not_cancellable(r) is None]
    if not ids:
        raise CancelRequestError(
            409, "No line of this PO can be cancelled",
            [{**_line_label(r), "reason": why_not_cancellable(r)} for r in rows],
        )
    out = create_cancel_request(
        db, line_ids=ids, created_by=requested_by, created_by_name=requested_by_name,
        created_by_user_id=requested_by_user_id, remark=remark, owner_emp_code=owner_emp_code,
        scope_clause=scope_clause,
    )
    return {"supplier_po_no": supplier_po_no, "supplier_name": supplier_name, **out}


def request_line_cancellation(
    db: Session,
    *,
    record_id: int,
    requested_by: str | None,
    remark: str | None = None,
    owner_emp_code: str | None = None,
    requested_by_name: str | None = None,
    requested_by_user_id: int | None = None,
    scope_clause: Any = None,
) -> dict[str, Any] | None:
    """Material-wise cancel of one line. None if the line is unknown or not the
    caller's (``owner_emp_code`` / ``scope_clause``)."""
    rec = db.get(ProcurementRecord, record_id)
    if rec is None or (owner_emp_code and rec.owner_emp_code != owner_emp_code):
        return None
    if scope_clause is not None and db.scalar(
        select(ProcurementRecord.id).where(ProcurementRecord.id == record_id, scope_clause)
    ) is None:
        return None
    out = create_cancel_request(
        db, line_ids=[record_id], created_by=requested_by, created_by_name=requested_by_name,
        created_by_user_id=requested_by_user_id, remark=remark, owner_emp_code=owner_emp_code,
    )
    return {
        "procurement_record_id": rec.id,
        "supplier_po_no": rec.supplier_po_no,
        "material_name": rec.material_name,
        **out,
    }
