"""Supplier portal API — scoped to the logged-in supplier account.

Mounted in main.py with `Depends(get_current_supplier)`, so every handler can
trust `user.supplier_id`. Suppliers only ever see their own POs/ASNs.
"""
from __future__ import annotations

import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.deps import get_current_supplier
from ..database import get_db
from ..models.asn import Asn
from ..models.communication_message import CommunicationMessage
from ..models.communication_task import CommunicationTask
from ..models.message_attachment import MessageAttachment
from ..models.procurement import ProcurementRecord
from ..services.po_visibility import supplier_visible_clause
from ..services.po_open_lines import open_line_clause
from ..services.po_quantities import line_quantities
from ..models.supplier import SupplierMaster
from ..models.supplier_material_commitment import SupplierMaterialCommitment
from ..models.user import User
from ..schemas.asn import AsnCreate, AsnEventIn, AsnListOut, AsnOut, AsnSummaryOut, AsnUpdate
from ..schemas.communication_task import CommunicationTaskOut
from ..schemas.portal import (
    PortalCommitmentHistory,
    PortalCommitmentSubmit,
    PortalEscalateIn,
    PortalMessage,
    PortalMessageCreate,
    PortalOutlookCompose,
    PortalPo,
    PortalPoListResponse,
    PortalPoMaterial,
    PortalSummary,
    PortalTask,
)
from ..services import ai_service
from ..services import ai_tools_service
from ..services import asn_service
from ..services import attachment_service
from ..services import courier_tracking_service
from ..services import mail_config_service, message_html
from ..services import communication_message_service as msg_service
from ..services import notification_service as notif
from ..services import po_followup_service
from ..services import commitment_approval_service as commitment_svc
from ..services.ai_service import AIDisabledError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/portal", tags=["portal"])

# Outgoing (buyer→supplier) statuses the supplier is allowed to see — i.e. mails
# sent or in-flight to them (incl. READY = queued/portal-posted). Only internal
# DRAFTs awaiting approval stay hidden.
_VISIBLE_OUTGOING = {"SENT", "SENT_MANUALLY", "READY", "COPIED", "MAILTO_OPENED"}


# ── Scope helpers ─────────────────────────────────────────────────────────────
def _supplier_name(db: Session, user: User) -> str | None:
    supplier = db.get(SupplierMaster, user.supplier_id)
    return supplier.supplier_name if supplier else None


def _po_records(db: Session, supplier_name: str | None) -> list[ProcurementRecord]:
    if not supplier_name:
        return []
    return list(
        db.scalars(
            select(ProcurementRecord).where(
                open_line_clause(),
                supplier_visible_clause(),
                func.upper(ProcurementRecord.supplier_name) == supplier_name.upper()
            )
        ).all()
    )


# ── Logical (vendor) PO grouping ──────────────────────────────────────────────
# `supplier_po_no` is the internal CRM counter, which the CRM recycles; the
# number on the supplier's PO document is the vendor PO ref (`po_short_ref`).
# One vendor PO can be spread over several counters (e.g. 012736 and 012738
# both carrying 2627-019982), so the portal treats a supplier's counters that
# share a vendor ref as ONE logical PO. Callers pass records already scoped to
# a single supplier, so two suppliers' POs never merge even when their vendor
# refs match. A counter is never split across groups, so every counter-keyed
# action (commitments, messages, ASN, acknowledgement) keeps working on any
# counter of the group.
def _logical_po_groups(records: list[ProcurementRecord]) -> list[list[str]]:
    """Group one supplier's counters into logical vendor POs.

    Returns sorted counter lists; the first (smallest) counter of each list is
    the group's anchor — the routing key the portal hands out."""
    parent: dict[str, str] = {}

    def find(c: str) -> str:
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    first_counter_by_ref: dict[str, str] = {}
    for r in records:
        counter = r.supplier_po_no
        if not counter:
            continue
        parent.setdefault(counter, counter)
        ref = (r.po_short_ref or "").strip().upper()
        if not ref:
            continue  # no vendor ref: the counter stays its own PO
        other = first_counter_by_ref.setdefault(ref, counter)
        ra, rb = find(other), find(counter)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    groups: dict[str, list[str]] = {}
    for counter in parent:
        groups.setdefault(find(counter), []).append(counter)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: g[0])


def _po_group_counters(db: Session, supplier_name: str | None, supplier_po_no: str) -> list[str]:
    """Every counter of the logical PO that `supplier_po_no` belongs to, for
    this supplier — the same grouping the PO list uses. A counter with no open
    line left falls back to itself. Empty when the supplier does not own it."""
    if not supplier_name or not supplier_po_no:
        return []
    for counters in _logical_po_groups(_po_records(db, supplier_name)):
        if supplier_po_no in counters:
            return counters
    return [supplier_po_no] if _po_is_owned(db, supplier_name, supplier_po_no) else []


def _load_owned_asn(db: Session, asn_id: int, user: User) -> Asn:
    asn = asn_service.get_asn(db, asn_id, supplier_id=user.supplier_id)
    if asn is None:
        raise HTTPException(404, "ASN not found")
    return asn


# ── Profile + dashboard ───────────────────────────────────────────────────────
@router.get("/me")
def me(user: User = Depends(get_current_supplier), db: Session = Depends(get_db)) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "supplier_id": user.supplier_id,
        "supplier_name": _supplier_name(db, user),
        "must_change_password": user.must_change_password,
    }


