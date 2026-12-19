"""Communication Hub aggregation router.

Reads existing pipeline data (ProcurementRecord, MailHistory, SupplierMaster,
CommunicationTask) and provides action endpoints.

Does NOT modify procurement / mail-template / signal / cron / supplier-master logic.
Only consumes those systems as data sources and triggers them via their own services.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..core.deps import get_current_staff, get_current_user, require_manager, require_writer
from ..database import get_db
from ..models.user import User
from ..models.communication_task import (
    TASK_PRIORITIES,
    TASK_SIGNALS,
    TASK_STATUSES,
    CommunicationTask,
)
from ..models.communication_message import CommunicationMessage
from ..models.customer_mail import CustomerMail
from ..models.mail_history import MailHistory
from ..models.procurement import ProcurementRecord
from ..services.po_visibility import supplier_visible_clause
from ..models.supplier import SupplierMaster
from ..models.supplier_email import SupplierEmail
from ..schemas.communication_task import (
    CommunicationTaskCreate,
    CommunicationTaskUpdate,
)
import logging

from ..services.followup_engine import apply_followup_logic, get_followup_rule
from ..services.mail_template_service import build_context, pick_template, render
from ..services import ai_service
from ..services import compose_service
from ..services import message_html
from .. import seed as seed_mod
from ..services import agent_subscription_service as agent_subs
from ..services import attachment_service
from ..services import communication_message_service as msg_service
from ..services import hi_agent_service
from ..services import hi_agent_history_service as agent_history
from ..services import notification_service as notif
from ..services import user_service
from ..services import po_followup_mail_service
from ..services import task_board_service
from ..services import task_visibility as task_vis
from ..services import po_followup_service
from ..services import hub_cache
from ..services import message_read_service as reads
from ..services.po_open_lines import open_line_clause, open_lines
from ..services.reply_table_parser import parse_reply_table
from ..services.staff_scope import StaffScope, get_staff_scope

# Annotated with a None default: FastAPI injects it, while direct Python calls
# (eportal_hub reuses these handlers after its own scoping) get None = no filter.
StaffScopeDep = Annotated[Optional[StaffScope], Depends(get_staff_scope)]

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/communication-hub", tags=["communication-hub"])

# The logged-in staff user, for per-user (Gmail-style) read state. A plain
# default (None) keeps direct Python calls working with the old shared rule.
ViewerDep = Annotated[Optional[User], Depends(get_current_staff)]


def _uid(viewer: Optional[User]) -> Optional[int]:
    return viewer.id if isinstance(viewer, User) else None


def _read_scope(staff: Optional[StaffScope], viewer: Optional[User]) -> str:
    """Hub cache scope: unread counts are per user, so every user has own entries."""
    uid = _uid(viewer)
    return f"{hub_cache.scope_key(staff)}:r{uid}" if uid is not None else hub_cache.scope_key(staff)


# ─────────────────────────────────────────────────────────────────────────────
# Staff scope (services/staff_scope.py): admins see everything (staff=None);
# manager / user / viewer see only their own POs and assigned suppliers.
# Out-of-scope targets answer 404 so ids never leak.
# ─────────────────────────────────────────────────────────────────────────────
_NOT_FOUND = "Not found"
# A fully closed PO stays in the hub while the supplier wrote within this many
# days (read or not), so reading a reply never makes its thread disappear.
CLOSED_THREAD_RECENT_DAYS = 30


def _resolve_supplier_name(
    db: Session, supplier_id: Optional[int], supplier_name: Optional[str]
) -> Optional[str]:
    name = (supplier_name or "").strip() or None
    if name is None and supplier_id is not None:
        sup = db.get(SupplierMaster, supplier_id)
        name = sup.supplier_name if sup else None
    return name


def _record_visible(db: Session, staff: StaffScope, rec: Optional[ProcurementRecord]) -> bool:
    """The record, or any record of its vendor-PO thread, is in scope."""
    if rec is None:
        return False
    if staff.allows_record(rec):
        return True
    if rec.supplier_po_no:
        group = po_followup_service.vendor_ref_group_for_record(db, rec)
        return any(staff.allows_record(r) for r in group)
    return False


def _assert_po_scope(
    db: Session,
    staff: Optional[StaffScope],
    *,
    procurement_record_id: Optional[int] = None,
    supplier_po_no: Optional[str] = None,
    supplier_name: Optional[str] = None,
    supplier_id: Optional[int] = None,
) -> None:
    if staff is None:
        return
    if procurement_record_id is not None:
        if _record_visible(db, staff, db.get(ProcurementRecord, procurement_record_id)):
            return
        raise HTTPException(404, _NOT_FOUND)
    name = _resolve_supplier_name(db, supplier_id, supplier_name)
    if supplier_po_no and staff.allows_pair(name, supplier_po_no):
        return
    raise HTTPException(404, _NOT_FOUND)


def _assert_supplier_scope(
    db: Session,
    staff: Optional[StaffScope],
    supplier_id: Optional[int],
    supplier_name: Optional[str],
) -> None:
    if staff is None:
        return
    name = _resolve_supplier_name(db, supplier_id, supplier_name)
    if not staff.allows_supplier(name, supplier_id):
        raise HTTPException(404, _NOT_FOUND)


def _customer_mail_visible(db: Session, staff: StaffScope, customer_mail_id: Optional[int]) -> bool:
    """Same rule as /api/customer-mails: linked to an own PO or allocated by name."""
    mail = db.get(CustomerMail, customer_mail_id) if customer_mail_id is not None else None
    if mail is None:
        return False
    if mail.linked_supplier_po_no and mail.linked_supplier_po_no in staff.po_counters:
        return True
    user = db.get(User, staff.user_id)
    names = {n for n in ((user.full_name, user.username) if user else ()) if n}
    return (mail.assigned_to or "") in names


def _message_visible(db: Session, staff: Optional[StaffScope], msg: CommunicationMessage) -> bool:
    if staff is None:
        return True
    if staff.user_id in (msg.assigned_user_ids or []):
        return True
    if msg.customer_mail_id is not None:
        return _customer_mail_visible(db, staff, msg.customer_mail_id)
    if msg.procurement_record_id is not None and _record_visible(
        db, staff, db.get(ProcurementRecord, msg.procurement_record_id)
    ):
        return True
    if msg.supplier_po_no:
        return staff.allows_pair(msg.supplier_name, msg.supplier_po_no)
    return staff.allows_supplier(msg.supplier_name, msg.supplier_id)


def _message_scope_clause(staff: StaffScope):
    """SQL mirror of _message_visible for supplier mail (PO pair, or a PO-less
    mail of an in-scope supplier). Customer-inbox messages are left out."""
    M = CommunicationMessage
    return or_(
        staff.pair_clause(M.supplier_name, M.supplier_po_no),
        and_(M.supplier_po_no.is_(None), staff.supplier_clause(M.supplier_id, M.supplier_name)),
    )


@router.get("/sent-feed")
def sent_feed(
    since: Optional[str] = Query(None, description="ISO timestamp; only sends after this"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Recently SENT outbound messages — drives the live 'mail sent' toasts.

    Returns `server_time` (naive UTC) so the client can poll back with it as
    `since` and receive only newly-sent items.
    """
    stmt = select(CommunicationMessage).where(
        CommunicationMessage.direction == "OUTGOING",
        CommunicationMessage.status == "SENT",
        CommunicationMessage.sent_at.isnot(None),
    )
    if staff is not None:
        stmt = stmt.where(_message_scope_clause(staff))
    if since:
        try:
            ts = datetime.fromisoformat(since.replace("Z", ""))
            if ts.tzinfo is not None:
                ts = ts.replace(tzinfo=None)
            stmt = stmt.where(CommunicationMessage.sent_at > ts)
        except ValueError:
            pass
    rows = db.scalars(
        stmt.order_by(CommunicationMessage.sent_at.desc()).limit(limit)
    ).all()
    items = [
        {
            "id": m.id,
            "subject": m.subject,
            "supplier_name": m.supplier_name,
            "to": (m.to_emails[0] if m.to_emails else m.receiver_email),
            "mail_type": m.mail_type,
            "sent_at": m.sent_at.isoformat() if m.sent_at else None,
        }
        for m in rows
    ]
    return {"items": items, "server_time": datetime.utcnow().isoformat()}

# ─────────────────────────────────────────────────────────────────────────────
# Signal display helpers (read-only mapping, no business logic)
# ─────────────────────────────────────────────────────────────────────────────
def _po_display(rec: ProcurementRecord) -> str | None:
    """Supplier-facing PO number for subjects/bodies: the PO document reference
    (CRM PoShortRefTrnNo, e.g. 2627-001703) when present, else the internal
    counter. The counter is recycled across suppliers and means nothing to them."""
    return rec.po_short_ref or rec.supplier_po_no


_SIGNAL_RANK: dict[str, int] = {"GREEN": 1, "YELLOW": 2, "RED": 3, "BLACK": 4}
_HEALTH: dict[str, int] = {"GREEN": 88, "YELLOW": 65, "RED": 35, "BLACK": 12}
_RISK_LEVEL: dict[str, str] = {
    "GREEN": "LOW",
    "YELLOW": "MEDIUM",
    "RED": "HIGH",
    "BLACK": "CRITICAL",
}

_MAIL_TYPE_TO_SIGNAL: dict[str, str] = {
    "BLACK_ESCALATION": "BLACK",
    "AI_REQUIRED": "RED",
    "RED_DAY1": "RED",
    "RED_DAY2": "RED",
    "YELLOW_REMINDER": "YELLOW",
    "GREEN_PO_RELEASE": "GREEN",
    "GENERAL_FOLLOWUP": "GREEN",
}


def _norm_signal(s: Optional[str]) -> str:
    v = (s or "GREEN").upper()
    return v if v in _SIGNAL_RANK else "GREEN"


def _worst_signal(signals: list[str]) -> str:
    if not signals:
        return "GREEN"
    return max(signals, key=lambda s: _SIGNAL_RANK.get(_norm_signal(s), 1))


def _signal_from_mail_type(mail_type: str) -> str:
    t = (mail_type or "").upper()
    for k, v in _MAIL_TYPE_TO_SIGNAL.items():
        if k in t:
            return v
    if "BLACK" in t or "CRITIC" in t or "ESCAL" in t:
        return "BLACK"
    if "RED" in t:
        return "RED"
    if "YELLOW" in t or "REMIND" in t or "DELAY" in t:
        return "YELLOW"
    return "GREEN"


def _validate_enum(field: str, value: str, allowed: tuple[str, ...]) -> None:
    if value not in allowed:
        raise HTTPException(422, f"{field} must be one of: {', '.join(allowed)}")


def _is_po_group_mail(row: MailHistory) -> bool:
    return (row.material_name or "").strip().upper().startswith("ALL MATERIALS") or (
        row.mail_type or ""
    ).strip().upper().startswith("PO_")


