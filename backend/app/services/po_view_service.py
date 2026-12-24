"""Grouped PO views shared by the admin Purchase Orders page and the employee portal.

Groups procurement records by (supplier, PO) and provides a per-PO detail with
materials + the full communication history (messages with dates). Pass
``owner_emp_code`` to scope to one employee's POs; omit it for the admin all-POs view.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.orm import Session

from ..models.communication_message import CommunicationMessage
from ..models.procurement import ProcurementRecord
from .po_open_lines import is_open_line, open_line_clause
from .po_quantities import line_quantities

_SIGNAL_LABEL = {4: "BLACK", 3: "RED", 2: "YELLOW", 1: "GREEN", 0: None}
_CANCEL_LABEL = {2: "CANCELLED", 1: "PENDING", 0: None}


def _as_dt(d: Any) -> datetime | None:
    if d is None:
        return None
    return d if isinstance(d, datetime) else datetime.combine(d, datetime.min.time())


def _po_cancel(records: list[ProcurementRecord]) -> str | None:
    """PO-level cancellation: CANCELLED wins over PENDING wins over none."""
    result = None
    for r in records:
        cs = (r.cancellation_status or "").upper()
        if cs == "CANCELLED":
            return "CANCELLED"
        if cs == "PENDING":
            result = "PENDING"
    return result


def grouped_pos(
    db: Session,
    *,
    owner_emp_code: str | None = None,
    search: str | None = None,
    page: int | None = None,
    size: int | None = None,
    include_closed: bool = False,
    scope_clause: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """POs grouped by (supplier, PO), aggregated in SQL so we never load every row.

    Returns (items, total_groups). Pass page+size to get one page; omit both for all.
    A supplier's PO matches `search` if any of its lines match po/vendor/CRM.

    Only POs with at least one OPEN line (po_open_lines) are listed unless
    ``include_closed``; their material count, signal, escalation, earliest
    date and status come from the open lines alone. The receipt rollup still
    spans every line still on the CRM desk, so a PO with one line fully
    received and one pending reads PARTIAL rather than PENDING.
    """
    R = ProcurementRecord
    is_open = open_line_clause(R)

    def only_open(expr: Any, else_: Any = None) -> Any:
        return expr if include_closed else case((is_open, expr), else_=else_)
    sig_rank = case(
        (func.upper(R.signal) == "BLACK", 4),
        (func.upper(R.signal) == "RED", 3),
        (func.upper(R.signal) == "YELLOW", 2),
        (func.upper(R.signal) == "GREEN", 1),
        else_=0,
    )
    cancel_rank = case(
        (func.upper(R.cancellation_status) == "CANCELLED", 2),
        (func.upper(R.cancellation_status) == "PENDING", 1),
        else_=0,
    )
    escalated = func.max(only_open(
        case((func.upper(func.coalesce(R.escalation_level, "NONE")) != "NONE", 1), else_=0), 0
    )).label("escalated")
    signal_c = func.max(only_open(sig_rank, 0)).label("signal_rank")
    open_count = func.sum(only_open(1, 0))
    cancel_c = func.max(cancel_rank).label("cancel_rank")
    # Receipt progress rollup: a PO is COMPLETED only when every line is COMPLETED;
    # any received progress on any line makes it PARTIAL.
    completed_c = func.sum(
        case((func.upper(func.coalesce(R.receipt_status, "")) == "COMPLETED", 1), else_=0)
    ).label("completed_lines")
    progressed_c = func.sum(
        case((func.upper(func.coalesce(R.receipt_status, "")).in_(["COMPLETED", "PARTIAL"]), 1), else_=0)
    ).label("progressed_lines")
    tracked_c = func.sum(
        case((R.receipt_status.isnot(None), 1), else_=0)
    ).label("tracked_lines")
    name_key = func.upper(func.coalesce(R.supplier_name, ""))

    base = select(
        R.supplier_po_no.label("po"),
        func.max(R.supplier_name).label("supplier_name"),
        func.max(R.crm_no).label("crm_no"),
        open_count.label("material_count"),
        func.count(R.id).label("desk_lines"),
        signal_c,
        escalated,
        cancel_c,
        completed_c,
        progressed_c,
        tracked_c,
        func.min(only_open(R.shipment_date)).label("earliest"),
        func.max(only_open(R.po_status)).label("po_status"),
        func.max(R.customer_name).label("customer_name"),
        # Vendor PO document number (CRM PoShortRefTrnNo) — what the supplier and
        # the printed PO say. The counter (supplier_po_no) is recycled and can
        # carry more than one vendor ref, hence the distinct count.
        func.max(R.po_short_ref).label("po_short_ref"),
        func.count(func.distinct(R.po_short_ref)).label("po_ref_count"),
    ).where(R.supplier_po_no.isnot(None))
    if not include_closed:
        base = base.where(R.delisted_at.is_(None))
    if owner_emp_code:
        base = base.where(R.owner_emp_code == owner_emp_code)
    if scope_clause is not None:  # non-admin staff: only their own POs
        base = base.where(scope_clause)
    if search and search.strip():
        like = f"%{search.strip()}%"
        base = base.where(or_(
            R.supplier_po_no.ilike(like),
            R.po_short_ref.ilike(like),
            R.supplier_name.ilike(like),
            R.crm_no.ilike(like),
        ))
    grouped = base.group_by(name_key, R.supplier_po_no)
    if not include_closed:
        grouped = grouped.having(open_count > 0)

    total = db.scalar(select(func.count()).select_from(grouped.subquery())) or 0

    ordered = grouped.order_by(desc("escalated"), desc("signal_rank"), R.supplier_po_no.asc())
    if page and size:
        ordered = ordered.limit(size).offset((page - 1) * size)
    rows = db.execute(ordered).all()

    items: list[dict[str, Any]] = []
    keys: list[tuple[str, str]] = []
    for r in rows:
        material_count = int(r.material_count or 0)
        completed = int(r.completed_lines or 0)
        progressed = int(r.progressed_lines or 0)
        tracked = int(r.tracked_lines or 0)
        if tracked > 0 and completed == int(r.desk_lines or 0):
            receipt = "COMPLETED"
        elif progressed > 0:
            receipt = "PARTIAL"
        elif tracked > 0:
            receipt = "PENDING"
        else:
            receipt = None
        items.append({
            "supplier_po_no": r.po,
            "po_short_ref": r.po_short_ref,
            "po_ref_count": int(r.po_ref_count or 0),
            "crm_no": r.crm_no,
            "supplier_name": r.supplier_name,
            "material_count": material_count,
            "overall_signal": _SIGNAL_LABEL.get(int(r.signal_rank or 0)),
            "po_status": r.po_status,
            "cancellation_status": _CANCEL_LABEL.get(int(r.cancel_rank or 0)),
            "receipt_status": receipt,
            "customer_name": r.customer_name,
            # A supplier PO with no end-customer linkage was ordered directly
            # (not against a customer order) — tagged "Direct PO" in the UI.
            "is_direct": r.customer_name is None,
            "earliest_shipment_date": _as_dt(r.earliest),
            "escalated": bool(r.escalated),
            "unread_inbound": 0,
        })
        keys.append(((r.supplier_name or "").strip().upper(), r.po))

    # Unread INCOMING supplier replies — only for the POs on this page.
    po_nos = [k[1] for k in keys]
    if po_nos:
        unread: dict[tuple[str, str], int] = {}
        for sup_name, po_no, cnt in db.execute(
            select(
                CommunicationMessage.supplier_name,
                CommunicationMessage.supplier_po_no,
                func.count(CommunicationMessage.id),
            )
            .where(
                CommunicationMessage.direction == "INCOMING",
                CommunicationMessage.read_at.is_(None),
                CommunicationMessage.supplier_po_no.in_(po_nos),
            )
            .group_by(CommunicationMessage.supplier_name, CommunicationMessage.supplier_po_no)
        ).all():
            if po_no:
                unread[((sup_name or "").strip().upper(), po_no)] = int(cnt or 0)
        for item, key in zip(items, keys):
            item["unread_inbound"] = unread.get(key, 0)

    return items, int(total)


def list_groups(db: Session, *, owner_emp_code: str | None = None) -> list[dict[str, Any]]:
    """All POs (grouped), unpaginated. Used by the employee portal (small, own POs)."""
    items, _ = grouped_pos(db, owner_emp_code=owner_emp_code)
    return items


def material_lines(
    db: Session,
    *,
    search: str | None = None,
    owner_emp_code: str | None = None,
    signal: str | None = None,
    po_status: str | None = None,
    supplier_name: str | None = None,
    date_from: Any = None,
    date_to: Any = None,
    include_closed: bool = False,
    page: int | None = None,
    size: int | None = None,
    scope_clause: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """Material-wise PO lines (one row per material, not grouped by PO) for the
    Orders page. Closed lines (po_open_lines) are hidden unless include_closed;
    earliest ship date first."""
    R = ProcurementRecord
    stmt = select(R).where(R.supplier_po_no.isnot(None))
    if not include_closed:
        stmt = stmt.where(open_line_clause(R))
    if owner_emp_code:
        stmt = stmt.where(R.owner_emp_code == owner_emp_code)
    if scope_clause is not None:  # non-admin staff: only their own POs
        stmt = stmt.where(scope_clause)
    if signal:
        stmt = stmt.where(func.upper(R.signal) == signal.strip().upper())
    if po_status:
        stmt = stmt.where(func.upper(R.po_status) == po_status.strip().upper())
    if supplier_name:
        stmt = stmt.where(R.supplier_name.ilike(f"%{supplier_name.strip()}%"))
    if date_from is not None:
        stmt = stmt.where(R.shipment_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(R.shipment_date <= date_to)
    if search and search.strip():
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(
            R.supplier_po_no.ilike(like),
            R.po_short_ref.ilike(like),
            R.supplier_name.ilike(like),
            R.material_name.ilike(like),
            R.customer_name.ilike(like),
            R.crm_no.ilike(like),
        ))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(R.shipment_date.asc().nullslast(), R.id.asc())
    if page and size:
        stmt = stmt.limit(size).offset((page - 1) * size)
    rows = list(db.scalars(stmt).all())

    return [
        {
            **_material(r),
            "supplier_po_no": r.supplier_po_no,
            "customer_name": r.customer_name,
            "customer_po_no": r.po_no if r.po_no != r.supplier_po_no else None,
            "customer_po_date": _as_dt(r.po_date),
            "supplier_date": _as_dt(r.supplier_date),
            "stock": float(r.stock) if r.stock is not None else None,
            "owner_emp_code": r.owner_emp_code,
            "cancellation_status": r.cancellation_status,
            "cancel_request_id": r.cancel_request_id,
            "cancel_decision_remark": r.cancel_decision_remark,
            "escalation_level": r.escalation_level,
            # po_remark = the remark from the CRM feed (shown as "Customer
            # Remark"); last_supplier_reply = what the supplier last said.
            "po_remark": r.po_remark,
            "last_supplier_reply": r.last_supplier_reply,
            "closed": not is_open_line(r),
        }
        for r in rows
    ], int(total)


def line_owners(db: Session) -> list[dict[str, Any]]:
    """Distinct PO owners (for the user-wise filter), labeled with the matching
    employee login's name when one exists."""
    from ..models.user import User

    codes = [
        c for c in db.scalars(
            select(ProcurementRecord.owner_emp_code)
            .where(ProcurementRecord.owner_emp_code.isnot(None), open_line_clause())
            .distinct()
        ).all() if c
    ]
    names = {
        u.emp_code: (u.full_name or u.username)
        for u in db.scalars(select(User).where(User.emp_code.in_(codes))).all()
    } if codes else {}
    out = [{"emp_code": c, "name": names.get(c) or c} for c in codes]
    out.sort(key=lambda o: str(o["name"]).upper())
    return out