@router.get("/summary", response_model=PortalSummary)
def summary(user: User = Depends(get_current_supplier), db: Session = Depends(get_db)) -> PortalSummary:
    name = _supplier_name(db, user)
    records = _po_records(db, name)
    # Count logical vendor POs, not internal counters (see _logical_po_groups).
    groups = _logical_po_groups(records)
    delivered = asn_service.completed_po_numbers(db, supplier_id=user.supplier_id)
    black = {r.supplier_po_no for r in records if (r.signal or "").upper() == "BLACK" and r.supplier_po_no}
    completed = sum(1 for g in groups if delivered.intersection(g))
    blocked = sum(1 for g in groups if black.intersection(g))
    return PortalSummary(
        supplier_name=name,
        total_pos=len(groups),
        completed_pos=completed,
        pending_pos=len(groups) - completed,
        blocked_count=blocked,
        asn=AsnSummaryOut(**asn_service.asn_summary(db, supplier_id=user.supplier_id)),
    )


# ── POs ───────────────────────────────────────────────────────────────────────
_SIGNAL_RANK = {"GREEN": 1, "YELLOW": 2, "RED": 3, "BLACK": 4}


def _worst_signal(signals: list[str | None]) -> str | None:
    worst = None
    worst_rank = 0
    for sig in signals:
        s = (sig or "").upper()
        r = _SIGNAL_RANK.get(s, 0)
        if r > worst_rank:
            worst_rank, worst = r, s
    return worst


@router.get("/pos", response_model=PortalPoListResponse)
def list_pos(user: User = Depends(get_current_supplier), db: Session = Depends(get_db)) -> PortalPoListResponse:
    name = _supplier_name(db, user)
    records = _po_records(db, name)
    completed = asn_service.completed_po_numbers(db, supplier_id=user.supplier_id)

    # ASN count per PO.
    asn_counts: dict[str, int] = {}
    for po_no in db.scalars(select(Asn.supplier_po_no).where(Asn.supplier_id == user.supplier_id)).all():
        if po_no:
            asn_counts[po_no] = asn_counts.get(po_no, 0) + 1

    # Visible message count + unread (buyer→supplier) count per PO.
    msg_counts: dict[str, int] = {}
    unread_counts: dict[str, int] = {}
    msg_rows = db.execute(
        select(
            CommunicationMessage.supplier_po_no,
            CommunicationMessage.direction,
            CommunicationMessage.status,
            CommunicationMessage.portal_read_at,
        ).where(CommunicationMessage.supplier_id == user.supplier_id)
    ).all()
    for po_no, direction, status, portal_read_at in msg_rows:
        if not po_no:
            continue
        if direction == "INCOMING" or status in _VISIBLE_OUTGOING:
            msg_counts[po_no] = msg_counts.get(po_no, 0) + 1
        # Unread for the supplier = a buyer (OUTGOING) message they haven't opened.
        if direction == "OUTGOING" and status in _VISIBLE_OUTGOING and portal_read_at is None:
            unread_counts[po_no] = unread_counts.get(po_no, 0) + 1

    # One row per logical vendor PO (a supplier's counters sharing a vendor
    # ref), keyed by its anchor counter; every counter it spans is returned too.
    anchor_of = {c: g[0] for g in _logical_po_groups(records) for c in g}
    groups: dict[str, dict] = {}
    for r in sorted(records, key=lambda x: (x.supplier_po_no or "", x.id)):
        if not r.supplier_po_no:
            continue
        po = anchor_of[r.supplier_po_no]
        g = groups.setdefault(po, {
            "counters": set(),
            "crm_no": r.crm_no,
            "po_ref": None,
            "po_trn_no": None,
            "signals": [],
            "earliest": None,
            "count": 0,
            "escalated": False,
        })
        g["counters"].add(r.supplier_po_no)
        g["count"] += 1
        g["signals"].append(r.signal)
        # The supplier-facing PO document reference (PoShortRefTrnNo).
        if not g["po_ref"] and getattr(r, "po_short_ref", None):
            g["po_ref"] = r.po_short_ref
        # PO transaction number — drives the official PO PDF download.
        if not g["po_trn_no"] and getattr(r, "po_trn_no", None):
            g["po_trn_no"] = r.po_trn_no
        if (r.escalation_level or "NONE").upper() != "NONE":
            g["escalated"] = True
        if r.shipment_date and (g["earliest"] is None or r.shipment_date < g["earliest"]):
            g["earliest"] = r.shipment_date

    def total(counts: dict[str, int], counters: list[str]) -> int:
        return sum(counts.get(c, 0) for c in counters)

    items = []
    for po, g in sorted(groups.items()):
        counters = sorted(g["counters"])
        items.append(
            PortalPo(
                supplier_po_no=po,
                supplier_po_nos=counters,
                po_ref=g["po_ref"],
                crm_no=g["crm_no"],
                material_count=g["count"],
                overall_signal=_worst_signal(g["signals"]),
                earliest_shipment_date=g["earliest"],
                completed=bool(completed.intersection(counters)),
                asn_count=total(asn_counts, counters),
                message_count=total(msg_counts, counters),
                unread_inbound=total(unread_counts, counters),
                escalated=g["escalated"],
                po_trn_no=g["po_trn_no"],
            )
        )
    # Escalated POs first; then worst signal; then by PO number (stable).
    items.sort(
        key=lambda p: (
            0 if p.escalated else 1,
            -_SIGNAL_RANK.get((p.overall_signal or "").upper(), 0),
            p.supplier_po_no,
        )
    )
    return PortalPoListResponse(count=len(items), items=items)