def _po_message_table_rows(po_group: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not po_group:
        return []
    rows: list[dict[str, Any]] = []
    for material in po_group.get("materials") or []:
        commitment = material.get("commitment") or {}
        rows.append(
            {
                "crm_no": material.get("crm_no"),
                "material_name": material.get("material_name"),
                "qty": material.get("po_qty"),
                "uom": material.get("uom"),
                "due_date": material.get("due_date"),
                "status": material.get("current_status") or material.get("signal"),
                "commitment_date": commitment.get("commitment_date"),
                "remark": commitment.get("supplier_remark"),
            }
        )
    return rows


def _reply_message_table_rows(body: str | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in parse_reply_table(body):
        commitment_date = row.get("commitment_date")
        rows.append(
            {
                "crm_no": row.get("material_code"),
                "material_name": row.get("material_name"),
                "qty": row.get("quantity"),
                "uom": None,
                "due_date": None,
                "status": row.get("supplier_status"),
                "commitment_date": commitment_date.isoformat()
                if commitment_date
                else None,
                "remark": row.get("remark"),
            }
        )
    return rows


def _norm_cell(value: Any) -> str:
    return str(value or "").strip().upper()


def _merge_po_and_reply_rows(
    po_rows: list[dict[str, Any]], reply_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not po_rows:
        return reply_rows
    if not reply_rows:
        return po_rows

    merged: list[dict[str, Any]] = []
    for po_row in po_rows:
        reply = next(
            (
                row
                for row in reply_rows
                if (
                    _norm_cell(row.get("crm_no"))
                    and _norm_cell(row.get("crm_no")) == _norm_cell(po_row.get("crm_no"))
                )
                or (
                    _norm_cell(row.get("material_name"))
                    and _norm_cell(row.get("material_name"))
                    == _norm_cell(po_row.get("material_name"))
                )
            ),
            None,
        )
        if not reply:
            merged.append(po_row)
            continue

        next_row = dict(po_row)
        if reply.get("qty") is not None:
            next_row["qty"] = reply.get("qty")
        if reply.get("status") not in (None, "", "-"):
            next_row["status"] = reply.get("status")
        if reply.get("commitment_date") not in (None, "", "-"):
            next_row["commitment_date"] = reply.get("commitment_date")
        if reply.get("remark") not in (None, "", "-"):
            next_row["remark"] = reply.get("remark")
        merged.append(next_row)

    return merged


def _reply_rows_match_po(
    po_rows: list[dict[str, Any]], reply_rows: list[dict[str, Any]]
) -> bool:
    if not po_rows or not reply_rows:
        return False

    po_keys = {
        (_norm_cell(row.get("crm_no")), _norm_cell(row.get("material_name")))
        for row in po_rows
    }
    matches = 0
    for row in reply_rows:
        key = (_norm_cell(row.get("crm_no")), _norm_cell(row.get("material_name")))
        if key in po_keys:
            matches += 1
            continue
        crm = key[0]
        material = key[1]
        if any((crm and crm == po_crm) or (material and material == po_material) for po_crm, po_material in po_keys):
            matches += 1

    return matches > 0 and matches >= min(len(reply_rows), max(1, len(po_rows) // 2))


def _looks_like_po_draft_echo(body: str | None) -> bool:
    text = (body or "").upper()
    return (
        "THIS IS A FOLLOW-UP FOR PO NO." in text
        and "PLEASE REPLY BY FILLING THE FOLLOWING COLUMNS" in text
    )


# ─────────────────────────────────────────────────────────────────────────────
# 1. Dashboard
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/dashboard")
def comm_dashboard(
    db: Session = Depends(get_db),
    viewer: User = Depends(get_current_staff),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Aggregate KPI counts from existing data sources. Task counters follow
    task visibility (admins: all; others: open tasks they are involved in);
    every other counter follows the staff scope (own POs + assigned suppliers)."""

    # Extra scope condition per model (None = admin, no filter).
    scope_cond: dict[Any, Any] = {}
    if staff is not None:
        scope_cond = {
            SupplierMaster: staff.supplier_clause(SupplierMaster.id, SupplierMaster.supplier_name),
            ProcurementRecord: staff.record_clause(ProcurementRecord),
            MailHistory: staff.pair_clause(MailHistory.supplier_name, MailHistory.supplier_po_no),
            CommunicationMessage: _message_scope_clause(staff),
        }

    def _count(model: Any, *conds: Any) -> int:
        stmt = select(func.count(model.id))
        for c in conds:
            stmt = stmt.where(c)
        if model in scope_cond:
            stmt = stmt.where(scope_cond[model])
        return db.execute(stmt).scalar_one()

    def _task_count(*conds: Any) -> int:
        stmt = select(CommunicationTask)
        for c in conds:
            stmt = stmt.where(c)
        if task_vis.sees_all_tasks(viewer):
            return _count(CommunicationTask, *conds)
        return len(task_vis.filter_visible(db.scalars(task_vis.scope_stmt(stmt, viewer)).all(), viewer))

    return {
        "active_suppliers": _count(SupplierMaster, SupplierMaster.is_active.is_(True)),
        # Open lines only (po_open_lines), same as every other PO count.
        "active_pos": _count(ProcurementRecord, open_line_clause(), supplier_visible_clause()),
        "draft_mails": _count(MailHistory, MailHistory.sent_status == "DRAFT"),
        "sent_mails": _count(MailHistory, MailHistory.sent_status != "DRAFT"),
        "open_tasks": _task_count(CommunicationTask.status != "DONE"),
        "critical_escalations": _task_count(CommunicationTask.signal == "BLACK"),
        "delayed_pos": _count(
            ProcurementRecord, ProcurementRecord.signal.in_(["RED", "BLACK"]), open_line_clause(),
            supplier_visible_clause(),
        ),
        "waiting_supplier": _task_count(CommunicationTask.status == "WAITING_SUPPLIER"),
        "unread_inbound": _count(
            CommunicationMessage,
            CommunicationMessage.direction == "INCOMING",
            reads.unread_clause(_uid(viewer)),
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 2. Suppliers list
# ─────────────────────────────────────────────────────────────────────────────
def _live_supplier_keys(
    db: Session, rec_conds: tuple = (), msg_conds: tuple = (), user_id: Optional[int] = None
) -> tuple[set[str], set[int]]:
    """Suppliers worth listing in the hub: at least one OPEN PO line, or an
    unread supplier mail. Suppliers whose POs are all closed / expired (delisted
    from the CRM pending desk, fully received, cancelled) drop out — ~85-90% of
    lines — which also keeps the list fast. Returns (UPPER names, supplier ids)."""
    names = {
        n.strip().upper()
        for n in db.scalars(
            select(ProcurementRecord.supplier_name)
            .where(open_line_clause(), supplier_visible_clause(),
                   ProcurementRecord.supplier_name.isnot(None), *rec_conds)
            .distinct()
        ).all()
        if n and n.strip()
    }
    ids: set[int] = set()
    for name, sid in db.execute(
        select(CommunicationMessage.supplier_name, CommunicationMessage.supplier_id)
        .where(
            CommunicationMessage.direction == "INCOMING",
            reads.unread_clause(user_id),
            *msg_conds,
        )
        .distinct()
    ).all():
        if name and name.strip():
            names.add(name.strip().upper())
        if sid is not None:
            ids.add(int(sid))
    return names, ids


@router.get("/suppliers")
def list_suppliers(
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    # Plain default (not Query(...)) so direct Python calls get False too.
    include_idle: bool = False,
    viewer: ViewerDep = None,
) -> list[dict[str, Any]]:
    """Supplier list (optionally served from the Redis Hub cache)."""
    return hub_cache.cached(
        "staff-suppliers", _read_scope(staff, viewer), {"idle": include_idle},
        lambda: _list_suppliers_uncached(db, staff, include_idle, _uid(viewer)),
    )


def _list_suppliers_uncached(
    db: Session,
    staff: Optional[StaffScope] = None,
    include_idle: bool = False,
    user_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Live supplier list from supplier_master enriched with PO / mail / task aggregates.
    Also surfaces procurement_records suppliers not yet in master.
    Non-admins get only their in-scope suppliers, with counts over their own POs.
    Suppliers with only closed / expired POs and nothing unread are left out
    unless ``include_idle``.
    """
    masters = db.scalars(
        select(SupplierMaster).where(SupplierMaster.is_active.is_(True))
    ).all()
    # Names of every active master: a master hidden below (idle / out of scope)
    # must not reappear as a "not in master" extra name.
    all_master_upper = {m.supplier_name.strip().upper() for m in masters}
    if staff is not None:
        masters = [m for m in masters if staff.allows_supplier(m.supplier_name, m.id)]
    live_names: Optional[set[str]] = None
    if not include_idle:
        live_names, live_ids = _live_supplier_keys(
            db,
            rec_conds=(staff.record_clause(ProcurementRecord),) if staff is not None else (),
            msg_conds=(_message_scope_clause(staff),) if staff is not None else (),
            user_id=user_id,
        )
        masters = [
            m for m in masters
            if m.supplier_name.strip().upper() in live_names or m.id in live_ids
        ]
    po_names: list[str] = list(
        db.execute(select(ProcurementRecord.supplier_name).distinct()).scalars().all()
    )
    extra_names: list[str] = sorted(
        {
            n.strip()
            for n in po_names
            if n and n.strip().upper() not in all_master_upper
            and (staff is None or staff.allows_supplier(n))
            and (live_names is None or n.strip().upper() in live_names)
        }
    )

    # All rows in one pass of grouped queries (was ~7 queries per supplier).
    result = _build_supplier_entries(
        db,
        [(m.id, m.supplier_name) for m in masters] + [(None, name) for name in extra_names],
        staff,
        user_id=user_id,
    )

    result.sort(
        key=lambda s: (
            # Never by read state: reading a mail must not move its supplier.
            -_SIGNAL_RANK.get(_norm_signal(s["highest_signal"]), 1),
            -(1 if s["last_activity_at"] else 0),
        )
    )
    return result


def _build_supplier_entries(
    db: Session,
    entries: list[tuple[Optional[int], str]],
    staff: Optional[StaffScope] = None,
    user_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Batched :func:`_build_supplier_entry` for many suppliers.

    Same rows, same rules, but each aggregate is one grouped query over all the
    suppliers instead of one query per supplier (the per-supplier loop cost ~7
    round trips each, ~2,100 for 300 suppliers). Rows are matched on
    UPPER(stored name) == stripped upper name, exactly like the single version.
    """
    if not entries:
        return []
    uppers = sorted({name.strip().upper() for _sid, name in entries})
    ids = sorted({sid for sid, _name in entries if sid})

    rec_scope = [staff.record_clause(ProcurementRecord)] if staff is not None else []
    mail_scope = (
        [staff.pair_clause(MailHistory.supplier_name, MailHistory.supplier_po_no)]
        if staff is not None
        else []
    )
    msg_scope = [_message_scope_clause(staff)] if staff is not None else []

    # Open, supplier-visible PO lines: count + signals per supplier.
    rec_upper = func.upper(ProcurementRecord.supplier_name)
    po_count: dict[str, int] = {}
    po_signals: dict[str, list[str]] = {}
    for u, sig, n in db.execute(
        select(rec_upper, ProcurementRecord.signal, func.count(ProcurementRecord.id))
        .where(rec_upper.in_(uppers), open_line_clause(), supplier_visible_clause(), *rec_scope)
        .group_by(rec_upper, ProcurementRecord.signal)
    ).all():
        po_count[u] = po_count.get(u, 0) + int(n)
        po_signals.setdefault(u, []).append(_norm_signal(sig))

    # Mail counts, drafts and the latest mail per supplier.
    mail_upper = func.upper(MailHistory.supplier_name)
    mail_where = [mail_upper.in_(uppers), *mail_scope]
    mail_stats: dict[str, tuple[int, int, Any]] = {}
    for u, total, drafts, last_at in db.execute(
        select(
            mail_upper,
            func.count(MailHistory.id),
            func.count(MailHistory.id).filter(MailHistory.sent_status == "DRAFT"),
            func.max(MailHistory.created_at),
        )
        .where(*mail_where)
        .group_by(mail_upper)
    ).all():
        mail_stats[u] = (int(total or 0), int(drafts or 0), last_at)
    latest_subject: dict[str, str] = {}
    want = {(u, s[2]) for u, s in mail_stats.items() if s[2] is not None}
    if want:
        for u, subj, at in db.execute(
            select(mail_upper, MailHistory.subject, MailHistory.created_at)
            .where(*mail_where, MailHistory.created_at.in_(sorted({at for _u, at in want})))
        ).all():
            if (u, at) in want and u not in latest_subject:
                latest_subject[u] = subj

    # Open tasks per supplier (by name, as before).
    task_upper = func.upper(CommunicationTask.supplier_name)
    open_tasks: dict[str, int] = dict(
        (u, int(n))
        for u, n in db.execute(
            select(task_upper, func.count(CommunicationTask.id))
            .where(task_upper.in_(uppers), CommunicationTask.status != "DONE")
            .group_by(task_upper)
        ).all()
    )

    # Incoming messages matched by name OR supplier id: count per (name, id)
    # group, then add up the groups that match each supplier (no double count —
    # each group is a distinct set of rows).
    msg_upper = func.upper(CommunicationMessage.supplier_name)
    owner = or_(msg_upper.in_(uppers), CommunicationMessage.supplier_id.in_(ids)) if ids else msg_upper.in_(uppers)

    def _grouped(*conds: Any) -> list[tuple[Optional[str], Optional[int], int]]:
        return [
            (u, sid, int(n))
            for u, sid, n in db.execute(
                select(msg_upper, CommunicationMessage.supplier_id, func.count(CommunicationMessage.id))
                .where(CommunicationMessage.direction == "INCOMING", owner, *conds)
                .group_by(msg_upper, CommunicationMessage.supplier_id)
            ).all()
        ]

    unread_groups = _grouped(reads.unread_clause(user_id), *msg_scope)
    non_po_groups = _grouped(CommunicationMessage.supplier_po_no.is_(None))

    def _sum_for(groups: list[tuple[Optional[str], Optional[int], int]], upper: str, sid: Optional[int]) -> int:
        return sum(n for u, gsid, n in groups if u == upper or (sid and gsid == sid))

    mapped: set[int] = set()
    if ids:
        mapped = set(
            db.scalars(
                select(SupplierEmail.supplier_id).where(
                    SupplierEmail.supplier_id.in_(ids), SupplierEmail.is_active.is_(True)
                )
            ).all()
        )

    # Suppliers with no open line take their signal from their mail types.
    need_types = [u for u in uppers if not po_signals.get(u)]
    mail_types: dict[str, list[str]] = {}
    if need_types:
        for u, mt in db.execute(
            select(mail_upper, MailHistory.mail_type)
            .where(mail_upper.in_(need_types), *mail_scope)
            .distinct()
        ).all():
            mail_types.setdefault(u, []).append(mt)

    out: list[dict[str, Any]] = []
    for supplier_id, supplier_name in entries:
        upper = supplier_name.strip().upper()
        total, drafts, last_at = mail_stats.get(upper, (0, 0, None))
        sigs = po_signals.get(upper) or []
        if sigs:
            highest = _worst_signal(sigs)
        else:
            mail_signals = [_signal_from_mail_type(t) for t in mail_types.get(upper, [])]
            highest = _worst_signal(mail_signals) if mail_signals else "GREEN"
        out.append({
            "supplier_id": supplier_id,
            "supplier_name": supplier_name,
            "last_subject": latest_subject.get(upper) if last_at else None,
            "last_activity_at": last_at.isoformat() if last_at else None,
            "open_po_count": po_count.get(upper, 0),
            "mail_count": total,
            "draft_mail_count": drafts,
            "task_count": open_tasks.get(upper, 0),
            "unread_inbound": _sum_for(unread_groups, upper, supplier_id),
            "non_po_count": _sum_for(non_po_groups, upper, supplier_id),
            "highest_signal": highest,
            "health_score": _HEALTH.get(highest, 65),
            "mapping_status": "OK" if supplier_id and supplier_id in mapped else "NO_EMAIL",
        })
    return out


def _build_supplier_entry(
    db: Session,
    supplier_id: Optional[int],
    supplier_name: str,
    staff: Optional[StaffScope] = None,
    user_id: Optional[int] = None,
) -> dict[str, Any]:
    upper = supplier_name.strip().upper()
    # Non-admins: counts cover only their own POs of this supplier.
    rec_scope = [staff.record_clause(ProcurementRecord)] if staff is not None else []
    mail_scope = (
        [staff.pair_clause(MailHistory.supplier_name, MailHistory.supplier_po_no)]
        if staff is not None
        else []
    )
    msg_scope = [_message_scope_clause(staff)] if staff is not None else []

    # Open lines only (po_open_lines): closed lines neither count as open POs
    # nor lift the supplier's signal.
    pos = db.scalars(
        select(ProcurementRecord).where(
            func.upper(ProcurementRecord.supplier_name) == upper,
            open_line_clause(),
            supplier_visible_clause(),  # only POs the supplier can see
            *rec_scope,
        )
    ).all()

    # Aggregates instead of loading every historical mail row (lag on big suppliers).
    mail_where = [func.upper(MailHistory.supplier_name) == upper, *mail_scope]
    mail_count, draft_count = db.execute(
        select(
            func.count(MailHistory.id),
            func.count(MailHistory.id).filter(MailHistory.sent_status == "DRAFT"),
        ).where(*mail_where)
    ).one()
    latest = db.execute(
        select(MailHistory.subject, MailHistory.created_at)
        .where(*mail_where)
        .order_by(MailHistory.created_at.desc())
        .limit(1)
    ).first()

    open_task_count: int = db.execute(
        select(func.count(CommunicationTask.id)).where(
            func.upper(CommunicationTask.supplier_name) == upper,
            CommunicationTask.status != "DONE",
        )
    ).scalar_one()

    # Unread inbound supplier replies across this supplier's POs — drives the
    # bold row + dot + "new on top" ordering in the hub.
    unread_inbound: int = db.execute(
        select(func.count(CommunicationMessage.id)).where(
            CommunicationMessage.direction == "INCOMING",
            reads.unread_clause(user_id),
            or_(
                func.upper(CommunicationMessage.supplier_name) == upper,
                (CommunicationMessage.supplier_id == supplier_id)
                if supplier_id
                else False,
            ),
            *msg_scope,
        )
    ).scalar_one() or 0

    mapping_status = "NO_EMAIL"
    if supplier_id:
        email_row = db.scalar(
            select(SupplierEmail).where(
                SupplierEmail.supplier_id == supplier_id,
                SupplierEmail.is_active.is_(True),
            )
        )
        if email_row:
            mapping_status = "OK"

    # Incoming supplier mails with no PO ("Other Mails") — drives the toggle badge.
    non_po_count: int = db.execute(
        select(func.count(CommunicationMessage.id)).where(
            CommunicationMessage.direction == "INCOMING",
            CommunicationMessage.supplier_po_no.is_(None),
            or_(
                func.upper(CommunicationMessage.supplier_name) == upper,
                (CommunicationMessage.supplier_id == supplier_id)
                if supplier_id
                else False,
            ),
        )
    ).scalar_one() or 0

    # The signal comes from OPEN lines only: old follow-up mails of expired /
    # closed POs must not paint a supplier BLACK. A supplier listed only for an
    # unread mail (no open line) falls back to the mail history's signal.
    po_signals = [_norm_signal(p.signal) for p in pos]
    if po_signals:
        highest = _worst_signal(po_signals)
    else:
        mail_types = db.scalars(select(MailHistory.mail_type).where(*mail_where).distinct()).all()
        mail_signals = [_signal_from_mail_type(t) for t in mail_types]
        highest = _worst_signal(mail_signals) if mail_signals else "GREEN"

    return {
        "supplier_id": supplier_id,
        "supplier_name": supplier_name,
        "last_subject": latest.subject if latest else None,
        "last_activity_at": latest.created_at.isoformat() if latest else None,
        "open_po_count": len(pos),
        "mail_count": int(mail_count or 0),
        "draft_mail_count": int(draft_count or 0),
        "task_count": open_task_count,
        "unread_inbound": int(unread_inbound or 0),
        "non_po_count": int(non_po_count or 0),
        "highest_signal": highest,
        "health_score": _HEALTH.get(highest, 65),
        "mapping_status": mapping_status,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3. PO lists (two routes: by supplier_id and by supplier_name fallback)
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/suppliers/{supplier_id}/purchase-orders")
def supplier_pos_by_id(
    supplier_id: int,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> list[dict[str, Any]]:
    """POs for a supplier identified by supplier_master.id (Hub-cached)."""
    return hub_cache.cached(
        "staff-pos-id", _read_scope(staff, viewer), {"id": supplier_id},
        lambda: _supplier_pos_by_id_uncached(supplier_id, db, staff, _uid(viewer)),
    )


def _supplier_pos_by_id_uncached(
    supplier_id: int, db: Session, staff: Optional[StaffScope], user_id: Optional[int] = None
) -> list[dict[str, Any]]:
    supplier = db.get(SupplierMaster, supplier_id)
    if not supplier:
        raise HTTPException(404, "Supplier not found")
    return _scoped_pos(staff, _pos_for_supplier(db, supplier_id, supplier.supplier_name, user_id=user_id))


@router.get("/purchase-orders")
def pos_by_supplier_name(
    supplier_name: str = Query(...),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> list[dict[str, Any]]:
    """POs for a supplier identified by name (Hub-cached)."""
    return hub_cache.cached(
        "staff-pos-name", _read_scope(staff, viewer), {"name": supplier_name},
        lambda: _pos_by_supplier_name_uncached(supplier_name, db, staff, _uid(viewer)),
    )


def _pos_by_supplier_name_uncached(
    supplier_name: str, db: Session, staff: Optional[StaffScope], user_id: Optional[int] = None
) -> list[dict[str, Any]]:
    """POs for a supplier identified by name (fallback for suppliers without master entry)."""
    master = db.scalar(
        select(SupplierMaster).where(
            func.upper(SupplierMaster.supplier_name) == supplier_name.strip().upper()
        )
    )
    return _scoped_pos(
        staff, _pos_for_supplier(db, master.id if master else None, supplier_name, user_id=user_id)
    )


def _scoped_pos(staff: Optional[StaffScope], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the vendor-PO threads where any of its counters is in scope."""
    if staff is None:
        return rows
    return [
        r for r in rows
        if any(
            staff.allows_pair(r.get("supplier_name"), c)
            for c in (r.get("supplier_po_nos") or [r.get("supplier_po_no")])
        )
    ]


def _ack_fields(row: Any) -> dict[str, Any]:
    """`acknowledged_at` (ISO, UTC) + `acknowledged_via` for a hub PO row."""
    if row is None:
        return {"acknowledged_at": None, "acknowledged_via": None}
    return {
        "acknowledged_at": row.acknowledged_at.isoformat() + "Z" if row.acknowledged_at else None,
        "acknowledged_via": row.via,
    }


def _pos_for_supplier(
    db: Session, supplier_id: Optional[int], supplier_name: str, user_id: Optional[int] = None
) -> list[dict[str, Any]]:
    """Return one entry per vendor PO for the supplier, materials nested inside.

    Threads bucket by the vendor PO document (`po_short_ref` — the "Vendor PO
    No." the supplier and the Orders page use), not the recycled CRM counter:
    one document can span several counters and one counter can carry two
    documents. Records without a ref fall back to their counter."""
    upper = supplier_name.strip().upper()
    records = db.scalars(
        select(ProcurementRecord)
        # Only POs the supplier can see: CRM-approved and released
        # (po_visibility). Unreleased POs live on the PO approvals page.
        .where(func.upper(ProcurementRecord.supplier_name) == upper, supplier_visible_clause())
        .order_by(ProcurementRecord.shipment_date)
    ).all()

    buckets = po_followup_service.vendor_ref_buckets(records)
    from ..services import po_ack_service

    acks = po_ack_service.acks_for_supplier(db, supplier_name)

    # Prefetch everything the threads need in a handful of queries instead of
    # ~8 per vendor-PO thread (commitments/supplier meta, mails, tasks, inbound
    # messages). Per-thread numbers are then summed in memory using the same
    # membership rule as _msg_group_clause.
    ctx = po_followup_service.build_bulk_group_context(db, records)
    all_ids = [r.id for r in records]
    all_counters_sup = sorted({r.supplier_po_no for r in records if r.supplier_po_no})
    mail_by_rec: dict[int, tuple[int, Any]] = {}
    task_by_rec: dict[int, int] = {}
    # (record id, counter, unread for this user, created_at)
    inbound: list[tuple[Optional[int], Optional[str], bool, Any]] = []
    if all_ids:
        for rid, n, last_at in db.execute(
            select(MailHistory.procurement_record_id, func.count(MailHistory.id), func.max(MailHistory.created_at))
            .where(MailHistory.procurement_record_id.in_(all_ids))
            .group_by(MailHistory.procurement_record_id)
        ).all():
            mail_by_rec[rid] = (int(n), last_at)
        for rid, n in db.execute(
            select(CommunicationTask.procurement_record_id, func.count(CommunicationTask.id))
            .where(CommunicationTask.procurement_record_id.in_(all_ids), CommunicationTask.status != "DONE")
            .group_by(CommunicationTask.procurement_record_id)
        ).all():
            task_by_rec[rid] = int(n)
    if all_ids or all_counters_sup:
        rows = db.execute(
            select(
                CommunicationMessage.id,
                CommunicationMessage.procurement_record_id,
                CommunicationMessage.supplier_po_no,
                CommunicationMessage.read_at,
                CommunicationMessage.read_tracked,
                CommunicationMessage.created_at,
            ).where(
                CommunicationMessage.direction == "INCOMING",
                _msg_group_clause(all_counters_sup, all_ids, supplier_name, supplier_id),
            )
        ).all()
        states = reads.own_states(db, user_id, [row[0] for row in rows])
        inbound = [
            (rid, po, reads.is_unread(states, mid, read_at, tracked, user_id), created_at)
            for mid, rid, po, read_at, tracked, created_at in rows
        ]

    def _thread_msgs(counters: list[str], record_ids: list[int]):
        """Inbound rows of one thread — same rule as _msg_group_clause (owner
        filter for counter-only rows is already applied by the prefetch)."""
        rids, ctrs = set(record_ids), set(counters)
        return [
            (unread, created_at)
            for rid, po, unread, created_at in inbound
            if (rid is not None and rid in rids) or (rid is None and po in ctrs)
        ]

    # A closed PO the supplier wrote about in this window stays listed.
    closed_recent_since = datetime.utcnow() - timedelta(days=CLOSED_THREAD_RECENT_DAYS)
    result: list[dict[str, Any]] = []
    for _key, bucket_items in buckets.items():
        # Open lines only (po_open_lines). A fully closed PO thread is hidden,
        # unless the supplier wrote recently or it still has unread mail — a
        # reply must never vanish from the hub, and reading it must not hide
        # it either (the rule does not depend on read state alone). Such a
        # thread is flagged "closed".
        items = open_lines(bucket_items)
        po_closed = not items
        if po_closed:
            all_counters = sorted({r.supplier_po_no for r in bucket_items if r.supplier_po_no})
            closed_msgs = _thread_msgs(all_counters, [r.id for r in bucket_items])
            unread_closed = sum(1 for unread, _c in closed_msgs if unread)
            recent_closed = any(c is not None and c >= closed_recent_since for _u, c in closed_msgs)
            if not unread_closed and not recent_closed:
                continue
            items = list(bucket_items)
        po_no = items[0].supplier_po_no
        group = po_followup_service.build_po_group_payload(
            db, items, supplier_name, po_no, ctx=ctx
        )
        record_ids = group["procurement_record_ids"]
        counters = group["supplier_po_nos"]
        mail_count = sum(mail_by_rec.get(rid, (0, None))[0] for rid in record_ids)
        open_task_count = sum(task_by_rec.get(rid, 0) for rid in record_ids)
        msgs = _thread_msgs(counters, record_ids)
        # Unread inbound supplier replies for this PO — WhatsApp-style badge.
        unread_inbound = sum(1 for unread, _c in msgs if unread)
        mail_times = [mail_by_rec[rid][1] for rid in record_ids if rid in mail_by_rec and mail_by_rec[rid][1]]
        last_mail_at = max(mail_times) if mail_times else None
        inbound_times = [c for _r, c in msgs if c is not None]
        last_inbound_at = max(inbound_times) if inbound_times else None
        signal = _norm_signal(group["overall_signal"])
        result.append(
            {
                # legacy keys kept for the existing frontend table
                "procurement_record_id": group["anchor_record_id"],
                "supplier_id": supplier_id or group.get("supplier_id"),
                "supplier_name": supplier_name,
                "supplier_po_no": po_no,
                # Every recycled CRM counter this vendor-PO thread spans.
                "supplier_po_nos": counters,
                # Supplier-facing PO document number (CRM PoShortRefTrnNo).
                "po_ref": group.get("po_ref"),
                "material_name": f"ALL MATERIALS ({group['material_count']})",
                "qty": sum(
                    (float(m.get("po_qty")) for m in group["materials"] if m.get("po_qty") is not None),
                    0.0,
                ) or None,
                "shipment_date": group.get("earliest_due_date"),
                "signal": signal,
                "closed": po_closed,
                "risk_level": _RISK_LEVEL.get(signal, "MEDIUM"),
                "mail_count": mail_count,
                "task_count": open_task_count,
                "unread_inbound": int(unread_inbound or 0),
                "latest_inbound_at": last_inbound_at.isoformat() if last_inbound_at else None,
                "last_activity_at": last_mail_at.isoformat() if last_mail_at else None,
                # new PO-wise payload
                "material_count": group["material_count"],
                "materials": group["materials"],
                "procurement_record_ids": record_ids,
                # Supplier PO acknowledgement (link / portal), if any.
                **_ack_fields(acks.get(po_ack_service.po_key(po_no, group.get("po_ref")))),
            }
        )

    rank_dir = {"BLACK": 0, "RED": 1, "YELLOW": 2, "GREEN": 3}
    result.sort(
        key=lambda r: (
            # Never by read state: reading a mail must not move its PO.
            rank_dir.get(_norm_signal(r["signal"]), 3),
            r.get("shipment_date") or "9999-99-99",
        )
    )
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 4. PO Thread
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/thread")
def get_thread(
    supplier_id: Optional[int] = None,
    procurement_record_id: Optional[int] = None,
    supplier_po_no: Optional[str] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> dict[str, Any]:
    """Build conversation thread from existing mail_history for a given PO.

    When `non_po_subject` is given (and no PO), returns the supplier's non-PO
    "Other Mails" conversation for that subject instead.
    """
    if non_po_subject is not None:
        return _non_po_thread(db, supplier_id, supplier_name, non_po_subject, staff, _uid(viewer))
    if procurement_record_id is not None or supplier_po_no:
        _assert_po_scope(
            db, staff, procurement_record_id=procurement_record_id,
            supplier_po_no=supplier_po_no, supplier_name=supplier_name, supplier_id=supplier_id,
        )

    stmt = select(MailHistory)
    selected_rec: Optional[ProcurementRecord] = None
    po_scoped_record_ids: list[int] = []
    group_records: list[ProcurementRecord] = []
    group_counters: list[str] = []

    # The supplier this thread request is about — the CRM PoNo counter is
    # recycled across suppliers, so PO-number filters below must stay paired
    # with a supplier or threads of unrelated suppliers bleed into each other.
    req_name: Optional[str] = (supplier_name or "").strip() or None
    if req_name is None and supplier_id is not None:
        _sup = db.get(SupplierMaster, supplier_id)
        req_name = _sup.supplier_name if _sup else None

    if procurement_record_id is not None:
        selected_rec = db.get(ProcurementRecord, procurement_record_id)
        if selected_rec and selected_rec.supplier_po_no:
            # The thread spans the whole vendor PO document, which can sit
            # under several recycled CRM counters (and one counter can carry
            # two documents — those must NOT merge).
            group_records = po_followup_service.vendor_ref_group_for_record(
                db, selected_rec
            )
            po_scoped_record_ids = [r.id for r in group_records]
            group_counters = sorted(
                {r.supplier_po_no for r in group_records if r.supplier_po_no}
            )

    if procurement_record_id is not None and selected_rec and selected_rec.supplier_po_no:
        stmt = stmt.where(
            or_(
                MailHistory.procurement_record_id.in_(
                    po_scoped_record_ids or [procurement_record_id]
                ),
                # Counter-linked mails without a record link; a record link
                # outside the group means the other vendor PO on this counter.
                and_(
                    MailHistory.procurement_record_id.is_(None),
                    MailHistory.supplier_po_no.in_(group_counters),
                ),
            )
        )
        if selected_rec.supplier_name:
            stmt = stmt.where(
                func.upper(MailHistory.supplier_name)
                == selected_rec.supplier_name.strip().upper()
            )
    elif procurement_record_id is not None:
        stmt = stmt.where(MailHistory.procurement_record_id == procurement_record_id)
    elif supplier_po_no:
        stmt = stmt.where(MailHistory.supplier_po_no == supplier_po_no)
        if req_name:
            stmt = stmt.where(
                func.upper(MailHistory.supplier_name) == req_name.strip().upper()
            )
    else:
        return _empty_thread(supplier_id, procurement_record_id, supplier_po_no)

    mails = db.scalars(stmt.order_by(MailHistory.created_at.asc())).all()

    rec: Optional[ProcurementRecord] = None
    if procurement_record_id is not None:
        rec = selected_rec or db.get(ProcurementRecord, procurement_record_id)
    elif mails:
        rec = db.get(ProcurementRecord, mails[0].procurement_record_id)

    if rec:
        signal = _norm_signal(rec.signal)
        sname = rec.supplier_name
        s_po_no = rec.supplier_po_no
        s_id = supplier_id or (mails[0].supplier_id if mails else None)
        rec_id = rec.id
    elif mails:
        mail_sigs = [_signal_from_mail_type(m.mail_type) for m in mails]
        signal = _worst_signal(mail_sigs)
        sname = mails[0].supplier_name
        s_po_no = mails[0].supplier_po_no
        s_id = supplier_id or mails[0].supplier_id
        rec_id = mails[0].procurement_record_id
    else:
        # No procurement record and no legacy mail history — fall back to
        # communication_messages so newly-fetched supplier replies still surface.
        fallback = _load_comm_messages(db, procurement_record_id, supplier_po_no, req_name)
        if not fallback:
            return _empty_thread(supplier_id, procurement_record_id, supplier_po_no)
        first = fallback[0]
        signal = "GREEN"
        sname = first.supplier_name
        s_po_no = first.supplier_po_no or supplier_po_no
        s_id = supplier_id or first.supplier_id
        rec_id = first.procurement_record_id or 0

    if group_records:
        # The resolved vendor-PO group — NOT the bare counter, which can span
        # two vendor POs or cover only part of this one.
        po_group = po_followup_service.build_po_group_payload(
            db, group_records, sname, s_po_no
        )
    else:
        po_group = (
            po_followup_service.get_po_group(db, sname, s_po_no)
            if sname and s_po_no
            else None
        )
    po_table_rows = _po_message_table_rows(po_group)

    messages = [
        {
            "id": m.id,
            "procurement_record_id": m.procurement_record_id,
            "supplier_id": m.supplier_id,
            "supplier_name": m.supplier_name,
            "supplier_po_no": m.supplier_po_no,
            "material_name": m.material_name,
            "to_emails": m.to_emails,
            "cc_emails": m.cc_emails,
            "bcc_emails": m.bcc_emails,
            "escalation_emails": m.escalation_emails,
            "subject": m.subject,
            "body": m.body,
            "body_html": message_html.text_and_html(m)[1],
            "mail_type": m.mail_type,
            "sent_status": m.sent_status,
            "created_at": m.created_at.isoformat(),
            "sent_at": m.sent_at.isoformat() if m.sent_at else None,
            "remarks": m.remarks,
            "signal": _signal_from_mail_type(m.mail_type),
            "source": "mail_history",
            "direction": "OUTGOING",
            "table_format": "PO_MATERIALS"
            if _is_po_group_mail(m) and po_table_rows
            else None,
            "table_rows": po_table_rows if _is_po_group_mail(m) else [],
        }
        for m in mails
    ]

    # Merge CommunicationMessage rows (new pipeline) for the same PO/record.
    comm_msgs = _load_comm_messages(
        db,
        rec_id,
        s_po_no,
        sname or req_name,
        record_ids=po_scoped_record_ids,
        counters=group_counters,
    )
    cm_attachments = attachment_service.for_messages(db, [cm.id for cm in comm_msgs])
    uid = _uid(viewer)
    read_states = reads.own_states(db, uid, [cm.id for cm in comm_msgs if cm.direction == "INCOMING"])
    flag_map = reads.own_flags(db, uid, [cm.id for cm in comm_msgs])
    for cm in comm_msgs:
        reply_rows = _reply_message_table_rows(cm.body)
        outgoing_po_rows = (
            po_table_rows
            if cm.direction == "OUTGOING"
            and (cm.mail_type or "").strip().upper().startswith("PO_")
            else []
        )
        echoed_po_rows = (
            _merge_po_and_reply_rows(po_table_rows, reply_rows)
            if cm.direction == "INCOMING"
            and po_table_rows
            and (
                _looks_like_po_draft_echo(cm.body)
                or _reply_rows_match_po(po_table_rows, reply_rows)
            )
            else []
        )
        messages.append(
            {
                "id": f"cm-{cm.id}",
                "procurement_record_id": cm.procurement_record_id,
                "supplier_id": cm.supplier_id,
                "supplier_name": cm.supplier_name,
                "supplier_po_no": cm.supplier_po_no,
                "material_name": None,
                "to_emails": cm.to_emails,
                "cc_emails": cm.cc_emails,
                "bcc_emails": cm.bcc_emails,
                "escalation_emails": [],
                "subject": cm.subject,
                "body": cm.body,
                "body_html": message_html.text_and_html(cm)[1],
                "mail_type": cm.mail_type,
                "sent_status": cm.status,
                "created_at": cm.created_at.isoformat(),
                "sent_at": cm.sent_at.isoformat() if cm.sent_at else None,
                "received_at": cm.received_at.isoformat() if cm.received_at else None,
                "sender_email": cm.sender_email,
                "receiver_email": cm.receiver_email,
                "remarks": None,
                "signal": _signal_from_mail_type(cm.mail_type or ""),
                "source": "communication_messages",
                "direction": cm.direction,
                "parsed": {
                    "status": cm.parsed_status,
                    "qty": float(cm.parsed_qty) if cm.parsed_qty is not None else None,
                    "date": cm.parsed_date.isoformat() if cm.parsed_date else None,
                },
                "error_message": cm.error_message,
                # This user's read state of a supplier mail (None for our own mails).
                "unread": reads.is_unread(read_states, cm.id, cm.read_at, cm.read_tracked, uid)
                if cm.direction == "INCOMING"
                else None,
                # This user's star / pin (per user, any direction).
                "important": flag_map.get(cm.id, (False, False))[0],
                "pinned": flag_map.get(cm.id, (False, False))[1],
                "attachments": cm_attachments.get(cm.id, []),
                "table_format": "PO_MATERIALS"
                if outgoing_po_rows
                else "PO_MATERIALS"
                if echoed_po_rows
                else "SUPPLIER_REPLY"
                if reply_rows
                else None,
                "table_rows": outgoing_po_rows or echoed_po_rows or reply_rows,
            }
        )

    messages.sort(key=lambda x: x.get("created_at") or "")

    return {
        "thread_id": f"COMM-{rec_id}",
        "supplier_id": s_id,
        "supplier_name": sname,
        "procurement_record_id": rec_id,
        "supplier_po_no": s_po_no,
        # Every recycled CRM counter this vendor-PO thread spans.
        "supplier_po_nos": group_counters or ([s_po_no] if s_po_no else []),
        # The supplier-facing PO document number (CRM PoShortRefTrnNo) — what the
        # supplier calls this PO. supplier_po_no stays the internal linkage key.
        "po_ref": (rec.po_short_ref if rec else None)
        or (po_group or {}).get("po_ref"),
        "signal": signal,
        "risk_level": _RISK_LEVEL.get(signal, "MEDIUM"),
        "messages": messages,
    }


def _thread_incoming(
    db: Session,
    supplier_po_no: Optional[str],
    procurement_record_id: Optional[int],
    supplier_id: Optional[int],
    supplier_name: Optional[str],
) -> list[CommunicationMessage]:
    """Every INCOMING supplier mail of one PO thread (read or not)."""
    # Resolve the supplier this thread belongs to so the recycled PO counter
    # never touches another supplier's inbound mail.
    req_name = (supplier_name or "").strip() or None
    if req_name is None and supplier_id is not None:
        _sup = db.get(SupplierMaster, supplier_id)
        req_name = _sup.supplier_name if _sup else None
    anchor_rec: Optional[ProcurementRecord] = (
        db.get(ProcurementRecord, procurement_record_id)
        if procurement_record_id is not None
        else None
    )
    if req_name is None and anchor_rec is not None:
        req_name = anchor_rec.supplier_name
    stmt = select(CommunicationMessage).where(CommunicationMessage.direction == "INCOMING")
    if anchor_rec is not None and anchor_rec.supplier_po_no:
        # The whole vendor-PO thread — every counter the document spans —
        # without touching the other vendor PO that may share one of them.
        group = po_followup_service.vendor_ref_group_for_record(db, anchor_rec)
        stmt = stmt.where(
            _msg_group_clause(
                sorted({r.supplier_po_no for r in group if r.supplier_po_no}),
                [r.id for r in group],
                req_name,
                supplier_id,
            )
        )
    elif supplier_po_no and procurement_record_id is not None:
        stmt = stmt.where(
            or_(
                _msg_po_clause(supplier_po_no, req_name, supplier_id),
                CommunicationMessage.procurement_record_id == procurement_record_id,
            )
        )
    elif supplier_po_no:
        stmt = stmt.where(_msg_po_clause(supplier_po_no, req_name, supplier_id))
    else:
        stmt = stmt.where(
            CommunicationMessage.procurement_record_id == procurement_record_id
        )
    return list(db.scalars(stmt.order_by(CommunicationMessage.created_at.asc())).all())


def _resolve_read_target(
    db: Session,
    staff: Optional[StaffScope],
    supplier_po_no: Optional[str],
    procurement_record_id: Optional[int],
    supplier_id: Optional[int],
    supplier_name: Optional[str],
    non_po_subject: Optional[str],
) -> list[CommunicationMessage]:
    """Scope-checked INCOMING mails of a PO thread or a no-PO subject thread."""
    if non_po_subject is not None:
        rows = _scoped_non_po(db, staff, supplier_id, supplier_name)
        if staff is not None and not rows:
            raise HTTPException(404, _NOT_FOUND)
        if _non_po_supplier_clause(supplier_id, supplier_name) is None:
            raise HTTPException(400, "Provide supplier_id or supplier_name")
        key = msg_service.normalize_subject(non_po_subject)
        return [
            m for m in rows
            if m.direction == "INCOMING" and msg_service.normalize_subject(m.subject) == key
        ]
    if not supplier_po_no and not procurement_record_id:
        raise HTTPException(400, "Provide supplier_po_no or procurement_record_id")
    _assert_po_scope(
        db, staff, procurement_record_id=procurement_record_id,
        supplier_po_no=supplier_po_no, supplier_name=supplier_name, supplier_id=supplier_id,
    )
    return _thread_incoming(db, supplier_po_no, procurement_record_id, supplier_id, supplier_name)


@router.post("/thread/mark-read")
def mark_thread_read(
    supplier_po_no: Optional[str] = None,
    procurement_record_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> dict[str, Any]:
    """Mark a thread's supplier mails as read for the caller (clears their badge).

    Read state is per user (Gmail-style): other users keep their own badge."""
    msgs = _resolve_read_target(
        db, staff, supplier_po_no, procurement_record_id, supplier_id, supplier_name, non_po_subject
    )
    marked = reads.set_state(db, _uid(viewer), msgs, True)
    db.commit()
    return {"marked": marked, "at": datetime.utcnow().isoformat()}


@router.post("/thread/mark-unread")
def mark_thread_unread(
    supplier_po_no: Optional[str] = None,
    procurement_record_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> dict[str, Any]:
    """Mark a thread as unread for the caller only, like Gmail: its latest
    supplier mail gets the unread badge back. Nothing changes for other users."""
    uid = _uid(viewer)
    if uid is None:
        raise HTTPException(400, "Mark as unread needs a signed-in user")
    msgs = _resolve_read_target(
        db, staff, supplier_po_no, procurement_record_id, supplier_id, supplier_name, non_po_subject
    )
    if not msgs:
        raise HTTPException(404, "No supplier mail in this thread to mark as unread")
    latest = max(msgs, key=lambda m: (m.received_at or m.created_at, m.id))
    marked = reads.set_state(db, uid, [latest], False)
    db.commit()
    return {"marked": marked, "message_id": latest.id, "at": datetime.utcnow().isoformat()}


@router.post("/messages/{message_id}/read-state")
def set_message_read_state(
    message_id: int,
    read: bool = Query(...),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> dict[str, Any]:
    """Mark ONE supplier mail read or unread for the caller only (Gmail-style)."""
    uid = _uid(viewer)
    if uid is None:
        raise HTTPException(400, "Read state needs a signed-in user")
    msg = db.get(CommunicationMessage, message_id)
    if msg is None or msg.direction != "INCOMING" or not _message_visible(db, staff, msg):
        raise HTTPException(404, _NOT_FOUND)
    changed = reads.set_state(db, uid, [msg], read)
    db.commit()
    return {"message_id": msg.id, "unread": not read, "changed": changed}


@router.post("/messages/{message_id}/flags")
def set_message_flags(
    message_id: int,
    important: Annotated[Optional[bool], Query()] = None,
    pinned: Annotated[Optional[bool], Query()] = None,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> dict[str, Any]:
    """Star (Important) and/or Pin ONE mail for the caller only."""
    uid = _uid(viewer)
    if uid is None:
        raise HTTPException(400, "Flags need a signed-in user")
    if important is None and pinned is None:
        raise HTTPException(400, "Nothing to change")
    msg = db.get(CommunicationMessage, message_id)
    if msg is None or not _message_visible(db, staff, msg):
        raise HTTPException(404, _NOT_FOUND)
    imp, pin = reads.set_flags(db, uid, msg.id, important=important, pinned=pinned)
    db.commit()
    return {"message_id": msg.id, "important": imp, "pinned": pin}


@router.get("/important-suppliers")
def important_suppliers(
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> list[dict[str, Any]]:
    """Suppliers holding mail the caller starred as Important, with counts."""
    from ..models.communication_message_flag import CommunicationMessageFlag as F

    uid = _uid(viewer)
    if uid is None:
        return []
    M = CommunicationMessage
    stmt = (
        select(func.upper(M.supplier_name), func.count(M.id))
        .join(F, and_(F.message_id == M.id, F.user_id == uid, F.is_important.is_(True)))
        .where(M.customer_mail_id.is_(None), M.supplier_name.isnot(None))
        .group_by(func.upper(M.supplier_name))
    )
    if staff is not None:
        stmt = stmt.where(_message_scope_clause(staff))
    return [
        # Upper-cased name: the list matches suppliers by name, case-blind.
        {"supplier_name": name, "important": int(n)}
        for name, n in db.execute(stmt).all()
    ]


def _empty_thread(
    supplier_id: Optional[int],
    procurement_record_id: Optional[int],
    supplier_po_no: Optional[str],
) -> dict[str, Any]:
    return {
        "thread_id": "COMM-0",
        "supplier_id": supplier_id,
        "supplier_name": None,
        "procurement_record_id": procurement_record_id,
        "supplier_po_no": supplier_po_no,
        "signal": "GREEN",
        "risk_level": "LOW",
        "messages": [],
    }


def _msg_group_clause(
    counters: list[str],
    record_ids: list[int],
    supplier_name: Optional[str],
    supplier_id: Optional[int] = None,
):
    """Filter CommunicationMessage down to one vendor-PO thread.

    A thread spans every record of one vendor PO document, which can sit under
    several recycled CRM counters. A message belongs to it when it is
    explicitly linked to one of the thread's records, or when it carries one of
    the thread's counters (supplier-scoped) WITHOUT a record link — a record
    link outside the group means the mail belongs to the other vendor PO
    sharing that recycled counter."""
    conds = []
    if record_ids:
        conds.append(CommunicationMessage.procurement_record_id.in_(record_ids))
    if counters:
        counter_clause = and_(
            CommunicationMessage.procurement_record_id.is_(None),
            CommunicationMessage.supplier_po_no.in_(counters),
        )
        owner = []
        if supplier_name and supplier_name.strip():
            owner.append(
                func.upper(CommunicationMessage.supplier_name)
                == supplier_name.strip().upper()
            )
        if supplier_id is not None:
            owner.append(CommunicationMessage.supplier_id == supplier_id)
        if owner:
            counter_clause = and_(counter_clause, or_(*owner))
        conds.append(counter_clause)
    if not conds:
        return CommunicationMessage.id.is_(None)
    return or_(*conds)


def _msg_po_clause(
    supplier_po_no: str,
    supplier_name: Optional[str],
    supplier_id: Optional[int] = None,
):
    """Filter CommunicationMessage by PO number AND supplier. The CRM PoNo is a
    recycled counter shared across suppliers, so a bare PO-number match pulls in
    other suppliers' threads; every PO match must be paired with the supplier."""
    clause = CommunicationMessage.supplier_po_no == supplier_po_no
    owner = []
    if supplier_name and supplier_name.strip():
        owner.append(
            func.upper(CommunicationMessage.supplier_name)
            == supplier_name.strip().upper()
        )
    if supplier_id is not None:
        owner.append(CommunicationMessage.supplier_id == supplier_id)
    if owner:
        clause = clause & or_(*owner)
    return clause


def _load_comm_messages(
    db: Session,
    procurement_record_id: Optional[int],
    supplier_po_no: Optional[str],
    supplier_name: Optional[str] = None,
    *,
    record_ids: Optional[list[int]] = None,
    counters: Optional[list[str]] = None,
) -> list[CommunicationMessage]:
    if record_ids or counters:
        # Resolved vendor-PO group: match the whole thread across its counters.
        return list(
            db.scalars(
                select(CommunicationMessage)
                .where(
                    _msg_group_clause(
                        counters or [], record_ids or [], supplier_name
                    )
                )
                .order_by(CommunicationMessage.created_at.asc())
            ).all()
        )
    po_clause = (
        _msg_po_clause(supplier_po_no, supplier_name) if supplier_po_no else None
    )
    stmt = select(CommunicationMessage)
    if procurement_record_id is not None and po_clause is not None:
        stmt = stmt.where(
            (CommunicationMessage.procurement_record_id == procurement_record_id)
            | po_clause
        )
    elif procurement_record_id is not None:
        stmt = stmt.where(CommunicationMessage.procurement_record_id == procurement_record_id)
    elif po_clause is not None:
        stmt = stmt.where(po_clause)
    else:
        return []
    return list(
        db.scalars(stmt.order_by(CommunicationMessage.created_at.asc())).all()
    )


# ─────────────────────────────────────────────────────────────────────────────
# 4b. "Other Mails" — incoming supplier mails with no PO, grouped by subject
# ─────────────────────────────────────────────────────────────────────────────
def _non_po_supplier_clause(supplier_id: Optional[int], supplier_name: Optional[str]):
    """SQL clause matching a supplier by id and/or (uppercased) name; None if neither."""
    clauses = []
    if supplier_name:
        clauses.append(
            func.upper(CommunicationMessage.supplier_name) == supplier_name.strip().upper()
        )
    if supplier_id is not None:
        clauses.append(CommunicationMessage.supplier_id == supplier_id)
    if not clauses:
        return None
    return or_(*clauses)


def _non_po_messages(
    db: Session, supplier_id: Optional[int], supplier_name: Optional[str]
) -> list[CommunicationMessage]:
    """All PO-less messages for a supplier (both incoming + our outgoing replies)."""
    clause = _non_po_supplier_clause(supplier_id, supplier_name)
    if clause is None:
        return []
    return list(
        db.scalars(
            select(CommunicationMessage)
            .where(CommunicationMessage.supplier_po_no.is_(None), clause)
            .order_by(CommunicationMessage.created_at.asc())
        ).all()
    )


def _non_po_message_dict(
    cm: CommunicationMessage,
    unread: Optional[bool] = None,
    flags: tuple[bool, bool] = (False, False),
) -> dict[str, Any]:
    """Thread message shape for a non-PO mail (same keys as the PO thread)."""
    reply_rows = _reply_message_table_rows(cm.body) if cm.direction == "INCOMING" else []
    return {
        "id": f"cm-{cm.id}",
        "procurement_record_id": None,
        "supplier_id": cm.supplier_id,
        "supplier_name": cm.supplier_name,
        "supplier_po_no": None,
        "material_name": None,
        "to_emails": cm.to_emails,
        "cc_emails": cm.cc_emails,
        "bcc_emails": cm.bcc_emails,
        "escalation_emails": [],
        "subject": cm.subject,
        "body": cm.body,
        "body_html": message_html.text_and_html(cm)[1],
        "mail_type": cm.mail_type,
        "sent_status": cm.status,
        "created_at": cm.created_at.isoformat(),
        "sent_at": cm.sent_at.isoformat() if cm.sent_at else None,
        "received_at": cm.received_at.isoformat() if cm.received_at else None,
        "sender_email": cm.sender_email,
        "receiver_email": cm.receiver_email,
        "remarks": None,
        "signal": "GREEN",
        "source": "communication_messages",
        "direction": cm.direction,
        "parsed": {
            "status": cm.parsed_status,
            "qty": float(cm.parsed_qty) if cm.parsed_qty is not None else None,
            "date": cm.parsed_date.isoformat() if cm.parsed_date else None,
        },
        "error_message": cm.error_message,
        "table_format": "SUPPLIER_REPLY" if reply_rows else None,
        "table_rows": reply_rows,
        "unread": unread if cm.direction == "INCOMING" else None,
        "important": flags[0],
        "pinned": flags[1],
    }


@router.get("/other-mails")
def list_other_mails(
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
    viewer: ViewerDep = None,
) -> list[dict[str, Any]]:
    """Non-PO supplier mails grouped into subject-threads for the "Other Mails" list.

    Only groups that contain at least one INCOMING mail surface (so a pure
    outbound message never appears on its own).
    """
    rows = _scoped_non_po(db, staff, supplier_id, supplier_name)
    uid = _uid(viewer)
    states = reads.own_states(db, uid, [m.id for m in rows if m.direction == "INCOMING"])
    groups: dict[str, list[CommunicationMessage]] = {}
    for m in rows:
        groups.setdefault(msg_service.normalize_subject(m.subject), []).append(m)

    result: list[dict[str, Any]] = []
    for key, msgs in groups.items():
        incoming = [m for m in msgs if m.direction == "INCOMING"]
        if not incoming:
            continue
        latest = max(msgs, key=lambda m: m.created_at)
        latest_in = max(incoming, key=lambda m: m.created_at)
        result.append(
            {
                "thread_key": key,
                "subject": latest_in.subject or "(no subject)",
                "supplier_id": supplier_id or latest_in.supplier_id,
                "supplier_name": supplier_name or latest_in.supplier_name,
                "sender_email": latest_in.sender_email,
                "message_count": len(msgs),
                "unread_inbound": sum(
                    1 for m in incoming
                    if reads.is_unread(states, m.id, m.read_at, m.read_tracked, uid)
                ),
                "last_activity_at": latest.created_at.isoformat() if latest.created_at else None,
            }
        )
    # Most recent activity first. Never by read state: reading a mail must
    # not move its thread.
    result.sort(key=lambda r: r["last_activity_at"] or "", reverse=True)
    return result


def _scoped_non_po(
    db: Session,
    staff: Optional[StaffScope],
    supplier_id: Optional[int],
    supplier_name: Optional[str],
) -> list[CommunicationMessage]:
    """Non-PO messages the caller may see: all of an in-scope supplier's, else
    only those routed to the caller (assigned_user_ids)."""
    rows = _non_po_messages(db, supplier_id, supplier_name)
    if staff is None:
        return rows
    if staff.allows_supplier(_resolve_supplier_name(db, supplier_id, supplier_name), supplier_id):
        return rows
    return [m for m in rows if staff.user_id in (m.assigned_user_ids or [])]


def _non_po_thread(
    db: Session,
    supplier_id: Optional[int],
    supplier_name: Optional[str],
    non_po_subject: str,
    staff: Optional[StaffScope] = None,
    user_id: Optional[int] = None,
) -> dict[str, Any]:
    key = msg_service.normalize_subject(non_po_subject)
    msgs = [m for m in _scoped_non_po(db, staff, supplier_id, supplier_name)
            if msg_service.normalize_subject(m.subject) == key]
    if staff is not None and not msgs:
        raise HTTPException(404, _NOT_FOUND)
    first_in = next((m for m in msgs if m.direction == "INCOMING"), msgs[0] if msgs else None)
    states = reads.own_states(db, user_id, [m.id for m in msgs if m.direction == "INCOMING"])
    flag_map = reads.own_flags(db, user_id, [m.id for m in msgs])
    s_id = supplier_id or (first_in.supplier_id if first_in else None)
    return {
        "thread_id": f"OTHER-{s_id or 0}-{key}",
        "supplier_id": s_id,
        "supplier_name": supplier_name or (first_in.supplier_name if first_in else None),
        "procurement_record_id": None,
        "supplier_po_no": None,
        "non_po_subject": key,
        "signal": "GREEN",
        "risk_level": "LOW",
        "messages": [
            _non_po_message_dict(
                m,
                reads.is_unread(states, m.id, m.read_at, m.read_tracked, user_id),
                flag_map.get(m.id, (False, False)),
            )
            for m in msgs
        ],
    }


def _latest_incoming_message_uid(
    db: Session,
    *,
    supplier_po_no: Optional[str] = None,
    procurement_record_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
) -> Optional[str]:
    """The Message-ID of the most recent inbound mail in a thread, for reply
    threading (In-Reply-To). None when there's nothing to reply to (→ new email)."""
    base = select(CommunicationMessage).where(
        CommunicationMessage.direction == "INCOMING",
        CommunicationMessage.message_uid.isnot(None),
    )
    if non_po_subject is not None and not supplier_po_no and procurement_record_id is None:
        clause = _non_po_supplier_clause(supplier_id, supplier_name)
        if clause is None:
            return None
        key = msg_service.normalize_subject(non_po_subject)
        rows = db.scalars(
            base.where(CommunicationMessage.supplier_po_no.is_(None), clause)
            .order_by(CommunicationMessage.created_at.desc())
        ).all()
        for m in rows:
            if msg_service.normalize_subject(m.subject) == key:
                return m.message_uid
        return None

    anchor_rec = (
        db.get(ProcurementRecord, procurement_record_id)
        if procurement_record_id is not None
        else None
    )
    if anchor_rec is not None and anchor_rec.supplier_po_no:
        # Reply onto the latest inbound of the whole vendor-PO thread — the
        # document can span several recycled counters.
        group = po_followup_service.vendor_ref_group_for_record(db, anchor_rec)
        row = db.scalar(
            base.where(
                _msg_group_clause(
                    sorted({r.supplier_po_no for r in group if r.supplier_po_no}),
                    [r.id for r in group],
                    supplier_name or anchor_rec.supplier_name,
                    supplier_id,
                )
            )
            .order_by(CommunicationMessage.created_at.desc())
            .limit(1)
        )
        return row.message_uid if row else None

    conds = []
    if supplier_po_no:
        conds.append(_msg_po_clause(supplier_po_no, supplier_name, supplier_id))
    if procurement_record_id is not None:
        conds.append(CommunicationMessage.procurement_record_id == procurement_record_id)
    if not conds:
        return None
    row = db.scalar(
        base.where(or_(*conds)).order_by(CommunicationMessage.created_at.desc()).limit(1)
    )
    return row.message_uid if row else None


# ─────────────────────────────────────────────────────────────────────────────
# 5. Tasks (grouped by status)
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/tasks")
def get_hub_tasks(
    supplier_id: Optional[int] = None,
    procurement_record_id: Optional[int] = None,
    supplier_po_no: Optional[str] = None,
    db: Session = Depends(get_db),
    viewer: User = Depends(get_current_staff),
) -> dict[str, list[dict[str, Any]]]:
    """Return communication tasks for the given context, grouped by status.
    Only tasks `viewer` may see (admins: all; others: open + involved)."""
    stmt = task_vis.scope_stmt(select(CommunicationTask), viewer)
    if supplier_id is not None:
        stmt = stmt.where(CommunicationTask.supplier_id == supplier_id)
    if procurement_record_id is not None:
        stmt = stmt.where(CommunicationTask.procurement_record_id == procurement_record_id)
    if supplier_po_no:
        stmt = stmt.where(CommunicationTask.supplier_po_no == supplier_po_no)

    all_tasks = task_vis.filter_visible(
        db.scalars(stmt.order_by(CommunicationTask.created_at.desc())).all(), viewer
    )
    return group_tasks(all_tasks)


def group_tasks(all_tasks: list[CommunicationTask]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {
        "todo": [],
        "waiting_supplier": [],
        "in_progress": [],
        "done": [],
    }
    for t in all_tasks:
        entry = _task_dict(t)
        s = (t.status or "TODO").upper()
        if s == "TODO":
            grouped["todo"].append(entry)
        elif s == "WAITING_SUPPLIER":
            grouped["waiting_supplier"].append(entry)
        elif s == "IN_PROGRESS":
            grouped["in_progress"].append(entry)
        else:
            grouped["done"].append(entry)
    return grouped


def _task_dict(t: CommunicationTask) -> dict[str, Any]:
    return {
        "id": t.id,
        "title": t.title,
        "description": t.description,
        "supplier_id": t.supplier_id,
        "supplier_name": t.supplier_name,
        "supplier_po_no": t.supplier_po_no,
        "procurement_record_id": t.procurement_record_id,
        "linked_mail_id": t.linked_mail_id,
        "source_message_id": t.source_message_id,
        "task_source": t.task_source,
        "assigned_to": t.assigned_to,
        "assigned_to_user_id": t.assigned_to_user_id,
        "assigned_by": t.assigned_by,
        "assigned_by_user_id": t.assigned_by_user_id,
        "created_by_user_id": t.created_by_user_id,
        "watchers": t.watchers or [],
        "priority": t.priority,
        "status": t.status,
        "signal": t.signal,
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "reminder_at": t.reminder_at.isoformat() if t.reminder_at else None,
        "closed_at": t.closed_at.isoformat() if t.closed_at else None,
        "comments_count": t.comments_count,
        "attachment_count": t.attachment_count,
        "created_at": t.created_at.isoformat(),
        "updated_at": t.updated_at.isoformat(),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 6. Create task
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/tasks", status_code=201)
def create_hub_task(
    payload: CommunicationTaskCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_staff),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Create a task from the hub (e.g. "Assign task from this mail").

    Delegates to the shared Task Manager create so the creator / assigner are
    stamped (task visibility), the activity log is written, the source mail
    (`source_message_id`) is linked, and the involved people are notified
    after the response."""
    from . import communication as comm

    row = comm.create_task(payload=payload, db=db, actor=actor, background_tasks=background_tasks)
    return _task_dict(row)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Update task
# ─────────────────────────────────────────────────────────────────────────────
@router.patch("/tasks/{task_id}")
def update_hub_task(
    task_id: int,
    payload: CommunicationTaskUpdate,
    db: Session = Depends(get_db),
    viewer: User = Depends(get_current_staff),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Update a task from the hub (e.g. close/reopen). Delegates to the shared
    Task Manager update: visibility check, DONE/closed_at rules, activity log
    and involved-people notifications stay identical on every surface."""
    from . import communication as comm

    row = comm.update_task(
        task_id=task_id, payload=payload, db=db, actor=viewer, background_tasks=background_tasks
    )
    return _task_dict(row)


# ─────────────────────────────────────────────────────────────────────────────
# 8. AI Reply (uses existing follow-up engine; does NOT save a new draft)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/ai-reply")
def ai_reply(
    procurement_record_id: int = Query(...),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, str]:
    """
    Generate an AI reply body from the existing follow-up engine.
    Returns subject + body for the frontend composer. Does not persist anything.
    """
    rec = db.get(ProcurementRecord, procurement_record_id)
    if not rec or (staff is not None and not _record_visible(db, staff, rec)):
        raise HTTPException(404, "Procurement record not found")

    apply_followup_logic(rec)
    rule = get_followup_rule(rec)
    template = pick_template(db, rec)
    ctx = build_context(rec)

    _TYPE_LABELS: dict[str, str] = {
        "GREEN_PO_RELEASE": "PO Acknowledgement",
        "YELLOW_REMINDER": "Reminder",
        "RED_DAY1": "Urgent Follow-up",
        "RED_DAY2": "Strong Follow-up",
        "AI_REQUIRED": "AI Follow-up",
        "BLACK_ESCALATION": "Critical Escalation",
        "GENERAL_FOLLOWUP": "Follow-up",
    }
    label = _TYPE_LABELS.get(rule.mail_type, "Follow-up")
    subject = (
        f"{label} | PO No. {_po_display(rec)} | "
        f"{rec.material_name} | {rec.supplier_name or ''}"
    )

    template_body = (
        render(template.body_template, ctx)
        if template
        else (
            f"Dear {rec.supplier_name or 'Supplier'},\n\n"
            f"{rule.action} is required for PO No. {_po_display(rec)} / {rec.material_name}.\n"
            f"Signal: {rec.signal or '-'}\n"
            f"CRM No.: {rec.crm_no}\n"
            f"Qty: {rec.qty or '-'} {rec.uom or ''}\n"
            f"Shipment Date: {rec.shipment_date or '-'}\n\n"
            "Please share the current dispatch commitment, delay reason if any, "
            "and the earliest recoverable delivery date.\n\n"
            "Regards,\nProcurement"
        )
    )

    # Real AI body when the LLM is enabled — grounded in the record's facts and,
    # when RAG is on, how this supplier replied to past follow-ups. Falls back to
    # the template on any error so the button always returns something usable.
    body = template_body
    source = "template"
    if ai_service.any_enabled():
        try:
            days_late = (datetime.utcnow() - rec.shipment_date).days if rec.shipment_date else None
            materials_summary = (
                f"{rec.material_name} | qty {rec.qty or '-'} {rec.uom or ''} "
                f"| current status {rec.po_status or '-'}"
            )
            ai_body = ai_service.suggest_po_followup(
                supplier_name=rec.supplier_name,
                supplier_po_no=_po_display(rec),
                overall_signal=rec.signal,
                days_late=days_late,
                followup_count=rec.followup_count,
                materials_summary=materials_summary,
                earliest_due_date=rec.shipment_date.isoformat() if rec.shipment_date else None,
                last_supplier_reply=rec.last_supplier_reply,
                precedent=po_followup_mail_service._supplier_precedent(db, rec.supplier_name),
            )
            if ai_body and ai_body.strip():
                body = ai_body.strip()
                source = "ai"
        except Exception:  # noqa: BLE001
            log.exception("hub ai_reply LLM failed; using template")

    return {"subject": subject, "body": body, "mail_type": rule.mail_type, "source": source}


# ─────────────────────────────────────────────────────────────────────────────
# 9. Escalation (triggers existing mail draft pipeline + creates escalation task)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/escalate", dependencies=[Depends(require_manager)])
def escalate(
    procurement_record_id: int = Query(...),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """
    Trigger escalation via existing mail draft logic.
    Saves a BLACK_ESCALATION DRAFT to mail_history and creates a P0 communication task.
    Does not modify procurement_records signal or any other pipeline state.
    """
    rec = db.get(ProcurementRecord, procurement_record_id)
    if not rec or (staff is not None and not _record_visible(db, staff, rec)):
        raise HTTPException(404, "Procurement record not found")

    from ..services.mail_template_service import find_supplier_email as _find_email

    supplier = None
    if rec.supplier_name:
        supplier = db.scalar(
            select(SupplierMaster).where(SupplierMaster.supplier_name == rec.supplier_name)
        )
    mapping = _find_email(db, rec.supplier_name)

    # Ensure role accounts exist BEFORE any DB write so ensure_role_accounts's
    # internal commit doesn't prematurely commit a half-built escalation.
    _roles = seed_mod.ensure_role_accounts(db)

    subject = (
        f"Critical Escalation | PO No. {_po_display(rec)} | "
        f"{rec.material_name} | {rec.supplier_name or ''}"
    )
    body = (
        f"Dear {rec.supplier_name or 'Supplier'},\n\n"
        f"This is a critical escalation for PO No. {_po_display(rec)} — "
        f"{rec.material_name}.\n"
        "The delay is impacting our production line and requires immediate action.\n\n"
        f"Signal: BLACK\nCRM No.: {rec.crm_no}\n\n"
        "Please respond with an updated delivery commitment within 24 hours.\n\n"
        "Regards,\nProcurement Leadership"
    )

    history = MailHistory(
        procurement_record_id=rec.id,
        supplier_id=supplier.id if supplier else None,
        supplier_name=rec.supplier_name,
        supplier_po_no=rec.supplier_po_no,
        material_name=rec.material_name,
        to_emails=mapping.to_emails if mapping else [],
        cc_emails=mapping.cc_emails if mapping else [],
        bcc_emails=mapping.bcc_emails if mapping else [],
        escalation_emails=mapping.escalation_emails if mapping else [],
        subject=subject,
        body=body,
        mail_type="BLACK_ESCALATION",
        sent_status="READY",
    )
    db.add(history)
    db.flush()
    msg_service.queue_outgoing_message(
        db,
        supplier_id=supplier.id if supplier else None,
        supplier_name=rec.supplier_name,
        procurement_record_id=rec.id,
        supplier_po_no=rec.supplier_po_no,
        subject=subject,
        body=body,
        to_emails=mapping.to_emails if mapping else [],
        cc_emails=mapping.cc_emails if mapping else [],
        bcc_emails=mapping.bcc_emails if mapping else [],
        mail_type="BLACK_ESCALATION",
        mail_history_id=history.id,
        commit=False,
    )
    rec.mail_status = "READY"

    task = CommunicationTask(
        supplier_id=supplier.id if supplier else None,
        supplier_name=rec.supplier_name,
        supplier_po_no=rec.supplier_po_no,
        procurement_record_id=rec.id,
        linked_mail_id=history.id,
        title=f"Escalation: PO #{_po_display(rec)} — {rec.material_name}",
        description="Auto-escalation triggered from Communication Hub.",
        task_source="ESCALATION",
        priority="HIGH",
        status="TODO",
        signal="BLACK",
        assigned_to_user_id=_roles.get("Purchase Head"),
        assigned_to="Purchase Head",
        assigned_by="System",
        watchers=[wid for wid in [_roles.get("Sourcing Head")] if wid],
    )
    db.add(task)

    # Flag every line of this PO as escalated so it floats to the top of the
    # supplier's PO list (and is visible as escalated on both sides).
    po_records = db.scalars(
        select(ProcurementRecord).where(
            ProcurementRecord.supplier_po_no == rec.supplier_po_no,
            ProcurementRecord.supplier_name == rec.supplier_name,
        )
    ).all()
    for r in po_records or [rec]:
        if (r.escalation_level or "NONE").upper() == "NONE":
            r.escalation_level = "ESCALATED"

    db.commit()
    db.refresh(history)
    db.refresh(task)

    return {
        "message": "Escalation triggered",
        "mail_draft_id": history.id,
        "task_id": task.id,
        "subject": subject,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 10. Direct Send Mail (queues a draft + triggers SMTP worker immediately)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/send-mail", dependencies=[Depends(require_manager)])
def send_mail_now(
    mail_history_id: int = Query(..., description="MailHistory row to send"),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Queue the given mail draft and invoke the SMTP send worker immediately.

    Safe to call repeatedly: if a READY OUTGOING message already exists for
    this mail_history_id, no new queue row is created.
    """
    history = db.get(MailHistory, mail_history_id)
    if history is None or (
        staff is not None
        and not staff.allows_pair(history.supplier_name, history.supplier_po_no)
        and not _record_visible(
            db, staff,
            db.get(ProcurementRecord, history.procurement_record_id)
            if history.procurement_record_id else None,
        )
    ):
        raise HTTPException(404, "MailHistory not found")

    # Ensure an OUTGOING message exists for this mail history. Match across both
    # READY and SENT so a mail that already went out is never re-queued/re-sent.
    matched_existing = None
    for row in db.scalars(
        select(CommunicationMessage).where(
            CommunicationMessage.direction == "OUTGOING",
            CommunicationMessage.status.in_(["READY", "SENT"]),
        )
    ).all():
        payload = row.raw_payload if isinstance(row.raw_payload, dict) else {}
        if payload.get("mail_history_id") == mail_history_id:
            matched_existing = row
            break

    if matched_existing is None:
        msg_service.queue_outgoing_message(
            db,
            supplier_id=history.supplier_id,
            supplier_name=history.supplier_name,
            procurement_record_id=history.procurement_record_id,
            supplier_po_no=history.supplier_po_no,
            subject=history.subject,
            body=history.body,
            to_emails=history.to_emails or [],
            cc_emails=history.cc_emails or [],
            bcc_emails=history.bcc_emails or [],
            mail_type=history.mail_type,
            mail_history_id=history.id,
            commit=True,
        )
        if history.sent_status not in {"SENT", "READY"}:
            history.sent_status = "READY"
            db.commit()

    from ..workers import mail_send_worker

    result = mail_send_worker.send_ready_messages(limit=5)
    return {
        "mail_history_id": mail_history_id,
        "send_result": result,
    }


class HubReplyIn(BaseModel):
    procurement_record_id: int | None = None
    supplier_po_no: str | None = None
    supplier_id: int | None = None
    supplier_name: str | None = None
    subject: str | None = None
    # Set when replying on a non-PO "Other Mails" thread (the conversation key).
    non_po_subject: str | None = None
    body: str
    # True → also email the supplier (and show in their portal); False → portal-only.
    send_email: bool = True
    # Uploaded file ids to attach — they ride along in the portal thread, and go
    # out as real email attachments when send_email is on.
    attachment_ids: list[int] = []


def _assert_reply_scope(db: Session, staff: Optional[StaffScope], payload: HubReplyIn) -> None:
    """A reply targets a PO thread, a non-PO supplier thread, or a supplier."""
    if staff is None:
        return
    if payload.procurement_record_id is not None or payload.supplier_po_no:
        _assert_po_scope(
            db, staff, procurement_record_id=payload.procurement_record_id,
            supplier_po_no=payload.supplier_po_no, supplier_name=payload.supplier_name,
            supplier_id=payload.supplier_id,
        )
    elif payload.non_po_subject is not None:
        if not _scoped_non_po(db, staff, payload.supplier_id, payload.supplier_name):
            raise HTTPException(404, _NOT_FOUND)
    elif payload.supplier_id is not None or payload.supplier_name:
        _assert_supplier_scope(db, staff, payload.supplier_id, payload.supplier_name)


@router.post("/reply-outlook", dependencies=[Depends(require_manager)])
def reply_outlook(
    payload: HubReplyIn,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """'Send by Outlook': record the reply (MAILTO_OPENED — it still shows in
    the supplier's portal thread and this Hub) and hand back the resolved
    to/cc/subject/body so the browser can open the user's own Outlook with a
    prefilled compose. The user presses Send in Outlook themselves."""
    body = (payload.body or "").strip()
    if not body:
        raise HTTPException(422, "Message body is required")
    _assert_reply_scope(db, staff, payload)

    rec = (
        db.get(ProcurementRecord, payload.procurement_record_id)
        if payload.procurement_record_id
        else None
    )
    supplier_po_no = payload.supplier_po_no or (rec.supplier_po_no if rec else None)
    supplier_name = payload.supplier_name or (rec.supplier_name if rec else None)
    supplier_id = payload.supplier_id
    if supplier_id is None and supplier_name:
        supplier_id = msg_service.resolve_supplier_id_by_name(db, supplier_name)

    to_emails: list[str] = []
    cc_emails: list[str] = []
    if supplier_id is not None:
        mapping = db.scalar(
            select(SupplierEmail).where(
                SupplierEmail.supplier_id == supplier_id,
                SupplierEmail.is_active.is_(True),
            )
        )
        if mapping:
            to_emails = [e for e in (mapping.to_emails or []) if e]
            cc_emails = [e for e in (mapping.cc_emails or []) if e]

    if payload.subject and payload.subject.strip():
        subject = payload.subject.strip()
    elif supplier_po_no:
        subject = f"Re: PO {(rec.po_short_ref if rec else None) or supplier_po_no}"
    elif payload.non_po_subject:
        subject = msg_service.reply_subject(payload.non_po_subject)
    else:
        subject = "Message from Procurement"

    msg = msg_service.create_message(
        db,
        direction="OUTGOING",
        status="MAILTO_OPENED",
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        procurement_record_id=rec.id if rec else None,
        supplier_po_no=supplier_po_no,
        subject=subject,
        body=body,
        to_emails=to_emails,
        cc_emails=cc_emails,
        mail_type="HUB_REPLY_OUTLOOK",
        sent_at=datetime.utcnow(),
        commit=True,
    )
    attachment_service.bind(db, msg.id, payload.attachment_ids)
    return {
        "ok": True,
        "message_id": msg.id,
        "to": to_emails,
        "cc": cc_emails,
        "subject": subject,
        "body": body,
        "no_email_on_file": not to_emails,
    }


@router.post("/reply", dependencies=[Depends(require_manager)])
def reply_now(
    payload: HubReplyIn,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Staff reply on a PO thread. Always lands in the supplier's portal thread;
    `send_email` additionally delivers it over SMTP. Both appear here in the Hub.
    """
    body = (payload.body or "").strip()
    if not body:
        raise HTTPException(422, "Message body is required")
    _assert_reply_scope(db, staff, payload)

    rec = (
        db.get(ProcurementRecord, payload.procurement_record_id)
        if payload.procurement_record_id
        else None
    )
    supplier_po_no = payload.supplier_po_no or (rec.supplier_po_no if rec else None)
    supplier_name = payload.supplier_name or (rec.supplier_name if rec else None)
    supplier_id = payload.supplier_id
    if supplier_id is None and supplier_name:
        supplier_id = msg_service.resolve_supplier_id_by_name(db, supplier_name)

    to_emails: list[str] = []
    cc_emails: list[str] = []
    if supplier_id is not None:
        mapping = db.scalar(
            select(SupplierEmail).where(
                SupplierEmail.supplier_id == supplier_id,
                SupplierEmail.is_active.is_(True),
            )
        )
        if mapping:
            to_emails = [e for e in (mapping.to_emails or []) if e]
            cc_emails = [e for e in (mapping.cc_emails or []) if e]

    # Supplier-facing PO number for subject/notification text; the internal
    # counter stays the linkage key on the stored message.
    po_display = (rec.po_short_ref if rec else None) or supplier_po_no
    if payload.subject and payload.subject.strip():
        subject = payload.subject.strip()
    elif supplier_po_no:
        subject = f"Re: PO {po_display}"
    elif payload.non_po_subject:
        subject = msg_service.reply_subject(payload.non_po_subject)
    else:
        subject = "Message from Procurement"

    # Thread the reply under the conversation it answers (In-Reply-To). A reply on
    # a PO thread points at the latest supplier mail for that PO; a reply on an
    # "Other Mails" thread points at the latest mail in that subject group.
    in_reply_to = _latest_incoming_message_uid(
        db,
        supplier_po_no=supplier_po_no,
        procurement_record_id=rec.id if rec else None,
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        non_po_subject=payload.non_po_subject,
    )

    want_email = bool(payload.send_email and to_emails)

    if want_email:
        msg = msg_service.queue_outgoing_message(
            db,
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            procurement_record_id=rec.id if rec else None,
            supplier_po_no=supplier_po_no,
            subject=subject,
            body=body,
            to_emails=to_emails,
            cc_emails=cc_emails,
            mail_type="HUB_REPLY",
            in_reply_to=in_reply_to,
            commit=True,
        )
        # Bind BEFORE the immediate send so the files go out on the email itself.
        attachment_service.bind(db, msg.id, payload.attachment_ids)
        from ..workers import mail_send_worker

        send_result = mail_send_worker.send_message_now(db, msg.id)
        sent = bool(send_result.get("sent"))
    else:
        # Portal-only: store as already-delivered with a status the SMTP send
        # worker ignores (it only picks READY), so the supplier sees it in their
        # portal thread but no email is sent.
        msg = msg_service.create_message(
            db,
            direction="OUTGOING",
            status="SENT_MANUALLY",
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            procurement_record_id=rec.id if rec else None,
            supplier_po_no=supplier_po_no,
            subject=subject,
            body=body,
            to_emails=to_emails,
            cc_emails=cc_emails,
            mail_type="HUB_PORTAL_MESSAGE",
            in_reply_to=in_reply_to,
            sent_at=datetime.utcnow(),
            commit=True,
        )
        attachment_service.bind(db, msg.id, payload.attachment_ids)
        sent = False

    notif.safe(
        notif.notify_supplier, db, supplier_id,
        type="STAFF_REPLY",
        title="New message from your buyer",
        body=f"PO {po_display}: {body[:140]}" if supplier_po_no else body[:140],
        link="/portal/pos",
        supplier_id=supplier_id,
        supplier_po_no=supplier_po_no,
        procurement_record_id=rec.id if rec else None,
    )

    return {
        "ok": True,
        "message_id": msg.id,
        "channel": "email" if want_email else "portal",
        "sent": sent,
        "emailed_to": to_emails if want_email else [],
        "no_email_on_file": bool(payload.send_email and not to_emails),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 10b. Compose — a standalone mail to arbitrary supplier/customer recipients
# ─────────────────────────────────────────────────────────────────────────────
class HubComposeIn(BaseModel):
    audience: str = "supplier"  # "supplier" | "customer" — drives the UI only
    to_emails: list[str] = []
    cc_emails: list[str] = []
    bcc_emails: list[str] = []
    subject: str
    body: str
    # Optional PO / customer threading context.
    supplier_name: str | None = None
    supplier_po_no: str | None = None
    procurement_record_id: int | None = None
    customer_mail_id: int | None = None
    send: bool = True  # True → SMTP send now; False → save as DRAFT


@router.post("/compose", dependencies=[Depends(require_writer)])
def compose_now(
    payload: HubComposeIn,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Compose and (optionally) send a standalone mail via the mail engine.

    Unlike /reply this is not tied to an existing thread — recipients are chosen
    freely. It is logged as an OUTGOING CommunicationMessage (so it appears in the
    hub) and delivered over SMTP when `send` is true; otherwise it is a DRAFT.
    Free recipients stay open to any writer; a PO / customer-mail thread
    context must be in the caller's scope.
    """
    if staff is not None:
        if payload.procurement_record_id is not None or payload.supplier_po_no:
            _assert_po_scope(
                db, staff, procurement_record_id=payload.procurement_record_id,
                supplier_po_no=payload.supplier_po_no, supplier_name=payload.supplier_name,
            )
        if payload.customer_mail_id is not None and not _customer_mail_visible(
            db, staff, payload.customer_mail_id
        ):
            raise HTTPException(404, _NOT_FOUND)
    return compose_service.compose_and_send(
        db,
        to_emails=payload.to_emails,
        cc_emails=payload.cc_emails,
        bcc_emails=payload.bcc_emails,
        subject=payload.subject,
        body=payload.body,
        supplier_name=payload.supplier_name,
        supplier_po_no=payload.supplier_po_no,
        procurement_record_id=payload.procurement_record_id,
        customer_mail_id=payload.customer_mail_id,
        send=payload.send,
    )


class HubComposeDraftIn(BaseModel):
    audience: str = "supplier"
    instruction: str = ""
    subject: str | None = None
    supplier_name: str | None = None
    supplier_po_no: str | None = None
    recipient_name: str | None = None


@router.post("/compose/draft", dependencies=[Depends(require_writer)])
def compose_draft(payload: HubComposeDraftIn) -> dict[str, Any]:
    """HI assist for the compose page — draft a professional email body from a
    short instruction. Falls back to a deterministic template if AI is off/busy."""
    return compose_service.draft_body(
        audience=payload.audience,
        instruction=payload.instruction,
        subject=payload.subject,
        supplier_name=payload.supplier_name,
        supplier_po_no=payload.supplier_po_no,
        recipient_name=payload.recipient_name,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 11. Outbound draft approvals (e.g. auto-reply acknowledgements awaiting review)
# ─────────────────────────────────────────────────────────────────────────────
def _draft_dict(m: CommunicationMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "subject": m.subject,
        "body": m.body,
        "mail_type": m.mail_type,
        "status": m.status,
        "supplier_name": m.supplier_name,
        "supplier_po_no": m.supplier_po_no,
        "customer_mail_id": m.customer_mail_id,
        "to_emails": m.to_emails or ([m.receiver_email] if m.receiver_email else []),
        "receiver_email": m.receiver_email,
        "in_reply_to": m.in_reply_to,
        "created_at": m.created_at.isoformat(),
    }


@router.get("/drafts")
def list_outbox_drafts(
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> list[dict[str, Any]]:
    """Outbound messages awaiting human approval (DRAFT, not yet queued to send)."""
    rows = db.scalars(
        select(CommunicationMessage)
        .where(
            CommunicationMessage.direction == "OUTGOING",
            CommunicationMessage.status == "DRAFT",
        )
        .order_by(CommunicationMessage.created_at.desc())
    ).all()
    return [_draft_dict(m) for m in rows if _message_visible(db, staff, m)]


@router.post("/messages/{message_id}/approve", dependencies=[Depends(require_manager)])
def approve_message(
    message_id: int,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Approve a DRAFT outbound message → READY, so the SMTP worker sends it."""
    msg = db.get(CommunicationMessage, message_id)
    if msg is None or not _message_visible(db, staff, msg):
        raise HTTPException(404, "Message not found")
    if msg.direction != "OUTGOING" or msg.status != "DRAFT":
        raise HTTPException(409, "Only OUTGOING DRAFT messages can be approved")
    msg.status = "READY"
    db.commit()
    return {"ok": True, "message_id": msg.id, "status": msg.status}


@router.post("/messages/{message_id}/discard", dependencies=[Depends(require_manager)])
def discard_message(
    message_id: int,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Discard a DRAFT outbound message (it will never be sent)."""
    msg = db.get(CommunicationMessage, message_id)
    if msg is None or not _message_visible(db, staff, msg):
        raise HTTPException(404, "Message not found")
    if msg.direction != "OUTGOING" or msg.status != "DRAFT":
        raise HTTPException(409, "Only OUTGOING DRAFT messages can be discarded")
    db.delete(msg)
    db.commit()
    return {"ok": True, "discarded_id": message_id}


# ─────────────────────────────────────────────────────────────────────────────
# 12. HI Agent (/hi) — propose-only assistant on the current thread
# ─────────────────────────────────────────────────────────────────────────────
class HubAgentIn(BaseModel):
    message: str
    supplier_id: int | None = None
    procurement_record_id: int | None = None
    supplier_po_no: str | None = None
    # Customer-inbox thread: when set, /hi runs on a CustomerMail conversation.
    customer_mail_id: int | None = None


class HubAgentConfirmIn(BaseModel):
    action_type: str  # "draft" | "subscription"
    id: int


class HubAgentDismissIn(BaseModel):
    chat_message_id: int
    action_type: str  # "draft" | "subscription"
    id: int


def _notify_agent_recipient(db: Session, msg: CommunicationMessage) -> bool:
    """Create an in-app notification for the recipient of a confirmed HI-agent send.

    Resolves an internal teammate by their email first (so @teammate sends show up
    in the app bell); falls back to the supplier audience for supplier-bound mail.
    Best-effort — never raises."""
    emails: list[str] = [e for e in (msg.to_emails or []) if e]
    if msg.receiver_email and msg.receiver_email not in emails:
        emails.append(msg.receiver_email)
    body = (msg.subject or msg.body or "New message")[:140]

    for e in emails:
        user = user_service.get_by_email(db, e)
        if user is not None and user.supplier_id is None:
            notif.safe(
                notif.notify_users, db, [user.id],
                type="HI_MESSAGE",
                title=msg.subject or "New message from the HI agent",
                body=body,
                link="/mail-history",
                supplier_po_no=msg.supplier_po_no,
                procurement_record_id=msg.procurement_record_id,
            )
            return True
    if msg.supplier_id:
        notif.safe(
            notif.notify_supplier, db, msg.supplier_id,
            type="HI_MESSAGE",
            title="New message from your buyer",
            body=body,
            link="/portal/pos",
            supplier_id=msg.supplier_id,
            supplier_po_no=msg.supplier_po_no,
            procurement_record_id=msg.procurement_record_id,
        )
        return True
    return False


def _confirm_action(
    db: Session, *, action_type: str, action_id: int, staff: Optional[StaffScope] = None
) -> dict[str, Any]:
    """Promote a pending HI-agent action. Drafts → READY + send now; subs → ACTIVE."""
    if action_type == "draft":
        msg = db.get(CommunicationMessage, action_id)
        if msg is None:
            return {"ok": False, "error": "Draft not found"}
        if not _message_visible(db, staff, msg):
            raise HTTPException(404, "Draft not found")
        if msg.direction != "OUTGOING" or msg.status != "DRAFT":
            return {"ok": False, "error": "Only an OUTGOING DRAFT can be confirmed"}
        msg.status = "READY"
        db.commit()
        from ..workers import mail_send_worker

        result = mail_send_worker.send_message_now(db, msg.id)
        db.refresh(msg)
        notified = _notify_agent_recipient(db, msg)
        return {"ok": True, "action": "draft", "message_id": msg.id,
                "status": msg.status, "sent": bool(result.get("sent")),
                "notified": notified}
    if action_type == "subscription":
        sub = agent_subs.confirm(db, action_id, now=datetime.utcnow())
        if sub is None:
            return {"ok": False, "error": "Subscription not found or not pending"}
        return {"ok": True, "action": "subscription", "subscription_id": sub.id,
                "status": sub.status}
    return {"ok": False, "error": f"Unknown action_type: {action_type}"}


@router.get("/agent/history")
def get_agent_history(
    procurement_record_id: int = Query(...),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Return the durable HI transcript for one PO-ID thread."""
    rec = db.get(ProcurementRecord, procurement_record_id)
    if rec is None or (staff is not None and not _record_visible(db, staff, rec)):
        raise HTTPException(404, "Purchase order not found")
    return agent_history.history(db, procurement_record_id)


@router.post("/agent")
def run_agent(
    payload: HubAgentIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Run the /hi agent on the current thread. Returns a reply + pending actions
    (drafts/subscriptions awaiting confirmation). Never sends anything itself."""
    if not (payload.message or "").strip():
        raise HTTPException(422, "message is required")
    if staff is not None and payload.customer_mail_id is None:
        if payload.procurement_record_id is not None or payload.supplier_po_no:
            _assert_po_scope(
                db, staff, procurement_record_id=payload.procurement_record_id,
                supplier_po_no=payload.supplier_po_no, supplier_id=payload.supplier_id,
            )
        elif payload.supplier_id is not None:
            _assert_supplier_scope(db, staff, payload.supplier_id, None)
    customer_email = None
    customer_name = None
    if payload.customer_mail_id is not None:
        cmail = db.get(CustomerMail, payload.customer_mail_id)
        if cmail is None or (
            staff is not None and not _customer_mail_visible(db, staff, cmail.id)
        ):
            raise HTTPException(404, "Customer mail not found")
        customer_email = cmail.from_email
        customer_name = cmail.customer_name or cmail.from_name
    prior_messages: list[dict[str, str]] = []
    if payload.procurement_record_id is not None and payload.customer_mail_id is None:
        if db.get(ProcurementRecord, payload.procurement_record_id) is None:
            raise HTTPException(404, "Purchase order not found")
        prior_messages = agent_history.llm_context(db, payload.procurement_record_id)

    result = hi_agent_service.run(
        db, user=user, message=payload.message,
        supplier_id=payload.supplier_id,
        procurement_record_id=payload.procurement_record_id,
        supplier_po_no=payload.supplier_po_no,
        customer_mail_id=payload.customer_mail_id,
        customer_email=customer_email,
        customer_name=customer_name,
        history=prior_messages,
    )
    if payload.procurement_record_id is not None and payload.customer_mail_id is None:
        agent_history.append_exchange(
            db,
            procurement_record_id=payload.procurement_record_id,
            user_id=user.id,
            user_text=payload.message.strip(),
            assistant_text=result.get("reply") or "",
            actions=result.get("pending_actions") or [],
        )
        result.update(agent_history.history(db, payload.procurement_record_id))
    return result


@router.post("/agent/confirm")
def confirm_agent_action(
    payload: HubAgentConfirmIn,
    db: Session = Depends(get_db),
    staff: StaffScopeDep = None,
) -> dict[str, Any]:
    """Confirm a pending HI-agent draft (send) or subscription (activate)."""
    out = _confirm_action(
        db, action_type=payload.action_type, action_id=payload.id, staff=staff
    )
    if not out["ok"]:
        raise HTTPException(409, out.get("error") or "Could not confirm action")
    return out


@router.post("/agent/history/dismiss")
def dismiss_agent_action(
    payload: HubAgentDismissIn,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Hide a pending action from its persisted assistant message."""
    if payload.action_type not in {"draft", "subscription"}:
        raise HTTPException(422, "Unknown action type")
    row = agent_history.dismiss_action(
        db,
        chat_message_id=payload.chat_message_id,
        action_type=payload.action_type,
        action_id=payload.id,
    )
    if row is None:
        raise HTTPException(404, "Chat message not found")
    return {"ok": True}