def _material(r: ProcurementRecord) -> dict[str, Any]:
    return {
        "procurement_record_id": r.id,
        "crm_no": r.crm_no,
        "material_name": r.material_name,
        "uom": r.uom,
        "qty": float(r.qty) if r.qty is not None else None,
        "supplier_name": r.supplier_name,
        "shipment_date": _as_dt(r.shipment_date),
        "signal": r.signal,
        "po_status": r.po_status,
        "rate": float(r.rate) if r.rate is not None else None,
        "lead_time": r.lead_time,
        "commitment_date": _as_dt(r.commitment_date),
        # Receipt progress from the CRM desk feed (GRN quantities). The raw feed
        # values stay for exports; ordered/inward/pending follow the one shared
        # definition (po_quantities) the supplier portal uses too.
        "po_qty": float(r.po_qty) if r.po_qty is not None else None,
        "grn_qty": float(r.grn_qty) if r.grn_qty is not None else None,
        **line_quantities(r),
        "receipt_status": r.receipt_status,
        # PO document references (drive the PO PDF download in every PO table).
        "po_trn_no": r.po_trn_no,
        "po_short_ref": r.po_short_ref,
    }


def _requester_names(db: Session, rows: list[ProcurementRecord]) -> dict[int, str]:
    """Who raised each cancellation, by name (lines store only the emp code or
    email). The portal user with that emp code / email wins (staff account over
    an employee-portal duplicate); otherwise the name saved on the request."""
    from ..models.po_cancel_request import PoCancelRequest
    from ..models.user import User

    def _chunks(items: list[str]):
        for i in range(0, len(items), 500):
            yield items[i:i + 500]

    ids = sorted({r.cancel_request_id for r in rows if r.cancel_request_id})
    saved: dict[str, str] = {}
    for chunk in _chunks(ids):
        for rid, name in db.execute(
            select(PoCancelRequest.request_id, PoCancelRequest.created_by_name)
            .where(PoCancelRequest.request_id.in_(chunk))
        ).all():
            if name and name.strip():
                saved[rid] = name.strip()

    keys = sorted({(r.cancel_requested_by or "").strip().lower() for r in rows} - {""})
    people: dict[str, tuple[bool, str]] = {}  # key → (is staff, name)
    for chunk in _chunks(keys):
        for u in db.scalars(select(User).where(
            func.lower(User.emp_code).in_(chunk) | func.lower(User.email).in_(chunk)
        )).all():
            name = (u.full_name or u.username or "").strip()
            if not name:
                continue
            staff = u.role != "employee"
            for key in {(u.emp_code or "").strip().lower(), (u.email or "").strip().lower()} & set(chunk):
                if key not in people or (staff and not people[key][0]):
                    people[key] = (staff, name)

    out: dict[int, str] = {}
    for r in rows:
        person = people.get((r.cancel_requested_by or "").strip().lower())
        name = person[1] if person else saved.get(r.cancel_request_id or "")
        if name:
            out[r.id] = name
    return out