@router.get("/pos/{supplier_po_no}/materials", response_model=list[PortalPoMaterial])
def po_materials(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> list[PortalPoMaterial]:
    name = _supplier_name(db, user)
    counters = _po_group_counters(db, name, supplier_po_no)
    if not counters:
        return []
    rows = _po_lines(db, name, counters)
    commits = _commitments_by_material(db, counters, name)
    return _materials_with_approval(db, rows, commits)


def _po_lines(db: Session, supplier_name: str | None, counters: list[str]) -> list[ProcurementRecord]:
    """The material lines of one of this supplier's logical POs — every
    counter in `counters` (see _po_group_counters).

    Same line set as the staff PO detail (po_view_service.po_detail) and this
    portal's own PO list: delisted lines — closed or fully received on the CRM
    side — drop out. Before, the supplier still saw received lines the buyer no
    longer saw, so the two sides disagreed on a PO's lines and quantities."""
    if not supplier_name or not counters:
        return []
    return list(
        db.scalars(
            select(ProcurementRecord)
            .where(
                supplier_visible_clause(),
                func.upper(ProcurementRecord.supplier_name) == supplier_name.upper(),
                ProcurementRecord.supplier_po_no.in_(counters),
                open_line_clause(),
            )
            .order_by(ProcurementRecord.shipment_date, ProcurementRecord.id)
        ).all()
    )


def _as_dt(d) -> datetime | None:
    if d is None:
        return None
    return d if isinstance(d, datetime) else datetime.combine(d, datetime.min.time())


def _commitments_by_material(
    db: Session, counters: list[str], supplier_name: str | None = None
) -> dict[tuple[str, str], SupplierMaterialCommitment]:
    """Newest commitment per (counter, MATERIAL NAME) across a logical PO's
    counters. Commitments stay stored per counter — identity
    (supplier, counter, material) is unchanged."""
    stmt = select(SupplierMaterialCommitment).where(
        SupplierMaterialCommitment.supplier_po_no.in_(counters)
    )
    # PO numbers are recycled across suppliers — scope to this supplier so a
    # shared PO number does not surface another supplier's commitment.
    if supplier_name:
        stmt = stmt.where(
            func.upper(SupplierMaterialCommitment.supplier_name)
            == supplier_name.strip().upper()
        )
    rows = db.scalars(
        stmt.order_by(SupplierMaterialCommitment.updated_at.desc())
    ).all()
    out: dict[tuple[str, str], SupplierMaterialCommitment] = {}
    for c in rows:
        key = ((c.supplier_po_no or "").strip(), (c.material_name or "").strip().upper())
        if key[1] and key not in out:
            out[key] = c
    return out


def _commitment_for(
    r: ProcurementRecord, commits: dict[tuple[str, str], SupplierMaterialCommitment]
) -> SupplierMaterialCommitment | None:
    """The commitment for one line: its own counter's first. Else the newest
    one for the same material on another counter of the same logical PO — a
    mail reply to the vendor-PO thread may be captured under a sibling counter
    (the staff PO view matches by material across the thread the same way)."""
    material = (r.material_name or "").strip().upper()
    own = commits.get(((r.supplier_po_no or "").strip(), material))
    if own is not None:
        return own
    siblings = [c for (counter, m), c in commits.items() if m == material]
    if not siblings:
        return None
    return max(siblings, key=lambda c: c.updated_at or datetime.min)


def _material_out(r: ProcurementRecord, c: SupplierMaterialCommitment | None, reqs: list | None = None) -> PortalPoMaterial:
    m = PortalPoMaterial(
        procurement_record_id=r.id,
        crm_no=r.crm_no,
        material_name=r.material_name,
        uom=r.uom,
        qty=float(r.qty) if r.qty is not None else None,
        **line_quantities(r),
        receipt_status=r.receipt_status,
        po_date=_as_dt(r.supplier_date or r.po_date),
        shipment_date=r.shipment_date,
        signal=r.signal,
        commitment_date=_as_dt(c.commitment_date) if c else None,
        commitment_qty=float(c.commitment_qty) if c and c.commitment_qty is not None else None,
        commitment_status=c.supplier_status if c else None,
        commitment_remark=c.supplier_remark if c else None,
    )
    return _with_approval(m, reqs or [])


def _with_approval(m: PortalPoMaterial, reqs: list) -> PortalPoMaterial:
    st = commitment_svc.state_of(reqs)
    m.approval_state = st["state"]
    m.frozen = st["frozen"]
    m.pending_date = st["pending"].proposed_date if st["pending"] is not None else None
    m.last_rejection_reason = st["last_rejected"].decision_reason if st["last_rejected"] is not None else None
    m.history = [
        PortalCommitmentHistory(
            iteration=q.iteration, kind=q.kind, source=q.source,
            proposed_date=q.proposed_date, previous_date=q.previous_date,
            moved_days=(q.proposed_date - q.previous_date).days if q.previous_date else None,
            status=q.status, supplier_remark=q.supplier_remark, requested_at=q.requested_at,
            decided_by=q.decided_by, decided_at=q.decided_at, decision_reason=q.decision_reason,
        )
        for q in reqs
    ]
    return m


def _materials_with_approval(db: Session, rows: list[ProcurementRecord], commits) -> list[PortalPoMaterial]:
    hist = commitment_svc.history(db, [r.id for r in rows])
    return [_material_out(r, _commitment_for(r, commits), hist.get(r.id, [])) for r in rows]


@router.post("/pos/{supplier_po_no}/commitments", response_model=list[PortalPoMaterial])
def submit_commitments(
    supplier_po_no: str,
    payload: PortalCommitmentSubmit,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> list[PortalPoMaterial]:
    name = _supplier_name(db, user)
    counters = _po_group_counters(db, name, supplier_po_no)
    if not counters:
        raise HTTPException(404, "PO not found for your account")

    saved = 0
    errors: list[str] = []
    hist = commitment_svc.history(db, [i.procurement_record_id for i in payload.items])
    for item in payload.items:
        rec = db.get(ProcurementRecord, item.procurement_record_id)
        # Only accept rows that actually belong to this supplier's PO (any
        # counter of the logical vendor PO).
        if (
            rec is None
            or rec.supplier_po_no not in counters
            or (rec.supplier_name or "").upper() != (name or "").upper()
        ):
            continue
        cdate: date | None = None
        if item.commitment_date:
            try:
                cdate = date.fromisoformat(item.commitment_date)
            except ValueError:
                cdate = None
        if cdate is None:
            continue  # a commitment requires a committed dispatch date
        st = commitment_svc.state_of(hist.get(rec.id, []))
        # Unchanged rows are not re-submitted: the date already waiting for
        # approval, or the current official date (frozen, or no request yet).
        if st["pending"] is not None and st["pending"].proposed_date == cdate:
            continue
        official = rec.commitment_date.date() if isinstance(rec.commitment_date, datetime) else rec.commitment_date
        if st["pending"] is None and official == cdate and (st["frozen"] or st["state"] == "NONE"):
            continue
        try:
            # Portal dates no longer apply directly: each becomes a request the
            # buyer approves; approval writes the official commitment.
            commitment_svc.submit_from_portal(
                db, rec, user=user, supplier_id=user.supplier_id,
                proposed_date=cdate, proposed_qty=item.commitment_qty,
                supplier_status=item.supplier_status, supplier_remark=item.supplier_remark,
            )
            saved += 1
        except commitment_svc.CommitmentError as e:
            errors.append(str(e))

    if errors:
        db.rollback()
        raise HTTPException(400, "; ".join(errors))
    db.commit()
    if saved:
        notif.safe(
            notif.notify_po_owners, db,
            type="COMMITMENT_APPROVAL",
            title=f"Commitment date to approve from {name or 'a supplier'}",
            body=f"PO {supplier_po_no}: {saved} material date(s) waiting for approval",
            link="/commitment-approvals",
            supplier_id=user.supplier_id,
            supplier_po_no=supplier_po_no,
        )
    commits = _commitments_by_material(db, counters, name)
    rows = _po_lines(db, name, counters)
    return _materials_with_approval(db, rows, commits)


# ── PO tasks (read-only view of the internal team's tasks for this PO) ────────
@router.get("/pos/{supplier_po_no}/tasks", response_model=list[PortalTask])
def po_tasks(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> list[PortalTask]:
    name = _supplier_name(db, user)
    counters = _po_group_counters(db, name, supplier_po_no)
    if not counters:
        raise HTTPException(404, "PO not found for your account")
    rows = db.scalars(
        select(CommunicationTask).where(
            CommunicationTask.supplier_po_no.in_(counters),
            or_(
                CommunicationTask.supplier_id == user.supplier_id,
                func.upper(CommunicationTask.supplier_name) == (name or "").upper(),
            ),
        )
    ).all()
    # Open tasks first, then by due date (undated last).
    rows = sorted(
        rows,
        key=lambda t: (1 if (t.status or "").upper() == "DONE" else 0, t.due_date or datetime.max),
    )
    return [
        PortalTask(
            id=t.id,
            title=t.title,
            description=t.description,
            material_name=t.material_name,
            status=t.status,
            priority=t.priority,
            signal=t.signal,
            progress_percent=t.progress_percent,
            due_date=t.due_date,
            created_at=t.created_at,
            closed_at=t.closed_at,
        )
        for t in rows
    ]


# ── All tasks for this supplier (read-only Task Manager) ──────────────────────
# Suppliers get the admin-style board but VIEW-ONLY, and internal fields (staff
# assignee/watchers/AI summary/linked mails) are stripped before they're exposed.
def _supplier_task_out(t: CommunicationTask) -> CommunicationTaskOut:
    out = CommunicationTaskOut.model_validate(t)
    out.assigned_to = None
    out.assigned_to_user_id = None
    out.assigned_by = None
    out.assigned_by_user_id = None
    out.assigned_at = None
    out.watchers = []
    out.ai_summary = None
    out.ai_summary_at = None
    out.ai_summary_by = None
    out.linked_mail_id = None
    out.customer_mail_id = None
    out.created_from_mail_id = None
    return out


def _supplier_task_rows(db: Session, user: User) -> list[CommunicationTask]:
    name = _supplier_name(db, user)
    rows = db.scalars(
        select(CommunicationTask).where(
            or_(
                CommunicationTask.supplier_id == user.supplier_id,
                func.upper(CommunicationTask.supplier_name) == (name or "").upper(),
            )
        )
    ).all()
    # Open tasks first, then by due date (undated last).
    return sorted(
        rows,
        key=lambda t: (1 if (t.status or "").upper() == "DONE" else 0, t.due_date or datetime.max),
    )


@router.get("/tasks", response_model=list[CommunicationTaskOut])
def supplier_tasks(
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> list[CommunicationTaskOut]:
    """Every internal task linked to this supplier — view only, internals stripped."""
    return [_supplier_task_out(t) for t in _supplier_task_rows(db, user)]


@router.get("/tasks/board-columns")
def task_board_columns(db: Session = Depends(get_db)) -> dict:
    from ..services import task_board_service

    return {"columns": task_board_service.get_columns(db), "colors": list(task_board_service.COLORS)}


@router.get("/tasks/dashboard")
def supplier_tasks_dashboard(
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    rows = _supplier_task_rows(db, user)
    now = datetime.utcnow()
    today = now.date()

    def c(pred) -> int:
        return sum(1 for t in rows if pred(t))

    return {
        "total_tasks": len(rows),
        "todo": c(lambda t: t.status == "TODO"),
        "in_progress": c(lambda t: t.status == "IN_PROGRESS"),
        "waiting": c(lambda t: t.status == "WAITING_SUPPLIER"),
        "done": c(lambda t: t.status == "DONE"),
        "overdue": c(lambda t: t.status != "DONE" and t.due_date is not None and t.due_date < now),
        "due_today": c(
            lambda t: t.status != "DONE" and t.due_date is not None and t.due_date.date() == today
        ),
        "critical": c(lambda t: t.signal == "BLACK"),
        "supplier_tasks": c(lambda t: t.task_source == "SUPPLIER"),
        "customer_tasks": c(lambda t: t.task_source == "CUSTOMER"),
        "internal_tasks": c(lambda t: t.task_source == "INTERNAL"),
        "escalation_tasks": c(lambda t: t.task_source == "ESCALATION"),
    }


@router.get("/po-pdf")
def po_pdf(
    trn_no: str,
    amend_no: int = 0,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
):
    """Download the official PO PDF from the CRM for one of the supplier's own
    POs (proxied — the CRM only accepts calls from this server). Scope boundary:
    the transaction number must belong to a line addressed to this supplier."""
    from fastapi.responses import Response

    from ..services import crm_ingest_service
    from ..services.crm_config import get_current_crm_config

    name = _supplier_name(db, user)
    owned = db.scalar(
        select(func.count()).select_from(ProcurementRecord).where(
            supplier_visible_clause(),
            ProcurementRecord.po_trn_no == trn_no,
            func.upper(ProcurementRecord.supplier_name) == (name or "").upper(),
        )
    ) if name else 0
    if not owned:
        raise HTTPException(404, "PO not found for your account")
    cfg = get_current_crm_config(db)
    if cfg is None:
        raise HTTPException(503, "CRM connection is not configured")
    try:
        content, media_type = crm_ingest_service.fetch_po_pdf(cfg, trn_no, amend_no)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="PO-{trn_no}.pdf"'},
    )


# ── File attachments (chat uploads, scoped to this supplier) ─────────────────
@router.post("/attachments/upload", status_code=201)
async def upload_attachment(
    file: UploadFile = File(...),
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    if not attachment_service.storage_enabled():
        raise HTTPException(503, attachment_service.disabled_reason())
    data = await file.read()
    try:
        att = attachment_service.save_upload(
            db,
            data=data,
            filename=file.filename,
            content_type=file.content_type,
            uploaded_by_kind="supplier",
            uploaded_by_id=user.id,
            uploaded_by_label=_supplier_name(db, user) or user.email,
            supplier_id=user.supplier_id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return attachment_service.out(att)


@router.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: int,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
):
    """A supplier may download a file they uploaded themselves, or any file on a
    message in one of their own PO threads."""
    from .attachments import attachment_response

    att = db.get(MessageAttachment, attachment_id)
    if att is None:
        raise HTTPException(404, "Attachment not found")
    allowed = att.supplier_id == user.supplier_id
    if not allowed and att.message_id:
        cm = db.get(CommunicationMessage, att.message_id)
        allowed = bool(cm and cm.supplier_id == user.supplier_id)
    if not allowed:
        raise HTTPException(404, "Attachment not found")
    return attachment_response(att)


# ── PO messaging (shared thread with the staff Communication Hub) ─────────────
def _to_portal_message(
    cm: CommunicationMessage,
    supplier_name: str | None,
    attachments: list[dict] | None = None,
) -> PortalMessage:
    mine = cm.direction == "INCOMING"  # supplier-authored
    author = (supplier_name or "You") if mine else "Procurement · Harmony × Hariom"
    text, html = message_html.text_and_html(cm)
    return PortalMessage(
        id=cm.id,
        direction=cm.direction,
        mine=mine,
        author=author,
        subject=cm.subject,
        body=text,
        body_html=html,
        mail_type=cm.mail_type,
        status=cm.status,
        at=cm.sent_at or cm.received_at or cm.created_at,
        attachments=attachments or [],
    )


def _po_is_owned(db: Session, supplier_name: str | None, supplier_po_no: str) -> ProcurementRecord | None:
    if not supplier_name:
        return None
    return db.scalar(
        select(ProcurementRecord).where(
            supplier_visible_clause(),
            func.upper(ProcurementRecord.supplier_name) == supplier_name.upper(),
            ProcurementRecord.supplier_po_no == supplier_po_no,
        )
    )


@router.get("/pos/{supplier_po_no}/messages", response_model=list[PortalMessage])
def list_po_messages(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> list[PortalMessage]:
    name = _supplier_name(db, user)
    # The whole logical PO's thread (every counter); still only this
    # supplier's own messages (supplier_id filter).
    counters = _po_group_counters(db, name, supplier_po_no) or [supplier_po_no]
    rows = db.scalars(
        select(CommunicationMessage)
        .where(
            CommunicationMessage.supplier_id == user.supplier_id,
            CommunicationMessage.supplier_po_no.in_(counters),
        )
        .order_by(CommunicationMessage.created_at.asc())
    ).all()
    visible = [
        cm for cm in rows
        if cm.direction == "INCOMING" or cm.status in _VISIBLE_OUTGOING
    ]
    atts = attachment_service.for_messages(db, [cm.id for cm in visible])
    return [_to_portal_message(cm, name, atts.get(cm.id)) for cm in visible]


@router.get("/pos/{supplier_po_no}/outlook", response_model=PortalOutlookCompose)
def po_outlook_compose(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> PortalOutlookCompose:
    """Addressing for the supplier's "Open in Outlook" mail: the company inbox
    H-Connect reads (so the mail flows back into this PO thread), with the PO
    number the supplier knows in the subject for matching."""
    name = _supplier_name(db, user)
    rec = _po_is_owned(db, name, supplier_po_no)
    if rec is None:
        raise HTTPException(404, "PO not found for your account")
    inbox = (mail_config_service.get_imap_config(db).user or "").strip()
    if "@" not in inbox:
        inbox = (mail_config_service.get_smtp_config(db).from_addr or "").strip()
    if "@" not in inbox:
        raise HTTPException(503, "No company mailbox is configured")
    ref = rec.po_short_ref or supplier_po_no
    return PortalOutlookCompose(to=[inbox], subject=f"PO {ref} | {name or 'Supplier'}")


@router.post("/pos/{supplier_po_no}/messages", response_model=PortalMessage, status_code=201)
def post_po_message(
    supplier_po_no: str,
    payload: PortalMessageCreate,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> PortalMessage:
    name = _supplier_name(db, user)
    rec = _po_is_owned(db, name, supplier_po_no)
    if rec is None:
        raise HTTPException(404, "PO not found for your account")

    # The supplier reads this subject in their own thread: show the vendor PO
    # number they know, not the internal counter (the routing key).
    po_display = rec.po_short_ref or supplier_po_no
    subject = (payload.subject or "").strip() or f"Supplier message · PO {po_display}"
    # Stored as an INCOMING message → shows in the staff Communication Hub thread
    # and increments their unread badge (read_at left NULL).
    cm = msg_service.create_message(
        db,
        direction="INCOMING",
        status="RECEIVED",
        supplier_id=user.supplier_id,
        supplier_name=name,
        procurement_record_id=rec.id,
        supplier_po_no=supplier_po_no,
        subject=subject,
        body=payload.body.strip(),
        sender_email=user.email,
        mail_type="PORTAL_MESSAGE",
        received_at=datetime.utcnow(),
    )
    bound = attachment_service.bind(
        db, cm.id, payload.attachment_ids,
        expect_kind="supplier", expect_uploader_id=user.id,
    )
    notif.safe(
        notif.notify_po_owners, db,
        type="SUPPLIER_MESSAGE",
        title=f"New message from {name or 'a supplier'}",
        body=f"PO {po_display}: {payload.body.strip()[:140]}",
        link="/mail-history",
        supplier_id=user.supplier_id,
        supplier_po_no=supplier_po_no,
        procurement_record_id=rec.id,
    )
    return _to_portal_message(cm, name, [attachment_service.out(a) for a in bound])


class PortalIssueIn(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    supplier_po_no: str | None = None


@router.post("/issues", status_code=201)
def raise_issue(
    payload: PortalIssueIn,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    """Supplier-raised issue (client feedback 2026-07-20 item 2): opens a task
    for the buyer team — routed to the PO's desk owner when a PO is given —
    and fires a bell notification. Lighter than an escalation: no PO flagging."""
    name = _supplier_name(db, user)
    rec = None
    if payload.supplier_po_no:
        rec = _po_is_owned(db, name, payload.supplier_po_no)
        if rec is None:
            raise HTTPException(404, "PO not found for your account")

    owner = None
    if rec is not None and rec.owner_emp_code:
        owner = db.scalar(
            select(User).where(
                User.emp_code == rec.owner_emp_code, User.is_active.is_(True)
            )
        )
    subject = payload.subject.strip()
    task = CommunicationTask(
        supplier_id=user.supplier_id,
        supplier_name=name,
        supplier_po_no=payload.supplier_po_no,
        procurement_record_id=rec.id if rec else None,
        title=f"Supplier issue: {subject}",
        description=(payload.description or "").strip() or subject,
        task_source="SUPPLIER",
        priority="MEDIUM",
        status="TODO",
        assigned_to_user_id=owner.id if owner else None,
        assigned_to=(owner.full_name or owner.username) if owner else None,
        assigned_by="Supplier Portal",
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    notif.safe(
        notif.notify_po_owners, db,
        type="SUPPLIER_ISSUE",
        title=f"Issue raised by {name or 'a supplier'}: {subject[:80]}",
        body=(payload.description or subject)[:140],
        link="/tasks",
        supplier_id=user.supplier_id,
        supplier_po_no=payload.supplier_po_no,
        procurement_record_id=rec.id if rec else None,
    )
    return {"ok": True, "task_id": task.id}


@router.post("/pos/{supplier_po_no}/escalate")
def escalate_po(
    supplier_po_no: str,
    payload: PortalEscalateIn,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    """Supplier-raised escalation: flags the PO, opens a P0 ESCALATION task for
    the buyer team, posts an INCOMING note into the staff Hub thread, and fires
    a SUPPLIER_ESCALATION bell notification to the PO owners."""
    name = _supplier_name(db, user)
    rec = _po_is_owned(db, name, supplier_po_no)
    if rec is None:
        raise HTTPException(404, "PO not found for your account")
    reason = (payload.reason or "").strip()
    # Texts the supplier reads (task title, thread subject) carry the vendor PO
    # number they know; the counter stays the key.
    po_display = rec.po_short_ref or supplier_po_no
    counters = _po_group_counters(db, name, supplier_po_no) or [supplier_po_no]

    # Idempotence: one open supplier-raised escalation per logical PO (any of
    # its counters), and only this supplier's — counters are recycled across
    # suppliers.
    existing = db.scalar(
        select(CommunicationTask).where(
            CommunicationTask.supplier_po_no.in_(counters),
            CommunicationTask.task_source == "ESCALATION",
            CommunicationTask.assigned_by == "Supplier Portal",
            CommunicationTask.status != "DONE",
            or_(
                CommunicationTask.supplier_id == user.supplier_id,
                func.upper(CommunicationTask.supplier_name) == (name or "").upper(),
            ),
        )
    )
    if existing is not None:
        return {"ok": True, "already_escalated": True, "task_id": existing.id}

    # Flag every line of this PO so the "Escalated" badge lights on both sides.
    po_records = db.scalars(
        select(ProcurementRecord).where(
            supplier_visible_clause(),
            func.upper(ProcurementRecord.supplier_name) == (name or "").upper(),
            ProcurementRecord.supplier_po_no.in_(counters),
        )
    ).all()
    for r in po_records or [rec]:
        if (r.escalation_level or "NONE").upper() == "NONE":
            r.escalation_level = "ESCALATED"

    # Route the task to the PO's desk owner when resolvable.
    owner = None
    if rec.owner_emp_code:
        owner = db.scalar(
            select(User).where(
                User.emp_code == rec.owner_emp_code, User.is_active.is_(True)
            )
        )
    task = CommunicationTask(
        supplier_id=user.supplier_id,
        supplier_name=name,
        supplier_po_no=supplier_po_no,
        procurement_record_id=rec.id,
        title=f"Supplier escalation: PO {po_display}",
        description=reason or "The supplier escalated this PO from the portal.",
        task_source="ESCALATION",
        priority="HIGH",
        status="TODO",
        signal="RED",
        assigned_to_user_id=owner.id if owner else None,
        assigned_to=(owner.full_name or owner.username) if owner else None,
        assigned_by="Supplier Portal",
    )
    db.add(task)

    # Make it visible inside the staff Hub conversation for this PO.
    msg_service.create_message(
        db,
        direction="INCOMING",
        status="RECEIVED",
        supplier_id=user.supplier_id,
        supplier_name=name,
        procurement_record_id=rec.id,
        supplier_po_no=supplier_po_no,
        subject=f"Escalation raised · PO {po_display}",
        body=reason or "The supplier escalated this purchase order from the portal.",
        sender_email=user.email,
        mail_type="PORTAL_ESCALATION",
        received_at=datetime.utcnow(),
        commit=False,
    )
    db.commit()
    db.refresh(task)

    notif.safe(
        notif.notify_po_owners, db,
        type="SUPPLIER_ESCALATION",
        title=f"Escalation: {name or 'a supplier'} raised PO {po_display}",
        body=(reason[:140] if reason else "Escalation raised from the supplier portal."),
        link="/tasks",
        supplier_id=user.supplier_id,
        supplier_po_no=supplier_po_no,
        procurement_record_id=rec.id,
    )
    return {"ok": True, "already_escalated": False, "task_id": task.id}


@router.post("/pos/{supplier_po_no}/messages/mark-read")
def mark_po_messages_read(
    supplier_po_no: str,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    """Clear the supplier's unread badge for a PO (marks buyer messages read)."""
    name = _supplier_name(db, user)
    counters = _po_group_counters(db, name, supplier_po_no)
    if not counters:
        raise HTTPException(404, "PO not found for your account")
    now = datetime.utcnow()
    rows = db.scalars(
        select(CommunicationMessage).where(
            CommunicationMessage.supplier_id == user.supplier_id,
            CommunicationMessage.supplier_po_no.in_(counters),
            CommunicationMessage.direction == "OUTGOING",
            CommunicationMessage.portal_read_at.is_(None),
        )
    ).all()
    for cm in rows:
        cm.portal_read_at = now
    if rows:
        db.commit()
    return {"marked": len(rows)}


# ── ASNs ──────────────────────────────────────────────────────────────────────
@router.get("/asns/summary", response_model=AsnSummaryOut)
def asns_summary(user: User = Depends(get_current_supplier), db: Session = Depends(get_db)) -> AsnSummaryOut:
    return AsnSummaryOut(**asn_service.asn_summary(db, supplier_id=user.supplier_id))


@router.get("/asns", response_model=AsnListOut)
def list_asns(
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
    tab: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> AsnListOut:
    rows = asn_service.list_asns(db, supplier_id=user.supplier_id, tab=tab, search=search)
    return AsnListOut(count=len(rows), items=[AsnOut.model_validate(r) for r in rows])


@router.post("/asns", response_model=AsnOut, status_code=201)
def create_asn(
    payload: AsnCreate,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> AsnOut:
    name = _supplier_name(db, user)
    # Guard: the PO must belong to this supplier.
    owns_po = db.scalar(
        select(func.count(ProcurementRecord.id)).where(
            func.upper(ProcurementRecord.supplier_name) == (name or "").upper(),
            ProcurementRecord.supplier_po_no == payload.supplier_po_no,
        )
    )
    if not owns_po:
        raise HTTPException(400, "PO reference not found for your account")

    if payload.transport_mode and payload.transport_mode.upper() not in asn_service.TRANSPORT_MODES:
        raise HTTPException(422, f"transport_mode must be one of {asn_service.TRANSPORT_MODES}")

    asn = asn_service.create_asn(
        db,
        supplier_id=user.supplier_id,
        supplier_name=name,
        supplier_po_no=payload.supplier_po_no,
        crm_no=payload.crm_no,
        carrier_name=payload.carrier_name,
        courier_code=payload.courier_code,
        tracking_no=payload.tracking_no,
        transport_mode=(payload.transport_mode or "").upper() or None,
        origin=payload.origin,
        destination=payload.destination,
        dispatch_date=payload.dispatch_date,
        eta=payload.eta,
        remarks=payload.remarks,
        items=[i.model_dump() for i in payload.items],
        submit=payload.submit,
        created_by_user_id=user.id,
        created_by_email=user.email,
    )
    if asn.status != "DRAFT":
        notif.safe(
            notif.notify_po_owners, db,
            type="ASN_SUBMITTED",
            title=f"New ASN {asn.asn_no} from {name or 'a supplier'}",
            body=f"PO {asn.supplier_po_no} · {len(asn.items)} item(s)",
            link="/asns",
            supplier_id=user.supplier_id,
            supplier_po_no=asn.supplier_po_no,
            asn_id=asn.id,
        )
    return AsnOut.model_validate(asn)


@router.get("/asns/{asn_id}", response_model=AsnOut)
def get_asn(asn_id: int, user: User = Depends(get_current_supplier), db: Session = Depends(get_db)) -> AsnOut:
    return AsnOut.model_validate(_load_owned_asn(db, asn_id, user))


@router.patch("/asns/{asn_id}", response_model=AsnOut)
def update_asn(
    asn_id: int,
    payload: AsnUpdate,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> AsnOut:
    asn = _load_owned_asn(db, asn_id, user)
    asn = asn_service.update_asn(db, asn, payload.model_dump(exclude_unset=True))
    return AsnOut.model_validate(asn)


@router.post("/asns/{asn_id}/refresh-tracking", response_model=AsnOut)
def refresh_tracking(
    asn_id: int,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> AsnOut:
    """Pull fresh courier checkpoints for this owned ASN on demand (drawer open).

    Fail-safe: returns the ASN unchanged when courier polling is disabled, the
    ASN isn't trackable, or the courier API is unreachable.
    """
    asn = _load_owned_asn(db, asn_id, user)
    courier_tracking_service.poll_one(db, asn)
    asn = _load_owned_asn(db, asn_id, user)
    return AsnOut.model_validate(asn)


@router.post("/asns/{asn_id}/events", response_model=AsnOut)
def add_event(
    asn_id: int,
    payload: AsnEventIn,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> AsnOut:
    asn = _load_owned_asn(db, asn_id, user)
    if not asn_service.is_valid_status(payload.stage):
        raise HTTPException(422, f"Unknown stage '{payload.stage}'")
    asn = asn_service.add_event(
        db, asn,
        stage=payload.stage,
        location=payload.location,
        note=payload.note,
        label=payload.label,
        alert=payload.alert,
        alert_reason=payload.alert_reason,
        created_by=user.email,
        occurred_at=payload.occurred_at,
    )
    if asn.status == "DELIVERED":
        name = _supplier_name(db, user)
        notif.safe(
            notif.notify_po_owners, db,
            type="ASN_DELIVERED",
            title=f"ASN {asn.asn_no} delivered",
            body=f"PO {asn.supplier_po_no} marked delivered by {name or 'the supplier'}",
            link="/asns",
            supplier_id=user.supplier_id,
            supplier_po_no=asn.supplier_po_no,
            asn_id=asn.id,
        )
    return AsnOut.model_validate(asn)


# ── Supplier assistant (Harmony Intelligent, scoped to this supplier) ─────────
class _AssistantMessage(BaseModel):
    role: str = "user"
    content: str


class _AssistantRequest(BaseModel):
    messages: list[_AssistantMessage] = Field(default_factory=list)
    # Portal UI language ("en" / "mr"). Only "mr" changes anything; the value is
    # compared, never copied into the prompt.
    language: str | None = Field(default=None, max_length=8)


# Added to the assistant's instructions when the supplier uses the portal in Marathi.
_MARATHI_REPLY_RULE = (
    " Reply in Marathi (मराठी, Devanagari script), whatever language the question "
    "is in. Keep PO numbers, CRM numbers, ASN numbers, material codes, quantities, "
    "units and dates exactly as the tools return them."
)


@router.get("/assistant/health")
def assistant_health(user: User = Depends(get_current_supplier)) -> dict:
    return {"enabled": bool(ai_service.any_enabled())}


@router.post("/assistant/chat")
def assistant_chat(
    payload: _AssistantRequest,
    user: User = Depends(get_current_supplier),
    db: Session = Depends(get_db),
) -> dict:
    if not payload.messages:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "messages cannot be empty")

    name = _supplier_name(db, user)
    scope = ai_tools_service.ToolScope(supplier_id=user.supplier_id, supplier_name=name)
    system = (
        f"You are Harmony Intelligent, the assistant for the supplier '{name}'. "
        "You can ONLY see this supplier's own purchase orders, shipments (ASNs) and "
        "message threads — never another supplier's or any internal-only data. "
        "Always call a tool to fetch real data before answering, and be concise and "
        "professional. If asked about anything outside this supplier's orders, say you "
        "can only help with their POs and shipments." + ai_service.AGENT_TOOLS_SUFFIX
    )
    if (payload.language or "").strip().lower() == "mr":
        system += _MARATHI_REPLY_RULE
    try:
        if not ai_service.any_enabled():
            raise AIDisabledError("Harmony Intelligent is currently unavailable.")
        result = ai_service.chat_with_tools(
            [m.model_dump() for m in payload.messages],
            tools=ai_tools_service.tool_specs(scope),
            executor=ai_tools_service.make_executor(db, scope),
            system=system,
        )
    except AIDisabledError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("Portal assistant chat failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Assistant request failed: {exc}")

    return {
        "reply": result["reply"],
        "model": ai_service.active_model(),
        "tools_used": result.get("tools_used", []),
    }
