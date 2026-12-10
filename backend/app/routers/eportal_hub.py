"""Employee-scoped Communication Hub.

Mirrors the staff Communication Hub (`/api/communication-hub/*`) endpoint-for-
endpoint and RESPONSE-SHAPE-for-shape, but every payload is scoped to the POs the
logged-in employee owns. The employee portal frontend can therefore reuse the
admin hub components/types verbatim against this base URL.

Scoping rule (security boundary):
  * employee account = User with emp_code set, supplier_id NULL (get_current_employee)
  * a PO is in scope  ⇔ ∃ ProcurementRecord with that supplier_po_no AND
    owner_emp_code == user.emp_code
  * a supplier is in scope ⇔ it has ≥1 in-scope PO
  * any thread / task / message / commitment / mail the employee reads or mutates
    MUST belong to an in-scope PO, else → 404 (never leak existence).

Wherever possible this delegates to the existing admin hub functions and the
shared task logic in `routers.communication`, then filters/guards by scope — the
big query bodies are NOT duplicated.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.orm import Session

from ..core.deps import get_current_employee
from ..database import get_db
from ..models.communication_message import CommunicationMessage
from ..models.hi_agent_chat_message import HiAgentChatMessage
from ..models.communication_task import CommunicationTask
from ..models.mail_history import MailHistory
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.user import User
from ..schemas.communication_task import (
    CommunicationTaskCreate,
    CommunicationTaskUpdate,
)
from ..services import compose_service
from ..services import po_followup_service
from ..services import hub_cache
from ..services.po_open_lines import open_line_clause, open_lines
from ..services.po_visibility import supplier_visible_clause
from ..services import task_assignment_service as assign
from ..services import task_visibility as task_vis
from . import communication as comm  # shared task logic (one source of truth)
from . import communication_hub as hub  # reuse admin aggregation + actions

router = APIRouter(prefix="/api/eportal/hub", tags=["employee-portal-hub"])


# ─────────────────────────────────────────────────────────────────────────────
# Scope helpers (the security boundary)
# ─────────────────────────────────────────────────────────────────────────────
def _owned_supplier_names(db: Session, emp_code: Optional[str]) -> set[str]:
    """Uppercased supplier names that have ≥1 in-scope PO."""
    if not emp_code:
        return set()
    rows = db.scalars(
        select(ProcurementRecord.supplier_name)
        .where(
            ProcurementRecord.owner_emp_code == emp_code,
            ProcurementRecord.supplier_name.isnot(None),
        )
        .distinct()
    ).all()
    return {n.strip().upper() for n in rows if n and n.strip()}


def _emp_records(db: Session, emp_code: Optional[str]) -> list[ProcurementRecord]:
    if not emp_code:
        return []
    return list(
        db.scalars(
            select(ProcurementRecord).where(
                ProcurementRecord.owner_emp_code == emp_code
            )
        ).all()
    )


def _owned_po_pairs(db: Session, emp_code: Optional[str]) -> set[tuple[str, str]]:
    """(UPPER(supplier_name), supplier_po_no) pairs the employee owns.

    The CRM PoNo counter is recycled across suppliers, so a bare counter is NOT
    an identity — scope filters must always pair it with the supplier."""
    if not emp_code:
        return set()
    rows = db.execute(
        select(ProcurementRecord.supplier_name, ProcurementRecord.supplier_po_no)
        .where(
            ProcurementRecord.owner_emp_code == emp_code,
            ProcurementRecord.supplier_po_no.isnot(None),
            ProcurementRecord.supplier_name.isnot(None),
        )
        .distinct()
    ).all()
    return {(n.strip().upper(), po) for n, po in rows if n and n.strip() and po}


def _pair_clause(name_col, po_col, pairs: set[tuple[str, str]]):
    """SQL clause matching (supplier_name, supplier_po_no) against owned pairs.

    Rows with no supplier_name (legacy tasks etc.) are accepted by bare counter —
    they can't be pair-matched, and dropping them would hide the employee's own
    older data."""
    counters = {po for _, po in pairs}
    return or_(
        tuple_(func.upper(name_col), po_col).in_(sorted(pairs)),
        (name_col.is_(None)) & (po_col.in_(sorted(counters))),
    )


def _po_in_scope(
    db: Session,
    emp_code: Optional[str],
    supplier_po_no: Optional[str],
    supplier_name: Optional[str] = None,
) -> bool:
    if not emp_code or not supplier_po_no:
        return False
    stmt = select(ProcurementRecord.id).where(
        ProcurementRecord.owner_emp_code == emp_code,
        ProcurementRecord.supplier_po_no == supplier_po_no,
    )
    # Pair the recycled counter with the supplier whenever the caller knows it,
    # so owning supplier A's PO 001249 never grants supplier B's PO 001249.
    if supplier_name and supplier_name.strip():
        stmt = stmt.where(
            func.upper(ProcurementRecord.supplier_name)
            == supplier_name.strip().upper()
        )
    return db.scalar(stmt.limit(1)) is not None


def _record_in_scope(
    db: Session, emp_code: Optional[str], procurement_record_id: Optional[int]
) -> Optional[ProcurementRecord]:
    """Return the record iff it (or its PO) is owned by the employee, else None."""
    if not emp_code or procurement_record_id is None:
        return None
    rec = db.get(ProcurementRecord, procurement_record_id)
    if rec is None:
        return None
    # The record itself may be owned, or it shares a PO with an owned record —
    # same supplier only; the counter alone is shared across suppliers.
    if rec.owner_emp_code == emp_code:
        return rec
    if rec.supplier_po_no and _po_in_scope(
        db, emp_code, rec.supplier_po_no, rec.supplier_name
    ):
        return rec
    # A vendor PO document can span several recycled counters; owning any
    # record of the vendor-PO thread grants the thread.
    if rec.supplier_po_no:
        group = po_followup_service.vendor_ref_group_for_record(db, rec)
        if any(r.owner_emp_code == emp_code for r in group):
            return rec
    return None


def _resolve_scoped_po(
    db: Session,
    emp_code: Optional[str],
    *,
    supplier_po_no: Optional[str],
    procurement_record_id: Optional[int],
    supplier_name: Optional[str] = None,
) -> str:
    """Resolve the supplier_po_no for a thread/action request and assert scope.

    Raises 404 (never leaks existence) when the resolved PO is not owned.
    Scope is checked as a (supplier, PO) pair whenever the supplier is known —
    from the record itself or the caller — because PO counters are recycled.
    """
    po_no = supplier_po_no
    name = supplier_name
    if procurement_record_id is not None:
        # Record-anchored requests resolve scope through the record's whole
        # vendor-PO thread (it can span several recycled counters).
        rec = _record_in_scope(db, emp_code, procurement_record_id)
        if rec and rec.supplier_po_no:
            return po_no or rec.supplier_po_no
        raw = db.get(ProcurementRecord, procurement_record_id)
        if raw:
            po_no = po_no or raw.supplier_po_no
            name = name or raw.supplier_name
    if not po_no or not _po_in_scope(db, emp_code, po_no, name):
        raise HTTPException(404, "PO not found for your account")
    return po_no


def _owned_supplier_name(
    db: Session,
    emp_code: Optional[str],
    *,
    supplier_id: Optional[int],
    supplier_name: Optional[str],
) -> Optional[str]:
    """Resolve a supplier name and return it iff the employee owns ≥1 PO with them.

    Used to scope non-PO "Other Mails" (which have no PO of their own). Returns
    None when the supplier can't be resolved or isn't owned, so callers can choose
    [] (list) or 404 (thread/mutate)."""
    name = supplier_name
    if name is None and supplier_id is not None:
        master = db.get(SupplierMaster, supplier_id)
        name = master.supplier_name if master else None
    if not name:
        return None
    return name if name.strip().upper() in _owned_supplier_names(db, emp_code) else None


# ─────────────────────────────────────────────────────────────────────────────
# 1. Dashboard — counts over in-scope POs only
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/dashboard")
def dashboard(
    user: User = Depends(get_current_employee), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Same shape as admin /dashboard, aggregated over the employee's POs only."""
    records = _emp_records(db, user.emp_code)
    owned_pos = {r.supplier_po_no for r in records if r.supplier_po_no}
    # (supplier, PO) pairs — the counter alone is recycled across suppliers, so
    # count queries must never filter by bare supplier_po_no.
    owned_pairs = {
        (r.supplier_name.strip().upper(), r.supplier_po_no)
        for r in records
        if r.supplier_po_no and r.supplier_name and r.supplier_name.strip()
    }
    supplier_names = {
        r.supplier_name.strip().upper()
        for r in records
        if r.supplier_name and r.supplier_name.strip()
    }
    supplier_ids = {
        r.supplier_id for r in records if getattr(r, "supplier_id", None) is not None
    }

    # Mail history scoped to the employee's (supplier, PO) pairs.
    draft_mails = 0
    sent_mails = 0
    if owned_pairs:
        mail_pair = _pair_clause(
            MailHistory.supplier_name, MailHistory.supplier_po_no, owned_pairs
        )
        draft_mails = int(
            db.execute(
                select(func.count(MailHistory.id)).where(
                    mail_pair,
                    MailHistory.sent_status == "DRAFT",
                )
            ).scalar_one()
            or 0
        )
        sent_mails = int(
            db.execute(
                select(func.count(MailHistory.id)).where(
                    mail_pair,
                    MailHistory.sent_status != "DRAFT",
                )
            ).scalar_one()
            or 0
        )

    open_tasks = 0
    critical_escalations = 0
    waiting_supplier = 0
    if owned_pairs:
        task_pair = _pair_clause(
            CommunicationTask.supplier_name, CommunicationTask.supplier_po_no, owned_pairs
        )
        # Only tasks the employee may see (involved + open).
        visible = task_vis.filter_visible(
            db.scalars(task_vis.scope_stmt(select(CommunicationTask), user).where(task_pair)).all(),
            user,
        )
        open_tasks = sum(1 for t in visible if t.status != "DONE")
        critical_escalations = sum(1 for t in visible if t.signal == "BLACK")
        waiting_supplier = sum(1 for t in visible if t.status == "WAITING_SUPPLIER")

    delayed_pos = len(
        {
            r.supplier_po_no
            for r in open_lines(records)  # po_open_lines
            if r.supplier_po_no and (r.signal or "").upper() in ("RED", "BLACK")
        }
    )

    unread_inbound = 0
    if owned_pairs:
        unread_inbound = int(
            db.execute(
                select(func.count(CommunicationMessage.id)).where(
                    CommunicationMessage.direction == "INCOMING",
                    CommunicationMessage.read_at.is_(None),
                    _pair_clause(
                        CommunicationMessage.supplier_name,
                        CommunicationMessage.supplier_po_no,
                        owned_pairs,
                    ),
                )
            ).scalar_one()
            or 0
        )

    return {
        "active_suppliers": len(supplier_names),
        "active_pos": len({r.supplier_po_no for r in open_lines(records) if r.supplier_po_no}),
        "draft_mails": draft_mails,
        "sent_mails": sent_mails,
        "open_tasks": open_tasks,
        "critical_escalations": critical_escalations,
        "delayed_pos": delayed_pos,
        "waiting_supplier": waiting_supplier,
        "unread_inbound": unread_inbound,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 2. Suppliers list — only suppliers with an in-scope PO
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/suppliers")
def list_suppliers(
    user: User = Depends(get_current_employee), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """Employee supplier list (optionally served from the Redis Hub cache)."""
    return hub_cache.cached(
        "emp-suppliers", f"e{user.id}", {"emp": user.emp_code},
        lambda: _list_suppliers_uncached(user, db),
    )


def _list_suppliers_uncached(user: User, db: Session) -> list[dict[str, Any]]:
    """Same shape as admin /suppliers, but only the employee's suppliers and with
    every aggregate (unread, signal, counts) computed over in-scope POs only."""
    owned_names = _owned_supplier_names(db, user.emp_code)
    if not owned_names:
        return []
    # Hide suppliers whose owned POs are all closed / expired and have nothing
    # unread (same rule as the staff hub).
    pairs = _owned_po_pairs(db, user.emp_code)
    live_names, _ids = hub._live_supplier_keys(
        db,
        rec_conds=(ProcurementRecord.owner_emp_code == user.emp_code,),
        msg_conds=(
            _pair_clause(CommunicationMessage.supplier_name, CommunicationMessage.supplier_po_no, pairs),
        ) if pairs else (CommunicationMessage.id.is_(None),),
    )
    owned_names = owned_names & live_names
    if not owned_names:
        return []

    # Map uppercased name → master row (if any) so we can pass the real supplier_id.
    masters = db.scalars(
        select(SupplierMaster).where(SupplierMaster.is_active.is_(True))
    ).all()
    master_by_upper = {m.supplier_name.strip().upper(): m for m in masters}

    # Original-cased name from a record for suppliers without a master row
    # (one query for all, instead of one per supplier).
    no_master = [u for u in owned_names if u not in master_by_upper]
    rec_name: dict[str, str] = {}
    if no_master:
        rec_upper = func.upper(ProcurementRecord.supplier_name)
        for u, nm in db.execute(
            select(rec_upper, ProcurementRecord.supplier_name).where(
                ProcurementRecord.owner_emp_code == user.emp_code, rec_upper.in_(no_master)
            )
        ).all():
            if nm and u not in rec_name:
                rec_name[u] = nm

    entries: list[tuple[Optional[int], str]] = []
    for upper in sorted(owned_names):
        master = master_by_upper.get(upper)
        if master is not None:
            entries.append((master.id, master.supplier_name))
        else:
            entries.append((None, rec_name.get(upper, upper)))
    result = _build_scoped_supplier_entries(db, user.emp_code, entries)

    result.sort(
        key=lambda s: (
            -(1 if s.get("unread_inbound") else 0),
            -hub._SIGNAL_RANK.get(hub._norm_signal(s["highest_signal"]), 1),
            -(1 if s["last_activity_at"] else 0),
        )
    )
    return result


def _build_scoped_supplier_entries(
    db: Session, emp_code: str, entries: list[tuple[Optional[int], str]]
) -> list[dict[str, Any]]:
    """Batched :func:`_build_scoped_supplier_entry`: same rows and rules, but
    each aggregate is one grouped query for all the employee's suppliers
    instead of ~7 queries per supplier."""
    if not entries:
        return []
    uppers = sorted({name.strip().upper() for _sid, name in entries})
    ids = sorted({sid for sid, _name in entries if sid})

    rec_upper = func.upper(ProcurementRecord.supplier_name)
    owned: dict[str, set[str]] = {}
    for u, po in db.execute(
        select(rec_upper, ProcurementRecord.supplier_po_no)
        .where(
            ProcurementRecord.owner_emp_code == emp_code,
            rec_upper.in_(uppers),
            ProcurementRecord.supplier_po_no.isnot(None),
        )
        .distinct()
    ).all():
        if po:
            owned.setdefault(u, set()).add(po)
    all_pos = sorted({po for pos in owned.values() for po in pos})

    po_signals: dict[str, list[str]] = {}
    for u, sig in db.execute(
        select(rec_upper, ProcurementRecord.signal).where(
            ProcurementRecord.owner_emp_code == emp_code,
            rec_upper.in_(uppers),
            open_line_clause(),
            supplier_visible_clause(),
        )
    ).all():
        po_signals.setdefault(u, []).append(hub._norm_signal(sig))

    # Mails / tasks / unread restricted to the employee's (supplier, PO) pairs.
    mail_n: dict[str, int] = {}
    mail_drafts: dict[str, int] = {}
    mail_last: dict[str, Any] = {}
    mail_types: dict[str, set[str]] = {}
    tasks: dict[str, int] = {}
    unread: dict[str, int] = {}
    latest_subject: dict[str, str] = {}
    if all_pos:
        mail_upper = func.upper(MailHistory.supplier_name)
        for u, po, mt, n, drafts, last_at in db.execute(
            select(
                mail_upper,
                MailHistory.supplier_po_no,
                MailHistory.mail_type,
                func.count(MailHistory.id),
                func.count(MailHistory.id).filter(MailHistory.sent_status == "DRAFT"),
                func.max(MailHistory.created_at),
            )
            .where(mail_upper.in_(uppers), MailHistory.supplier_po_no.in_(all_pos))
            .group_by(mail_upper, MailHistory.supplier_po_no, MailHistory.mail_type)
        ).all():
            if po not in owned.get(u, ()):
                continue
            mail_n[u] = mail_n.get(u, 0) + int(n)
            mail_drafts[u] = mail_drafts.get(u, 0) + int(drafts or 0)
            mail_types.setdefault(u, set()).add(mt)
            if last_at is not None and (mail_last.get(u) is None or last_at > mail_last[u]):
                mail_last[u] = last_at
        if mail_last:
            for u, po, subj, at in db.execute(
                select(mail_upper, MailHistory.supplier_po_no, MailHistory.subject, MailHistory.created_at)
                .where(
                    mail_upper.in_(list(mail_last)),
                    MailHistory.supplier_po_no.in_(all_pos),
                    MailHistory.created_at.in_(sorted(set(mail_last.values()))),
                )
            ).all():
                if po in owned.get(u, ()) and at == mail_last.get(u) and u not in latest_subject:
                    latest_subject[u] = subj

        task_upper = func.upper(CommunicationTask.supplier_name)
        for u, po, n in db.execute(
            select(task_upper, CommunicationTask.supplier_po_no, func.count(CommunicationTask.id))
            .where(
                task_upper.in_(uppers),
                CommunicationTask.supplier_po_no.in_(all_pos),
                CommunicationTask.status != "DONE",
            )
            .group_by(task_upper, CommunicationTask.supplier_po_no)
        ).all():
            if po in owned.get(u, ()):
                tasks[u] = tasks.get(u, 0) + int(n)

        msg_upper = func.upper(CommunicationMessage.supplier_name)
        for u, po, n in db.execute(
            select(msg_upper, CommunicationMessage.supplier_po_no, func.count(CommunicationMessage.id))
            .where(
                CommunicationMessage.direction == "INCOMING",
                CommunicationMessage.read_at.is_(None),
                msg_upper.in_(uppers),
                CommunicationMessage.supplier_po_no.in_(all_pos),
            )
            .group_by(msg_upper, CommunicationMessage.supplier_po_no)
        ).all():
            if po in owned.get(u, ()):
                unread[u] = unread.get(u, 0) + int(n)

    msg_upper = func.upper(CommunicationMessage.supplier_name)
    non_po: dict[str, int] = {
        u: int(n)
        for u, n in db.execute(
            select(msg_upper, func.count(CommunicationMessage.id))
            .where(
                CommunicationMessage.direction == "INCOMING",
                CommunicationMessage.supplier_po_no.is_(None),
                msg_upper.in_(uppers),
            )
            .group_by(msg_upper)
        ).all()
    }

    mapped: set[int] = set()
    if ids:
        from ..models.supplier_email import SupplierEmail

        mapped = set(
            db.scalars(
                select(SupplierEmail.supplier_id).where(
                    SupplierEmail.supplier_id.in_(ids), SupplierEmail.is_active.is_(True)
                )
            ).all()
        )

    out: list[dict[str, Any]] = []
    for supplier_id, supplier_name in entries:
        u = supplier_name.strip().upper()
        sigs = po_signals.get(u, []) + [hub._signal_from_mail_type(t) for t in mail_types.get(u, ())]
        highest = hub._worst_signal(sigs) if sigs else "GREEN"
        last_at = mail_last.get(u)
        out.append({
            "supplier_id": supplier_id,
            "supplier_name": supplier_name,
            "last_subject": latest_subject.get(u) if last_at else None,
            "last_activity_at": last_at.isoformat() if last_at else None,
            "open_po_count": len(owned.get(u, ())),
            "mail_count": mail_n.get(u, 0),
            "draft_mail_count": mail_drafts.get(u, 0),
            "task_count": tasks.get(u, 0),
            "unread_inbound": unread.get(u, 0),
            "non_po_count": non_po.get(u, 0),
            "highest_signal": highest,
            "health_score": hub._HEALTH.get(highest, 65),
            "mapping_status": "OK" if supplier_id and supplier_id in mapped else "NO_EMAIL",
        })
    return out


def _build_scoped_supplier_entry(
    db: Session, emp_code: str, supplier_id: Optional[int], supplier_name: str
) -> dict[str, Any]:
    """Like hub._build_supplier_entry but every aggregate is restricted to the
    employee's owned POs for this supplier."""
    upper = supplier_name.strip().upper()
    owned_pos = {
        po
        for po in db.scalars(
            select(ProcurementRecord.supplier_po_no)
            .where(
                ProcurementRecord.owner_emp_code == emp_code,
                func.upper(ProcurementRecord.supplier_name) == upper,
                ProcurementRecord.supplier_po_no.isnot(None),
            )
            .distinct()
        ).all()
        if po
    }

    pos = db.scalars(
        select(ProcurementRecord).where(
            ProcurementRecord.owner_emp_code == emp_code,
            func.upper(ProcurementRecord.supplier_name) == upper,
            open_line_clause(),  # closed lines do not count (po_open_lines)
            supplier_visible_clause(),  # only POs the supplier can see
        )
    ).all()

    mails = []
    open_task_count = 0
    unread_inbound = 0
    if owned_pos:
        mails = db.scalars(
            select(MailHistory)
            .where(
                func.upper(MailHistory.supplier_name) == upper,
                MailHistory.supplier_po_no.in_(owned_pos),
            )
            .order_by(MailHistory.created_at.desc())
        ).all()
        open_task_count = int(
            db.execute(
                select(func.count(CommunicationTask.id)).where(
                    func.upper(CommunicationTask.supplier_name) == upper,
                    CommunicationTask.supplier_po_no.in_(owned_pos),
                    CommunicationTask.status != "DONE",
                )
            ).scalar_one()
            or 0
        )
        unread_inbound = int(
            db.execute(
                select(func.count(CommunicationMessage.id)).where(
                    CommunicationMessage.direction == "INCOMING",
                    CommunicationMessage.read_at.is_(None),
                    func.upper(CommunicationMessage.supplier_name) == upper,
                    CommunicationMessage.supplier_po_no.in_(owned_pos),
                )
            ).scalar_one()
            or 0
        )

    mapping_status = "NO_EMAIL"
    if supplier_id:
        from ..models.supplier_email import SupplierEmail

        email_row = db.scalar(
            select(SupplierEmail).where(
                SupplierEmail.supplier_id == supplier_id,
                SupplierEmail.is_active.is_(True),
            )
        )
        if email_row:
            mapping_status = "OK"

    # Non-PO "Other Mails" for this supplier. Scope is by owned-supplier (the
    # employee owns ≥1 PO with them); non-PO mails have no PO to scope by.
    non_po_count = int(
        db.execute(
            select(func.count(CommunicationMessage.id)).where(
                CommunicationMessage.direction == "INCOMING",
                CommunicationMessage.supplier_po_no.is_(None),
                func.upper(CommunicationMessage.supplier_name) == upper,
            )
        ).scalar_one()
        or 0
    )

    po_signals = [hub._norm_signal(p.signal) for p in pos]
    mail_signals = [hub._signal_from_mail_type(m.mail_type) for m in mails]
    highest = (
        hub._worst_signal(po_signals + mail_signals)
        if (po_signals or mail_signals)
        else "GREEN"
    )
    latest = mails[0] if mails else None
    draft_count = sum(1 for m in mails if m.sent_status == "DRAFT")

    return {
        "supplier_id": supplier_id,
        "supplier_name": supplier_name,
        "last_subject": latest.subject if latest else None,
        "last_activity_at": latest.created_at.isoformat() if latest else None,
        "open_po_count": len(owned_pos),
        "mail_count": len(mails),
        "draft_mail_count": draft_count,
        "task_count": open_task_count,
        "unread_inbound": int(unread_inbound or 0),
        "non_po_count": non_po_count,
        "highest_signal": highest,
        "health_score": hub._HEALTH.get(highest, 65),
        "mapping_status": mapping_status,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3. PO list — only in-scope POs (mirrors admin pos shape)
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/pos")
def list_pos(
    supplier_name: Optional[str] = None,
    supplier_id: Optional[int] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Employee PO list (optionally served from the Redis Hub cache)."""
    return hub_cache.cached(
        "emp-pos", f"e{user.id}",
        {"emp": user.emp_code, "name": supplier_name, "id": supplier_id},
        lambda: _list_pos_uncached(supplier_name, supplier_id, user, db),
    )


def _list_pos_uncached(
    supplier_name: Optional[str], supplier_id: Optional[int], user: User, db: Session
) -> list[dict[str, Any]]:
    """Same shape as admin POs list, restricted to in-scope POs.

    Resolves the supplier by name (or supplier_id → master name), builds the full
    admin PO payload via the shared service, then drops any PO the employee does
    not own."""
    name = supplier_name
    if name is None and supplier_id is not None:
        master = db.get(SupplierMaster, supplier_id)
        name = master.supplier_name if master else None
    if not name:
        return []

    owned_pos = {
        po
        for po in db.scalars(
            select(ProcurementRecord.supplier_po_no)
            .where(
                ProcurementRecord.owner_emp_code == user.emp_code,
                func.upper(ProcurementRecord.supplier_name) == name.strip().upper(),
                ProcurementRecord.supplier_po_no.isnot(None),
            )
            .distinct()
        ).all()
        if po
    }
    if not owned_pos:
        return []

    # Reuse the admin builder for the exact shape, then filter to owned POs.
    # A vendor-PO thread can span several recycled CRM counters — it is in
    # scope when the employee owns any of them.
    all_pos = hub._pos_for_supplier(db, supplier_id, name)
    return [
        p
        for p in all_pos
        if owned_pos
        & set(p.get("supplier_po_nos") or ([p["supplier_po_no"]] if p.get("supplier_po_no") else []))
    ]


@router.get("/other-mails")
def list_other_mails(
    supplier_name: Optional[str] = None,
    supplier_id: Optional[int] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Non-PO "Other Mails" for one of the employee's suppliers (same shape as
    admin). Empty list for a supplier the employee doesn't own (no existence leak)."""
    name = _owned_supplier_name(
        db, user.emp_code, supplier_id=supplier_id, supplier_name=supplier_name
    )
    if name is None:
        return []
    return hub.list_other_mails(supplier_id=supplier_id, supplier_name=name, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 4. PO thread — 404 if PO not in scope
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/thread")
def get_thread(
    supplier_po_no: Optional[str] = None,
    procurement_record_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /thread; 404 if the PO (or non-PO supplier) is out of scope."""
    if non_po_subject is not None:
        name = _owned_supplier_name(
            db, user.emp_code, supplier_id=supplier_id, supplier_name=supplier_name
        )
        if name is None:
            raise HTTPException(404, "Mail not found for your account")
        return hub.get_thread(
            supplier_id=supplier_id, supplier_name=name, non_po_subject=non_po_subject, db=db
        )
    po_no = _resolve_scoped_po(
        db,
        user.emp_code,
        supplier_po_no=supplier_po_no,
        procurement_record_id=procurement_record_id,
        supplier_name=supplier_name,
    )
    return hub.get_thread(
        supplier_id=supplier_id,
        procurement_record_id=procurement_record_id,
        supplier_po_no=po_no,
        supplier_name=supplier_name,
        db=db,
    )


@router.post("/thread/mark-read")
def mark_thread_read(
    supplier_po_no: Optional[str] = None,
    procurement_record_id: Optional[int] = None,
    supplier_id: Optional[int] = None,
    supplier_name: Optional[str] = None,
    non_po_subject: Optional[str] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin mark-read; 404 if the PO (or non-PO supplier) is out of scope."""
    if non_po_subject is not None:
        name = _owned_supplier_name(
            db, user.emp_code, supplier_id=supplier_id, supplier_name=supplier_name
        )
        if name is None:
            raise HTTPException(404, "Mail not found for your account")
        return hub.mark_thread_read(
            supplier_id=supplier_id, supplier_name=name, non_po_subject=non_po_subject, db=db
        )
    po_no = _resolve_scoped_po(
        db,
        user.emp_code,
        supplier_po_no=supplier_po_no,
        procurement_record_id=procurement_record_id,
        supplier_name=supplier_name,
    )
    return hub.mark_thread_read(
        supplier_po_no=po_no,
        procurement_record_id=procurement_record_id,
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        db=db,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 5. Tasks grouped by status — only in-scope PO tasks
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/tasks")
def get_tasks(
    supplier_id: Optional[int] = None,
    procurement_record_id: Optional[int] = None,
    supplier_po_no: Optional[str] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, Any]]]:
    """Same grouped shape as admin /tasks, but only tasks on in-scope POs.

    When a specific PO is requested it must be in scope (else 404). When no PO is
    given, results are restricted to the union of the employee's owned POs."""
    owned_pairs = _owned_po_pairs(db, user.emp_code)
    empty = {"todo": [], "waiting_supplier": [], "in_progress": [], "done": []}
    if not owned_pairs:
        return empty

    po_no = supplier_po_no
    po_supplier: Optional[str] = None
    if procurement_record_id is not None:
        rec = db.get(ProcurementRecord, procurement_record_id)
        if rec:
            po_no = po_no or rec.supplier_po_no
            po_supplier = rec.supplier_name
    if po_supplier is None and supplier_id is not None:
        master = db.get(SupplierMaster, supplier_id)
        po_supplier = master.supplier_name if master else None

    if po_no is not None:
        if not _po_in_scope(db, user.emp_code, po_no, po_supplier):
            raise HTTPException(404, "PO not found for your account")
        return hub.get_hub_tasks(
            supplier_id=supplier_id,
            procurement_record_id=procurement_record_id,
            supplier_po_no=po_no,
            db=db,
            viewer=user,
        )

    # No specific PO → tasks across the employee's owned (supplier, PO) pairs,
    # limited to the ones they may see (involved + open; services/task_visibility).
    all_tasks = db.scalars(
        task_vis.scope_stmt(select(CommunicationTask), user)
        .where(
            _pair_clause(
                CommunicationTask.supplier_name,
                CommunicationTask.supplier_po_no,
                owned_pairs,
            )
        )
        .order_by(CommunicationTask.created_at.desc())
    ).all()
    return hub.group_tasks(task_vis.filter_visible(all_tasks, user))


# ─────────────────────────────────────────────────────────────────────────────
# 6. Create task (delegates to shared logic; PO must be in scope)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/tasks", status_code=201)
def create_task(
    payload: CommunicationTaskCreate,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Create a task on an in-scope PO. Validates scope BEFORE delegating to the
    shared staff create logic (so assignee resolution / activity log are identical
    to the admin hub). Returns the admin task dict shape."""
    if payload.supplier_po_no:
        if not _po_in_scope(
            db, user.emp_code, payload.supplier_po_no, payload.supplier_name
        ):
            raise HTTPException(404, "PO not found for your account")
    elif payload.assigned_to_user_id is None:
        # Personal task with no PO → pin to the employee so it stays in scope.
        payload.assigned_to_user_id = user.id
    row = comm.create_task(payload=payload, db=db, actor=user, background_tasks=background_tasks)
    return hub._task_dict(row)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Update task (PO must be in scope)
# ─────────────────────────────────────────────────────────────────────────────
@router.patch("/tasks/{task_id}")
def update_task(
    task_id: int,
    payload: CommunicationTaskUpdate,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """Update a task on an in-scope PO. 404 if the task's PO is not owned (or the
    task does not exist). Delegates to the shared staff update logic."""
    row = db.get(CommunicationTask, task_id)
    if row is None or not (
        row.supplier_po_no
        and _po_in_scope(db, user.emp_code, row.supplier_po_no, row.supplier_name)
    ):
        raise HTTPException(404, "Task not found for your account")
    updated = comm.update_task(
        task_id=task_id, payload=payload, db=db, actor=user, background_tasks=background_tasks
    )
    return hub._task_dict(updated)


# ─────────────────────────────────────────────────────────────────────────────
# 8. AI reply — scoped to an in-scope PO record
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/ai-reply")
def ai_reply(
    procurement_record_id: int = Query(...),
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Same shape as admin /ai-reply; 404 if the record's PO is not in scope."""
    if _record_in_scope(db, user.emp_code, procurement_record_id) is None:
        raise HTTPException(404, "Procurement record not found")
    return hub.ai_reply(procurement_record_id=procurement_record_id, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 9. Reply on a PO thread — 404 if PO not in scope (may send real email)
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/reply")
def reply_now(
    payload: hub.HubReplyIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /reply; 404 if the PO (or non-PO supplier) is out of scope."""
    is_non_po = bool(
        payload.non_po_subject
        and not payload.supplier_po_no
        and payload.procurement_record_id is None
    )
    if is_non_po:
        name = _owned_supplier_name(
            db, user.emp_code,
            supplier_id=payload.supplier_id, supplier_name=payload.supplier_name,
        )
        if name is None:
            raise HTTPException(404, "Mail not found for your account")
    else:
        _resolve_scoped_po(
            db,
            user.emp_code,
            supplier_po_no=payload.supplier_po_no,
            procurement_record_id=payload.procurement_record_id,
            supplier_name=payload.supplier_name,
        )
    return hub.reply_now(payload=payload, db=db)


@router.post("/reply-outlook")
def reply_outlook(
    payload: hub.HubReplyIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /reply-outlook; 404 if the PO/supplier is out of scope."""
    is_non_po = bool(
        payload.non_po_subject
        and not payload.supplier_po_no
        and payload.procurement_record_id is None
    )
    if is_non_po:
        name = _owned_supplier_name(
            db, user.emp_code,
            supplier_id=payload.supplier_id, supplier_name=payload.supplier_name,
        )
        if name is None:
            raise HTTPException(404, "Mail not found for your account")
    else:
        _resolve_scoped_po(
            db,
            user.emp_code,
            supplier_po_no=payload.supplier_po_no,
            procurement_record_id=payload.procurement_record_id,
            supplier_name=payload.supplier_name,
        )
    return hub.reply_outlook(payload=payload, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 10. Escalate — 404 if record's PO not in scope
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/escalate")
def escalate(
    procurement_record_id: int = Query(...),
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /escalate; 404 if the record's PO is not in scope."""
    if _record_in_scope(db, user.emp_code, procurement_record_id) is None:
        raise HTTPException(404, "Procurement record not found")
    return hub.escalate(procurement_record_id=procurement_record_id, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 11. Send / approve / discard a mail draft — only if it belongs to an in-scope PO
# ─────────────────────────────────────────────────────────────────────────────
@router.post("/send-mail")
def send_mail_now(
    mail_history_id: int = Query(..., description="MailHistory row to send"),
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /send-mail; 404 if the mail's PO is not in scope."""
    history = db.get(MailHistory, mail_history_id)
    if history is None or not _po_in_scope(
        db, user.emp_code, history.supplier_po_no, history.supplier_name
    ):
        raise HTTPException(404, "MailHistory not found")
    return hub.send_mail_now(mail_history_id=mail_history_id, db=db)


@router.post("/messages/{message_id}/approve")
def approve_message(
    message_id: int,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve a DRAFT outbound message whose PO is in scope (else 404)."""
    msg = _scoped_message_or_404(db, user.emp_code, message_id)
    if msg.direction != "OUTGOING" or msg.status != "DRAFT":
        raise HTTPException(409, "Only OUTGOING DRAFT messages can be approved")
    msg.status = "READY"
    db.commit()
    return {"ok": True, "message_id": msg.id, "status": msg.status}


@router.post("/messages/{message_id}/discard")
def discard_message(
    message_id: int,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Discard a DRAFT outbound message whose PO is in scope (else 404)."""
    msg = _scoped_message_or_404(db, user.emp_code, message_id)
    if msg.direction != "OUTGOING" or msg.status != "DRAFT":
        raise HTTPException(409, "Only OUTGOING DRAFT messages can be discarded")
    db.delete(msg)
    db.commit()
    return {"ok": True, "discarded_id": message_id}


def _scoped_message_or_404(
    db: Session, emp_code: Optional[str], message_id: int
) -> CommunicationMessage:
    msg = db.get(CommunicationMessage, message_id)
    if msg is None or not _po_in_scope(
        db, emp_code, msg.supplier_po_no, msg.supplier_name
    ):
        raise HTTPException(404, "Message not found")
    return msg


# ─────────────────────────────────────────────────────────────────────────────
# 12. Commitments — scoped to an in-scope PO
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/commitments")
def list_commitments(
    supplier_po_no: str = Query(...),
    supplier_po_nos: Optional[str] = Query(
        None, description="Comma-separated counters of one vendor-PO thread"
    ),
    supplier_name: Optional[str] = None,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Supplier commitments for an in-scope PO (same shape as the po-followups
    commitments endpoint). 404 if the PO is not owned."""
    if not _po_in_scope(db, user.emp_code, supplier_po_no, supplier_name):
        raise HTTPException(404, "PO not found for your account")
    # Extra counters of the same vendor-PO thread ride along, each gated by
    # the same ownership check so the scope cannot widen past owned pairs.
    po_filter: str | list[str] = supplier_po_no
    if supplier_po_nos:
        extras = [p for p in supplier_po_nos.split(",") if p.strip()]
        po_filter = [
            p
            for p in extras
            if _po_in_scope(db, user.emp_code, p, supplier_name)
        ] or [supplier_po_no]
    return po_followup_service.list_commitments(
        db, supplier_po_no=po_filter, supplier_name=supplier_name
    )


# ─────────────────────────────────────────────────────────────────────────────
# 13. HI agent (/hi) — scoped to an in-scope PO context
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/agent/history")
def get_agent_history(
    procurement_record_id: int = Query(...),
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return HI history only when this employee owns the PO thread."""
    _resolve_scoped_po(
        db, user.emp_code,
        supplier_po_no=None,
        procurement_record_id=procurement_record_id,
    )
    return hub.get_agent_history(procurement_record_id=procurement_record_id, db=db)


@router.post("/agent")
def run_agent(
    payload: hub.HubAgentIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Same shape as admin /agent, but the thread context must be an in-scope PO.

    Customer-mail threads are not part of the employee surface → 404 if supplied."""
    if payload.customer_mail_id is not None:
        raise HTTPException(404, "Customer mail not found")
    _resolve_scoped_po(
        db,
        user.emp_code,
        supplier_po_no=payload.supplier_po_no,
        procurement_record_id=payload.procurement_record_id,
    )
    return hub.run_agent(payload=payload, user=user, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 14. Compose — standalone mail, scoped to the employee's own suppliers / POs
# ─────────────────────────────────────────────────────────────────────────────
def _assert_compose_scope(
    db: Session,
    emp_code: Optional[str],
    *,
    supplier_name: Optional[str],
    supplier_po_no: Optional[str],
    procurement_record_id: Optional[int],
    customer_mail_id: Optional[int],
) -> None:
    # Customer threads are not part of the employee surface.
    if customer_mail_id is not None:
        raise HTTPException(404, "Customer mail not found")
    if procurement_record_id is None and supplier_po_no:
        # The employee portal shows the vendor PO ref (po_short_ref), so the
        # typed "PO No." may be either that or the internal counter. Resolve it
        # to a record of the chosen supplier, then check scope on the record.
        rec = compose_service._resolve_po_record(db, supplier_name, supplier_po_no)
        if rec is None or _record_in_scope(db, emp_code, rec.id) is None:
            raise HTTPException(
                404,
                f"PO {supplier_po_no.strip()} was not found among your POs"
                + (f" for {supplier_name}" if supplier_name else ""),
            )
    elif procurement_record_id is not None:
        _resolve_scoped_po(
            db, emp_code,
            supplier_po_no=supplier_po_no,
            procurement_record_id=procurement_record_id,
            supplier_name=supplier_name,
        )
    if supplier_name and procurement_record_id is None and not supplier_po_no:
        if supplier_name.strip().upper() not in _owned_supplier_names(db, emp_code):
            raise HTTPException(404, "Supplier not found for your account")


@router.post("/compose")
def compose_now(
    payload: hub.HubComposeIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compose + send a standalone mail, restricted to the employee's own
    suppliers/POs (customer audience is not available to employees)."""
    _assert_compose_scope(
        db, user.emp_code,
        supplier_name=payload.supplier_name,
        supplier_po_no=payload.supplier_po_no,
        procurement_record_id=payload.procurement_record_id,
        customer_mail_id=payload.customer_mail_id,
    )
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
        customer_mail_id=None,
        send=payload.send,
    )


@router.post("/compose/draft")
def compose_draft(
    payload: hub.HubComposeDraftIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if payload.supplier_po_no:
        _resolve_scoped_po(
            db, user.emp_code,
            supplier_po_no=payload.supplier_po_no,
            procurement_record_id=None,
        )
    return compose_service.draft_body(
        audience="supplier",
        instruction=payload.instruction,
        subject=payload.subject,
        supplier_name=payload.supplier_name,
        supplier_po_no=payload.supplier_po_no,
        recipient_name=payload.recipient_name,
    )


@router.get("/supplier-emails")
def list_supplier_emails(
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Email mappings for the employee's OWN suppliers only — powers the compose
    recipient auto-fill without exposing the full supplier directory."""
    from ..models.supplier_email import SupplierEmail

    owned = _owned_supplier_names(db, user.emp_code)  # uppercased names
    if not owned:
        return []
    rows = db.scalars(
        select(SupplierEmail).where(SupplierEmail.is_active.is_(True))
    ).all()
    return [
        {
            "supplier_name": r.supplier_name,
            "to_emails": r.to_emails or [],
            "cc_emails": r.cc_emails or [],
        }
        for r in rows
        if (r.supplier_name or "").strip().upper() in owned
    ]


@router.post("/agent/confirm")
def confirm_agent_action(
    payload: hub.HubAgentConfirmIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Confirm a pending HI-agent draft/subscription. Drafts are scope-checked by
    PO; subscriptions are owned by the requesting user, so they pass through."""
    if payload.action_type == "draft":
        # Only a draft on an in-scope PO can be confirmed/sent by an employee.
        _scoped_message_or_404(db, user.emp_code, payload.id)
    return hub.confirm_agent_action(payload=payload, db=db)


@router.post("/agent/history/dismiss")
def dismiss_agent_action(
    payload: hub.HubAgentDismissIn,
    user: User = Depends(get_current_employee),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(HiAgentChatMessage, payload.chat_message_id)
    if row is None:
        raise HTTPException(404, "Chat message not found")
    _resolve_scoped_po(
        db, user.emp_code,
        supplier_po_no=None,
        procurement_record_id=row.procurement_record_id,
    )
    return hub.dismiss_agent_action(payload=payload, db=db)


# ─────────────────────────────────────────────────────────────────────────────
# 14. Assignees + mention targets — same set as staff (NOT PO-scoped)
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/assignees")
def list_assignees(
    user: User = Depends(get_current_employee), db: Session = Depends(get_db)
) -> list[dict]:
    """Assignable staff/employee accounts for the picker (same set as staff)."""
    return assign.list_assignees(db)


@router.get("/mention-targets")
def list_mention_targets(
    user: User = Depends(get_current_employee), db: Session = Depends(get_db)
) -> list[dict]:
    """@-mention candidates for the /hi assistant (same set as staff)."""
    return assign.list_mention_targets(db)