def cancel_requests(db: Session) -> list[dict[str, Any]]:
    """Every PO line where a cancellation was ever requested (PENDING = awaiting
    the ERP, CANCELLED = ERP approved, REJECTED = ERP declined), newest first — the admin
    'Cancel Requests' page and its export."""
    R = ProcurementRecord
    rows = db.scalars(
        select(R).where(R.cancellation_status.isnot(None))
        .order_by(R.cancel_requested_at.desc().nullslast(), R.id.desc())
    ).all()
    names = _requester_names(db, rows)
    return [
        {
            "procurement_record_id": r.id,
            "supplier_po_no": r.supplier_po_no,
            "po_short_ref": r.po_short_ref,
            "supplier_name": r.supplier_name,
            "material_name": r.material_name,
            "qty": float(r.qty) if r.qty is not None else None,
            "uom": r.uom,
            "customer_name": r.customer_name,
            "cancellation_status": r.cancellation_status,
            "cancel_requested_by": r.cancel_requested_by,
            "cancel_requested_by_name": names.get(r.id),
            "cancel_requested_at": _as_dt(r.cancel_requested_at),
            "cancel_remark": r.cancel_remark,
            "cancel_request_id": r.cancel_request_id,
            "cancel_decided_by": r.cancel_decided_by,
            "cancel_decided_at": r.cancel_decided_at,
            "cancel_decision_remark": r.cancel_decision_remark,
            "closed": not is_open_line(r),
        }
        for r in rows
    ]


def _message(m: CommunicationMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "direction": m.direction,
        "subject": m.subject,
        "snippet": (m.body or "")[:280],
        "sender_email": m.sender_email,
        "receiver_email": m.receiver_email,
        "status": m.status,
        "mail_type": m.mail_type,
        "created_at": m.created_at,
        "received_at": m.received_at,
        "sent_at": m.sent_at,
    }


def po_detail(
    db: Session, *, supplier_po_no: str, supplier_name: str | None = None,
    owner_emp_code: str | None = None,
    scope_clause: Any = None,
) -> dict[str, Any] | None:
    """Materials + full communication history for one PO. Returns None if no
    matching (scoped) records exist — the caller turns that into a 404.

    Lists the PO's OPEN lines (po_open_lines). A PO whose lines are all closed
    (opened from a "Show closed" list) falls back to its closed lines, flagged
    ``closed``, instead of a 404."""
    mstmt = select(ProcurementRecord).where(
        ProcurementRecord.supplier_po_no == supplier_po_no,
    )
    if supplier_name:
        mstmt = mstmt.where(func.upper(ProcurementRecord.supplier_name) == supplier_name.strip().upper())
    if owner_emp_code:
        mstmt = mstmt.where(ProcurementRecord.owner_emp_code == owner_emp_code)
    if scope_clause is not None:  # non-admin staff: only their own POs
        mstmt = mstmt.where(scope_clause)
    all_rows = list(db.scalars(mstmt).all())
    if not all_rows:
        return None
    rows = [r for r in all_rows if is_open_line(r)]
    po_closed = not rows
    if po_closed:
        rows = all_rows

    cstmt = select(CommunicationMessage).where(CommunicationMessage.supplier_po_no == supplier_po_no)
    if supplier_name:
        cstmt = cstmt.where(func.upper(CommunicationMessage.supplier_name) == supplier_name.strip().upper())
    msgs = list(db.scalars(cstmt.order_by(CommunicationMessage.created_at.asc())).all())

    return {
        "supplier_po_no": supplier_po_no,
        "supplier_name": rows[0].supplier_name,
        "cancellation_status": _po_cancel(rows),
        "closed": po_closed,
        # PO-level document reference (all lines of a PO share one transaction).
        "po_trn_no": next((r.po_trn_no for r in rows if r.po_trn_no), None),
        "po_short_ref": next((r.po_short_ref for r in rows if r.po_short_ref), None),
        "materials": [_material(r) for r in rows],
        "messages": [_message(m) for m in msgs],
    }
