"""Admin workload reports — per-user, per-supplier, and overall rollups,
plus per-entity detail drill-downs and Excel exports (meeting hand-outs).

One endpoint (`GET /api/reports/workload`) returns everything the admin
reporting dashboard needs in a single round-trip:

- ``users``      — every active internal account with the POs they own
                   (via ``ProcurementRecord.owner_emp_code == User.emp_code``)
                   and their task workload (``assigned_to_user_id``).
- ``suppliers``  — every active supplier with PO/signal/task/mail/ASN rollups
                   (procurement joins by UPPER(supplier_name); other tables
                   carry supplier_name too).
- ``overall``    — system-wide totals of the same measures.

Aggregations use SUM(CASE …) so they run identically on SQLite (tests) and
Postgres (prod). Mounted admin-only in main.py.
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, select, true
from sqlalchemy.orm import Session

from ..core.deps import get_current_user
from ..core.roles import Role, role_at_least
from ..database import get_db
from ..models.asn import Asn, AsnItem
from ..models.communication_message import CommunicationMessage
from ..models.communication_task import CommunicationTask
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.user import User
from ..services.po_open_lines import open_line_clause
from ..services.staff_scope import StaffScope

router = APIRouter(prefix="/api/reports", tags=["reports"])


# ── Who sees what ────────────────────────────────────────────────────────────
# Managers and admins see the whole company (unchanged). A `user` (and the
# same-rank `account`) sees ONLY their own workload (client 2026-12-15:
# "Vijay should see only Vijay's workload data"):
#   * POs    — lines they own (owner_emp_code == their emp code)
#   * tasks  — tasks assigned to them
#   * suppliers / customers / mail / ASNs — follow from those POs and tasks
#   * users  — only themselves
# The scope is `None` for managers/admins (no filter). Endpoints take it as a
# dependency; direct Python calls (me_tasks, tests) get None.
def own_workload_scope(db: Session, user: User) -> Optional[StaffScope]:
    if role_at_least(user.role, Role.MANAGER):
        return None
    R, T = ProcurementRecord, CommunicationTask
    emp_code = (user.emp_code or "").strip() or None
    rows = db.execute(
        select(R.supplier_name, R.supplier_po_no).where(R.owner_emp_code == emp_code).distinct()
    ).all() if emp_code else []
    task_names = db.scalars(
        select(T.supplier_name).where(T.assigned_to_user_id == user.id).distinct()
    ).all()

    def norm(n: Optional[str]) -> str:
        return (n or "").strip().upper()

    return StaffScope(
        user_id=user.id, emp_code=emp_code,
        assigned_supplier_ids=frozenset(), assigned_names=frozenset(),
        pairs=frozenset((norm(n), po) for n, po in rows if norm(n) and po),
        supplier_names=frozenset({norm(n) for n, _ in rows if norm(n)}
                                 | {norm(n) for n in task_names if norm(n)}),
    )


def get_workload_scope(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Optional[StaffScope]:
    return own_workload_scope(db, user)


WorkloadScopeDep = Annotated[Optional[StaffScope], Depends(get_workload_scope)]


def _po_scope(scope: Optional[StaffScope]) -> Any:
    return true() if scope is None else scope.record_clause(ProcurementRecord)


def _task_scope(scope: Optional[StaffScope]) -> Any:
    return true() if scope is None else CommunicationTask.assigned_to_user_id == scope.user_id


def _mail_scope(scope: Optional[StaffScope]) -> Any:
    M = CommunicationMessage
    return true() if scope is None else scope.pair_clause(M.supplier_name, M.supplier_po_no)


def _asn_scope(scope: Optional[StaffScope]) -> Any:
    return true() if scope is None else scope.pair_clause(Asn.supplier_name, Asn.supplier_po_no)


def _deny_other() -> HTTPException:
    return HTTPException(403, "You can only see your own workload.")

# Mirrors procurement_breakdown_service: a PO line is "pending" until its
# ERP status says it left the building.
_DELIVERED_STATUS = ("DISPATCHED", "DELIVERED", "CLOSED", "COMPLETED", "RECEIVED")
_ASN_CLOSED = ("DELIVERED", "CANCELLED")


def _pending_line_clause(R: Any) -> Any:
    """A PO line is pending when it is still open on the CRM desk (not delisted)
    and its status hasn't left the building. Used for the Pending count, every
    signal count and every PO list, so a count always equals the lines listed."""
    return open_line_clause(R) & (
        R.po_status.is_(None) | func.upper(R.po_status).notin_(_DELIVERED_STATUS)
    )


def _one(x: Any) -> int:
    return int(x or 0)


def _po_measures() -> list[Any]:
    """Shared per-group PO aggregate columns (order matters — unpacked below).

    Every measure counts OPEN lines only (po_open_lines; e.g. delisted): a line the CRM
    dropped from its pending desk is received/closed history, and counting it
    made the signal tiles wildly overstate reality (client 2026-07-20: "we have
    around 10 black POs" while the report claimed hundreds)."""
    R = ProcurementRecord
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    live = open_line_clause(R)
    pending = case(
        (live, case(
            (R.po_status.is_(None), 1),
            (func.upper(R.po_status).notin_(_DELIVERED_STATUS), 1),
            else_=0,
        )),
        else_=0,
    )
    overdue = case(
        (live, case((func.coalesce(R.shipment_date, today) < today, 1), else_=0)),
        else_=0,
    )
    sig = func.upper(func.coalesce(R.signal, ""))
    pend = _pending_line_clause(R)

    # Signal counts are a split of Pending POs (same lines the lists show), so
    # Green + Yellow + Red + Black + No signal == Pending.
    def _sig_count(name: str):
        return func.sum(case((pend, case((sig == name, 1), else_=0)), else_=0))

    return [
        func.sum(case((live, 1), else_=0)),
        func.sum(pending),
        func.sum(overdue),
        _sig_count("GREEN"),
        _sig_count("YELLOW"),
        _sig_count("RED"),
        _sig_count("BLACK"),
        func.avg(case((live, func.coalesce(R.followup_count, 0)), else_=None)),
        func.sum(case((pend, case((sig.in_(("GREEN", "YELLOW", "RED", "BLACK")), 0), else_=1)),
                      else_=0)),
    ]


def _po_dict(row: Any) -> dict[str, Any]:
    return {
        "total": _one(row[0]),
        "pending": _one(row[1]),
        "overdue": _one(row[2]),
        "green": _one(row[3]),
        "yellow": _one(row[4]),
        "red": _one(row[5]),
        "black": _one(row[6]),
        "avg_followups": round(float(row[7] or 0), 1),
        "no_signal": _one(row[8]),
    }


def _task_measures() -> list[Any]:
    T = CommunicationTask
    now = datetime.utcnow()
    open_ = case((T.status != "DONE", 1), else_=0)
    overdue = case(
        (T.status != "DONE", case((func.coalesce(T.due_date, now) < now, 1), else_=0)),
        else_=0,
    )
    done = case((T.status == "DONE", 1), else_=0)
    due_today = case(
        (T.status != "DONE",
         case((T.due_date.between(now, now + timedelta(days=1)), 1), else_=0)),
        else_=0,
    )
    escalations = case(
        (T.task_source == "ESCALATION", case((T.status != "DONE", 1), else_=0)),
        else_=0,
    )
    return [
        func.count(T.id),
        func.sum(open_),
        func.sum(overdue),
        func.sum(done),
        func.sum(due_today),
        func.sum(escalations),
    ]


def _task_dict(row: Any) -> dict[str, Any]:
    return {
        "total": _one(row[0]),
        "open": _one(row[1]),
        "overdue": _one(row[2]),
        "done": _one(row[3]),
        "due_today": _one(row[4]),
        "escalations": _one(row[5]),
    }


_EMPTY_PO = {"total": 0, "pending": 0, "overdue": 0, "green": 0, "yellow": 0,
             "red": 0, "black": 0, "avg_followups": 0.0, "no_signal": 0}
_EMPTY_TASK = {"total": 0, "open": 0, "overdue": 0, "done": 0, "due_today": 0,
               "escalations": 0}


@router.get("/workload")
def workload_report(
    db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> dict[str, Any]:
    R, T, M, A = ProcurementRecord, CommunicationTask, CommunicationMessage, Asn
    po_c, task_c, mail_c, asn_c = (
        _po_scope(scope), _task_scope(scope), _mail_scope(scope), _asn_scope(scope)
    )

    # ── per-user ────────────────────────────────────────────────────────────
    user_filter = (User.id == scope.user_id) if scope is not None else true()
    users = list(
        db.scalars(
            select(User).where(User.is_active.is_(True), User.supplier_id.is_(None), user_filter)
            .order_by(User.full_name.nullslast(), User.username)
        ).all()
    )
    po_by_emp = {
        (code or ""): row
        for code, *row in db.execute(
            select(R.owner_emp_code, *_po_measures())
            .where(R.owner_emp_code.is_not(None), po_c)
            .group_by(R.owner_emp_code)
        ).all()
    }
    task_by_user = {
        uid: row
        for uid, *row in db.execute(
            select(T.assigned_to_user_id, *_task_measures())
            .where(T.assigned_to_user_id.is_not(None), task_c)
            .group_by(T.assigned_to_user_id)
        ).all()
    }
    user_rows = []
    for u in users:
        po = po_by_emp.get((u.emp_code or "").strip())
        tk = task_by_user.get(u.id)
        user_rows.append({
            "user_id": u.id,
            "name": u.full_name or u.username or u.email,
            "role": u.role,
            "emp_code": u.emp_code,
            "last_login_at": u.last_login_at,
            "pos": _po_dict(po) if po else dict(_EMPTY_PO),
            "tasks": _task_dict(tk) if tk else dict(_EMPTY_TASK),
        })
    # Busiest first: open tasks, then pending POs.
    user_rows.sort(key=lambda r: (-r["tasks"]["open"], -r["pos"]["pending"], r["name"] or ""))

    # ── per-supplier (join key: UPPER(supplier_name)) ───────────────────────
    def _by_name(stmt) -> dict[str, Any]:
        return {(name or "").upper(): row for name, *row in db.execute(stmt).all()}

    po_by_sup = _by_name(
        select(R.supplier_name, *_po_measures())
        .where(R.supplier_name.is_not(None), po_c)
        .group_by(R.supplier_name)
    )
    task_by_sup = _by_name(
        select(T.supplier_name, *_task_measures())
        .where(T.supplier_name.is_not(None), task_c)
        .group_by(T.supplier_name)
    )
    mail_by_sup = _by_name(
        select(
            M.supplier_name,
            func.sum(case((M.direction == "INCOMING", 1), else_=0)),
            func.sum(case((M.direction == "OUTGOING", 1), else_=0)),
            func.sum(case(
                (M.direction == "INCOMING",
                 case((M.read_at.is_(None), 1), else_=0)),
                else_=0,
            )),
        )
        .where(M.supplier_name.is_not(None), mail_c)
        .group_by(M.supplier_name)
    )
    asn_by_sup = _by_name(
        select(
            A.supplier_name,
            func.count(A.id),
            func.sum(case(
                (func.upper(A.status).notin_(_ASN_CLOSED + ("DRAFT",)), 1), else_=0,
            )),
            func.sum(case((func.upper(A.status) == "DELIVERED", 1), else_=0)),
        )
        .where(A.supplier_name.is_not(None), asn_c)
        .group_by(A.supplier_name)
    )

    supplier_rows = []
    for s in db.scalars(
        select(SupplierMaster).where(SupplierMaster.is_active.is_(True))
        .order_by(SupplierMaster.supplier_name)
    ).all():
        key = (s.supplier_name or "").upper()
        # A user's list holds only suppliers they have POs or tasks with.
        if scope is not None and key not in po_by_sup and key not in task_by_sup:
            continue
        po = po_by_sup.get(key)
        tk = task_by_sup.get(key)
        ml = mail_by_sup.get(key)
        an = asn_by_sup.get(key)
        po_d = _po_dict(po) if po else dict(_EMPTY_PO)
        worst = next(
            (c for c in ("BLACK", "RED", "YELLOW", "GREEN") if po_d[c.lower()] > 0),
            None,
        )
        supplier_rows.append({
            "supplier_id": s.id,
            "supplier_name": s.supplier_name,
            "worst_signal": worst,
            "pos": po_d,
            "tasks": _task_dict(tk) if tk else dict(_EMPTY_TASK),
            "mails": {
                "incoming": _one(ml[0]) if ml else 0,
                "outgoing": _one(ml[1]) if ml else 0,
                "unread": _one(ml[2]) if ml else 0,
            },
            "asns": {
                "total": _one(an[0]) if an else 0,
                "in_transit": _one(an[1]) if an else 0,
                "delivered": _one(an[2]) if an else 0,
            },
        })
    supplier_rows.sort(
        key=lambda r: (-r["pos"]["black"], -r["pos"]["red"], -r["pos"]["pending"],
                       r["supplier_name"] or "")
    )

    # ── per-customer (procurement only — the customer identity comes from the
    # PO feed; tasks/mail/ASN are not customer-scoped) ───────────────────────
    _has_customer = (R.customer_name.is_not(None), R.customer_name != "")
    cust_extra = {
        name: (nsup, nlines)
        for name, nsup, nlines in db.execute(
            select(
                R.customer_name,
                func.count(func.distinct(R.supplier_name)),
                func.count(R.id),
            ).where(*_has_customer, open_line_clause(R), po_c).group_by(R.customer_name)
        ).all()
    }
    customer_rows = []
    for name, *po in db.execute(
        select(R.customer_name, *_po_measures())
        .where(*_has_customer, po_c)
        .group_by(R.customer_name)
    ).all():
        po_d = _po_dict(po)
        worst = next(
            (c for c in ("BLACK", "RED", "YELLOW", "GREEN") if po_d[c.lower()] > 0),
            None,
        )
        nsup, nlines = cust_extra.get(name, (0, 0))
        customer_rows.append({
            "customer_name": name,
            "worst_signal": worst,
            "pos": po_d,
            "suppliers": _one(nsup),
            "po_lines": _one(nlines),
        })
    customer_rows.sort(
        key=lambda r: (-r["pos"]["black"], -r["pos"]["red"], -r["pos"]["pending"],
                       r["customer_name"] or "")
    )

    # ── overall ─────────────────────────────────────────────────────────────
    po_all = db.execute(select(*_po_measures()).where(po_c)).one()
    task_all = db.execute(select(*_task_measures()).where(task_c)).one()
    overall = {
        "pos": _po_dict(po_all),
        "tasks": _task_dict(task_all),
        "suppliers_active": len(supplier_rows),
        "customers_active": len(customer_rows),
        "internal_users": len(user_rows),
        # Unassigned tasks belong to nobody, so they are never a user's own.
        "unassigned_open_tasks": 0 if scope is not None else _one(db.scalar(
            select(func.count(T.id)).where(
                T.status != "DONE", T.assigned_to_user_id.is_(None)
            )
        )),
        "unread_inbound": _one(db.scalar(
            select(func.count(M.id)).where(
                M.direction == "INCOMING", M.read_at.is_(None), mail_c
            )
        )),
        "asns_in_transit": _one(db.scalar(
            select(func.count(A.id)).where(
                func.upper(A.status).notin_(_ASN_CLOSED + ("DRAFT",)), asn_c
            )
        )),
        "generated_at": datetime.utcnow(),
    }
    return {
        "overall": overall,
        "users": user_rows,
        "suppliers": supplier_rows,
        "customers": customer_rows,
    }


# ── Detail drill-downs ───────────────────────────────────────────────────────
_ROW_CAP = 300


def _days_overdue(dt: datetime | None) -> int | None:
    if dt is None:
        return None
    delta = (datetime.utcnow() - dt).days
    return delta if delta > 0 else 0


def _num_or_none(v: Any) -> float | None:
    return float(v) if v is not None else None


_PO_ROW_CAP = 5000  # high enough that a list is never silently cut short


def _buyer_names(db: Session, codes: set[str]) -> dict[str, str]:
    """Buyer = the PO owner (CRM UserId → owner_emp_code) mapped to a portal user."""
    names: dict[str, str] = {}
    codes = {c for c in codes if c}
    if not codes:
        return names
    for u in db.scalars(select(User).where(User.emp_code.in_(codes))).all():
        code = (u.emp_code or "").strip()
        # Prefer staff accounts over portal/employee duplicates of the code.
        if code and (code not in names or u.role != "employee"):
            names[code] = u.full_name or u.username or u.email
    return names


def _qty_fields(r: Any) -> dict[str, Any]:
    """PO qty (CRM PoQty, falls back to line qty), GRN qty and
    leftover = PO qty − GRN qty (never below 0)."""
    po_qty = _num_or_none(r.po_qty if r.po_qty is not None else r.qty)
    grn = _num_or_none(r.grn_qty)
    return {
        "po_qty": po_qty,
        "grn_qty": grn,
        "leftover_qty": max(po_qty - (grn or 0.0), 0.0) if po_qty is not None else None,
    }


def _pending_po_rows(db: Session, clause: Any, cap: int = _PO_ROW_CAP) -> list[dict[str, Any]]:
    R = ProcurementRecord
    rows = db.scalars(
        # delisted = the line left the CRM pending desk (received/closed) — not pending.
        select(R).where(clause, _pending_line_clause(R))
        .order_by(R.shipment_date.asc().nullslast(), R.id)
        .limit(cap)
    ).all()
    buyers = _buyer_names(db, {(r.owner_emp_code or "").strip() for r in rows})
    return [
        {
            "procurement_record_id": r.id,
            "supplier_po_no": r.supplier_po_no,
            "buyer_name": buyers.get((r.owner_emp_code or "").strip()) or None,
            "buyer_emp_code": (r.owner_emp_code or "").strip() or None,
            **_qty_fields(r),
            "supplier_name": r.supplier_name,
            "material_name": r.material_name,
            "qty": float(r.qty) if r.qty is not None else None,
            "uom": r.uom,
            "rate": float(r.rate) if r.rate is not None else None,
            "stock": float(r.stock) if r.stock is not None else None,
            "signal": r.signal,
            "po_status": r.po_status,
            "shipment_date": r.shipment_date,
            "days_overdue": _days_overdue(r.shipment_date),
            "followup_count": r.followup_count or 0,
            "commitment_date": r.commitment_date,
            "escalation_level": r.escalation_level,
            # Customer chain: whose order this PO serves + the customer's order
            # reference/date, and the supplier PO date.
            "customer_name": r.customer_name,
            "customer_po_no": r.po_no if r.po_no != r.supplier_po_no else None,
            "customer_po_date": r.po_date,
            "supplier_date": r.supplier_date,
        }
        for r in rows
    ]


def _open_task_rows(db: Session, clause: Any) -> list[dict[str, Any]]:
    T = CommunicationTask
    # Highest priority first (HIGH → MEDIUM → LOW); alphabetical sort would be wrong.
    prio_rank = case((T.priority == "HIGH", 0), (T.priority == "MEDIUM", 1), else_=2)
    rows = db.scalars(
        select(T).where(clause, T.status != "DONE")
        .order_by(T.due_date.asc().nullslast(), prio_rank)
        .limit(_ROW_CAP)
    ).all()
    return [
        {
            "id": t.id,
            "title": t.title,
            "priority": t.priority,
            "status": t.status,
            "signal": t.signal,
            "task_source": t.task_source,
            "supplier_name": t.supplier_name,
            "supplier_po_no": t.supplier_po_no,
            "due_date": t.due_date,
            "days_overdue": _days_overdue(t.due_date),
            "progress_percent": t.progress_percent or 0,
        }
        for t in rows
    ]


def _task_breakdowns(db: Session, clause: Any) -> dict[str, Any]:
    """by_status / by_priority counts + avg cycle hours + 14-day throughput."""
    T = CommunicationTask
    by_status: dict[str, int] = {}
    for status_, n in db.execute(
        select(T.status, func.count(T.id)).where(clause).group_by(T.status)
    ).all():
        by_status[status_ or "?"] = int(n or 0)
    by_priority: dict[str, int] = {}
    for pri, n in db.execute(
        select(T.priority, func.count(T.id)).where(clause).group_by(T.priority)
    ).all():
        by_priority[pri or "?"] = int(n or 0)

    done = db.execute(
        select(T.created_at, T.closed_at).where(clause, T.closed_at.is_not(None))
        .order_by(T.closed_at.desc()).limit(500)
    ).all()
    cycles = [
        (c2 - c1).total_seconds() / 3600.0 for c1, c2 in done if c1 and c2 and c2 >= c1
    ]
    avg_cycle_hours = round(sum(cycles) / len(cycles), 1) if cycles else None

    # 14-day created/completed throughput (grouped in Python: cross-DB safe).
    since = datetime.utcnow() - timedelta(days=13)
    day0 = since.replace(hour=0, minute=0, second=0, microsecond=0)
    days = [(day0 + timedelta(days=i)).date() for i in range(14)]
    created_counts = dict.fromkeys(days, 0)
    completed_counts = dict.fromkeys(days, 0)
    for (created_at,) in db.execute(
        select(T.created_at).where(clause, T.created_at >= day0)
    ).all():
        if created_at and created_at.date() in created_counts:
            created_counts[created_at.date()] += 1
    for (closed_at,) in db.execute(
        select(T.closed_at).where(clause, T.closed_at >= day0)
    ).all():
        if closed_at and closed_at.date() in completed_counts:
            completed_counts[closed_at.date()] += 1
    throughput = [
        {"day": d.isoformat(), "created": created_counts[d], "completed": completed_counts[d]}
        for d in days
    ]
    return {
        "by_status": by_status,
        "by_priority": by_priority,
        "avg_cycle_hours": avg_cycle_hours,
        "throughput": throughput,
    }


def _user_detail(db: Session, user_id: int) -> dict[str, Any]:
    u = db.get(User, user_id)
    if u is None or u.supplier_id is not None:
        raise HTTPException(404, "User not found")
    R, T = ProcurementRecord, CommunicationTask
    emp_code = (u.emp_code or "").strip()
    po_clause = R.owner_emp_code == emp_code if emp_code else R.id.is_(None)
    task_clause = T.assigned_to_user_id == u.id

    po_row = db.execute(select(*_po_measures()).where(po_clause)).one()
    task_row = db.execute(select(*_task_measures()).where(task_clause)).one()
    return {
        "user": {
            "user_id": u.id,
            "name": u.full_name or u.username or u.email,
            "role": u.role,
            "emp_code": u.emp_code,
            "email": u.email,
            "last_login_at": u.last_login_at,
        },
        "pos": _po_dict(po_row),
        "tasks": _task_dict(task_row),
        **_task_breakdowns(db, task_clause),
        "pending_pos": _pending_po_rows(db, po_clause),
        "open_tasks": _open_task_rows(db, task_clause),
    }


def _supplier_detail(
    db: Session, supplier_id: int, scope: Optional[StaffScope] = None
) -> dict[str, Any]:
    s = db.get(SupplierMaster, supplier_id)
    if s is None:
        raise HTTPException(404, "Supplier not found")
    if scope is not None and not scope.allows_supplier(s.supplier_name):
        raise _deny_other()
    R, T, M, A = ProcurementRecord, CommunicationTask, CommunicationMessage, Asn
    key = (s.supplier_name or "").upper()
    po_clause = (func.upper(R.supplier_name) == key) & _po_scope(scope)
    task_clause = (func.upper(T.supplier_name) == key) & _task_scope(scope)

    po_row = db.execute(select(*_po_measures()).where(po_clause)).one()
    task_row = db.execute(select(*_task_measures()).where(task_clause)).one()
    po_d = _po_dict(po_row)

    ml = db.execute(
        select(
            func.sum(case((M.direction == "INCOMING", 1), else_=0)),
            func.sum(case((M.direction == "OUTGOING", 1), else_=0)),
            func.sum(case(
                (M.direction == "INCOMING", case((M.read_at.is_(None), 1), else_=0)),
                else_=0,
            )),
        ).where(func.upper(M.supplier_name) == key, _mail_scope(scope))
    ).one()
    incoming, outgoing = _one(ml[0]), _one(ml[1])
    asns = db.scalars(
        select(A).where(func.upper(A.supplier_name) == key, _asn_scope(scope))
        .order_by(A.created_at.desc()).limit(_ROW_CAP)
    ).all()
    return {
        "supplier": {
            "supplier_id": s.id,
            "supplier_name": s.supplier_name,
            "is_active": s.is_active,
        },
        "worst_signal": next(
            (c for c in ("BLACK", "RED", "YELLOW", "GREEN") if po_d[c.lower()] > 0), None
        ),
        "pos": po_d,
        "tasks": _task_dict(task_row),
        **_task_breakdowns(db, task_clause),
        "mails": {
            "incoming": incoming,
            "outgoing": outgoing,
            "unread": _one(ml[2]),
            "response_rate": round(incoming / outgoing, 2) if outgoing else None,
        },
        "asns": [
            {
                "id": a.id,
                "asn_no": a.asn_no,
                "supplier_po_no": a.supplier_po_no,
                "status": a.status,
                "status_label": a.status_label,
                "progress_percent": a.progress_percent,
                "carrier_name": a.carrier_name,
                "tracking_no": a.tracking_no,
                "eta": a.eta,
                "alert": a.alert,
            }
            for a in asns
        ],
        "pending_pos": _pending_po_rows(db, po_clause),
        "open_tasks": _open_task_rows(db, task_clause),
    }


def _customer_detail(
    db: Session, name: str, signal: str | None = None, scope: Optional[StaffScope] = None
) -> dict[str, Any]:
    """Per-customer drill-down: signal rollup + the actual PO lines (optionally
    narrowed to one signal — 'clicking the red count shows the red POs').
    A scoped user sees only their own lines (none → 404)."""
    key = (name or "").strip().upper()
    R = ProcurementRecord
    clause = (func.upper(R.customer_name) == key) & _po_scope(scope)
    if not key or not db.scalar(select(func.count(R.id)).where(clause)):
        raise HTTPException(404, "Customer not found")
    po_row = db.execute(select(*_po_measures()).where(clause)).one()
    po_d = _po_dict(po_row)
    nsup = db.scalar(select(func.count(func.distinct(R.supplier_name))).where(clause))
    sig = (signal or "").strip().upper() or None
    pending_clause = clause & (func.upper(func.coalesce(R.signal, "")) == sig) if sig else clause
    return {
        "customer_name": (name or "").strip(),
        "worst_signal": next(
            (c for c in ("BLACK", "RED", "YELLOW", "GREEN") if po_d[c.lower()] > 0), None
        ),
        "suppliers": _one(nsup),
        "pos": po_d,
        "signal_filter": sig,
        # Customers can exceed the default cap (500+ lines) — raise it so the
        # drill-down and its export are complete.
        "pending_pos": _pending_po_rows(db, pending_clause),
    }


def _signal_quantity_lines(
    db: Session, name: str, signal: str, scope: Optional[StaffScope] = None
) -> dict[str, Any]:
    """Customer + signal drill-down with quantities ("click the BLACK count →
    every BLACK line with buyer, supplier, PO and PO / GRN / invoiced / leftover
    quantities").

    Line selection matches the table's signal count exactly (pending lines whose
    signal equals ``signal``), so clicking "10" lists those same 10 lines.
    Quantities: PO qty = CRM PoQty (falls back to the line qty); GRN qty = CRM
    GrnQty; invoiced qty = quantity suppliers shipped against an invoice in
    submitted ASNs (drafts and cancelled ASNs excluded); leftover = PO qty −
    GRN qty (never below 0)."""
    key = (name or "").strip().upper()
    sig = (signal or "").strip().upper()
    if not key or not sig:
        raise HTTPException(422, "name and signal are required")
    R = ProcurementRecord
    own = _po_scope(scope)
    if not db.scalar(select(func.count(R.id)).where(func.upper(R.customer_name) == key, own)):
        raise HTTPException(404, "Customer not found")
    return {
        "customer_name": (name or "").strip(),
        **_quantity_lines(db, (func.upper(R.customer_name) == key) & own, sig),
    }


def _quantity_lines(db: Session, base: Any, sig: str) -> dict[str, Any]:
    """Pending lines matching ``base`` whose signal is ``sig``, with buyer and
    PO / GRN / invoiced / leftover quantities. Shared by the per-customer and
    the company-wide signal drill-downs."""
    R = ProcurementRecord
    clause = base & _pending_line_clause(R) & (func.upper(func.coalesce(R.signal, "")) == sig)
    recs = db.scalars(select(R).where(clause)).all()

    buyer_names = _buyer_names(db, {(r.owner_emp_code or "").strip() for r in recs})

    invoiced: dict[int, float] = {}
    ids = [r.id for r in recs]
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for rid, total in db.execute(
            select(AsnItem.procurement_record_id, func.sum(AsnItem.qty_shipped))
            .join(Asn, Asn.id == AsnItem.asn_id)
            .where(
                AsnItem.procurement_record_id.in_(chunk),
                func.coalesce(AsnItem.invoice_no, "") != "",
                func.upper(Asn.status).notin_(("DRAFT", "CANCELLED")),
            )
            .group_by(AsnItem.procurement_record_id)
        ).all():
            invoiced[rid] = float(total or 0)

    rows: list[dict[str, Any]] = []
    for r in recs:
        code = (r.owner_emp_code or "").strip() or None
        inv = invoiced.get(r.id, 0.0)
        rows.append({
            "procurement_record_id": r.id,
            "customer_name": r.customer_name,
            "buyer_name": buyer_names.get(code or "") or None,
            "buyer_emp_code": code,
            "supplier_name": r.supplier_name,
            "supplier_po_no": r.supplier_po_no,
            "material_name": r.material_name,
            "uom": r.uom,
            "signal": r.signal,
            **_qty_fields(r),
            "invoiced_qty": inv,
        })
    # Customer-wise → buyer-wise → supplier-wise → PO-wise.
    rows.sort(key=lambda x: (
        (x["customer_name"] or "").upper(),
        (x["buyer_name"] or x["buyer_emp_code"] or "~").upper(),
        (x["supplier_name"] or "").upper(),
        x["supplier_po_no"] or "",
        (x["material_name"] or "").upper(),
    ))

    def _total(k: str) -> float:
        return round(sum(x[k] or 0 for x in rows), 3)

    return {
        "signal": sig,
        "count": len(rows),
        "totals": {k: _total(k) for k in ("po_qty", "grn_qty", "invoiced_qty", "leftover_qty")},
        "rows": rows,
    }


# ── Company-wide signal drill-down ───────────────────────────────────────────
# Overview → "Overall PO signal mix" → click Black (420): the follow-up report
# for exactly those 420 lines, across every customer and supplier (lines with
# no customer included, so the list always equals the count). A `user` gets
# only their own lines, like every other workload view.
_SIGNALS = ("GREEN", "YELLOW", "RED", "BLACK")


def _clean_signal(signal: Optional[str]) -> str:
    sig = (signal or "").strip().upper()
    if sig not in _SIGNALS:
        raise HTTPException(422, f"signal must be one of {', '.join(_SIGNALS)}")
    return sig


def _overall_signal_detail(
    db: Session, signal: Optional[str], scope: Optional[StaffScope] = None
) -> dict[str, Any]:
    sig = _clean_signal(signal)
    R = ProcurementRecord
    own = _po_scope(scope)
    po_d = _po_dict(db.execute(select(*_po_measures()).where(own)).one())
    rows = _pending_po_rows(
        db, own & (func.upper(func.coalesce(R.signal, "")) == sig)
    )

    def _distinct(key: str) -> int:
        return len({(r.get(key) or "").strip().upper() for r in rows if (r.get(key) or "").strip()})

    return {
        "signal": sig,
        "pos": po_d,
        "count": len(rows),
        "suppliers": _distinct("supplier_name"),
        "customers": _distinct("customer_name"),
        "buyers": _distinct("buyer_emp_code"),
        "overdue": sum(1 for r in rows if (r["days_overdue"] or 0) > 0),
        "never_followed_up": sum(1 for r in rows if not r["followup_count"]),
        "followups": sum(r["followup_count"] for r in rows),
        "pending_pos": rows,
    }


@router.get("/workload/signal-detail")
def workload_signal_detail(
    signal: str, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> dict[str, Any]:
    return _overall_signal_detail(db, signal, scope)


@router.get("/workload/signal-detail/lines")
def workload_signal_lines(
    signal: str, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> dict[str, Any]:
    return {"customer_name": None, **_quantity_lines(db, _po_scope(scope), _clean_signal(signal))}


@router.get("/workload/customer-detail/signal-lines")
def workload_customer_signal_lines(
    name: str, signal: str = "BLACK", db: Session = Depends(get_db),
    scope: WorkloadScopeDep = None,
) -> dict[str, Any]:
    return _signal_quantity_lines(db, name, signal, scope)


def _check_own_user(scope: Optional[StaffScope], user_id: int) -> None:
    if scope is not None and user_id != scope.user_id:
        raise _deny_other()


@router.get("/workload/users/{user_id}")
def workload_user_detail(
    user_id: int, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> dict[str, Any]:
    _check_own_user(scope, user_id)
    return _user_detail(db, user_id)


@router.get("/workload/customer-detail")
def workload_customer_detail(
    name: str, signal: Optional[str] = None, db: Session = Depends(get_db),
    scope: WorkloadScopeDep = None,
) -> dict[str, Any]:
    return _customer_detail(db, name, signal, scope)


@router.get("/workload/suppliers/{supplier_id}")
def workload_supplier_detail(
    supplier_id: int, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> dict[str, Any]:
    return _supplier_detail(db, supplier_id, scope)


# ── Excel exports ────────────────────────────────────────────────────────────
def _fmt_cell(v: Any) -> Any:
    # Keep dates as real Excel dates (sortable/filterable); openpyxl can't
    # write timezone-aware datetimes, so drop the tz (values are UTC already).
    if isinstance(v, datetime) and v.tzinfo is not None:
        return v.replace(tzinfo=None)
    return v


def _add_sheet(wb: Any, title: str, headers: list[str], rows: list[list[Any]]) -> None:
    """One readable sheet: dark bold wrapped headers, frozen header row, filters,
    numbers right-aligned with thousands separators, real dates, text left-aligned,
    and column widths sized to the data (not just the first rows)."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(title=title[:31])
    ws.append(headers)
    thin = Side(style="thin", color="D0D5DD")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws.row_dimensions[1].height = 30
    for row in rows:
        ws.append([_fmt_cell(v) for v in row])

    kv = headers == ["Metric", "Value"]  # summary sheets: label / value pairs
    for xl_row in ws.iter_rows(min_row=2):
        for c in xl_row:
            v = c.value
            c.border = border
            if isinstance(v, datetime):
                c.number_format = "yyyy-mm-dd hh:mm" if (v.hour or v.minute) else "yyyy-mm-dd"
                c.alignment = Alignment(horizontal="left" if kv else "center", vertical="center")
            elif isinstance(v, date):
                c.number_format = "yyyy-mm-dd"
                c.alignment = Alignment(horizontal="left" if kv else "center", vertical="center")
            elif isinstance(v, bool):
                c.alignment = Alignment(horizontal="center", vertical="center")
            elif isinstance(v, (int, float)):
                c.number_format = "#,##0" if float(v).is_integer() else "#,##0.###"
                c.alignment = Alignment(horizontal="left" if kv else "right", vertical="center")
            else:
                c.alignment = Alignment(horizontal="left", vertical="center")
        if kv:
            xl_row[0].font = Font(bold=True)

    ws.freeze_panes = "A2"
    if rows and not kv:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

    def _shown(v: Any) -> int:
        if v is None:
            return 0
        if isinstance(v, datetime):
            return 16 if (v.hour or v.minute) else 10
        if isinstance(v, date):
            return 10
        if isinstance(v, float):
            return len(f"{v:,.3f}".rstrip("0").rstrip("."))
        if isinstance(v, int):
            return len(f"{v:,}")
        return len(str(v))

    for idx, h in enumerate(headers, start=1):
        # Header wraps onto 2 lines, so it needs about half its length.
        width = max(min(len(str(h)), 14) + 3, 10)
        for row in rows[:3000]:
            if idx - 1 < len(row):
                width = max(width, min(_shown(row[idx - 1]) + 3, 55))
        ws.column_dimensions[get_column_letter(idx)].width = width


def _signal_rows(p: dict[str, Any]) -> list[list[Any]]:
    return [["Green POs", p["green"]], ["Yellow POs", p["yellow"]],
            ["Red POs", p["red"]], ["Black POs", p["black"]],
            ["No signal", p.get("no_signal", 0)]]


def _workbook_bytes(wb: Any) -> bytes:
    # Drop openpyxl's default empty sheet.
    if "Sheet" in wb.sheetnames:
        del wb["Sheet"]
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _xlsx_response(data: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([data]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


_PENDING_PO_HEADERS = [
    "PO No", "Buyer", "Buyer Code", "Supplier", "Material", "Signal",
    "PO Qty", "GRN Qty", "Leftover Qty", "UOM", "Rate", "Stock", "PO Status",
    "Customer", "Customer PO No", "Customer PO Date", "PO Date",
    "Shipment Date", "Days Overdue", "Follow-ups", "Commitment Date", "Escalation",
]
_OPEN_TASK_HEADERS = [
    "Task", "Priority", "Status", "Signal", "Source", "Supplier", "PO No",
    "Due Date", "Days Overdue", "Progress %",
]


def _pending_po_sheet_rows(rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [r["supplier_po_no"], r.get("buyer_name"), r.get("buyer_emp_code"),
         r["supplier_name"], r["material_name"], r["signal"],
         r.get("po_qty"), r.get("grn_qty"), r.get("leftover_qty"), r["uom"],
         r.get("rate"), r.get("stock"), r["po_status"],
         r.get("customer_name"), r.get("customer_po_no"), r.get("customer_po_date"),
         r.get("supplier_date"),
         r["shipment_date"], r["days_overdue"],
         r["followup_count"], r["commitment_date"], r["escalation_level"]]
        for r in rows
    ]


# Customer workload export: the separate "PO No" column duplicated the tail of
# the long customer PO number, so the sheet keeps one "Customer PO No" column
# showing only its last 6 characters (as text, so leading zeros stay).
_CUSTOMER_PO_HEADERS = [h for h in _PENDING_PO_HEADERS if h != "PO No"]


def _short_po(value: Any) -> Optional[str]:
    s = "".join(str(value).split()) if value is not None else ""
    return s[-6:] if s else None


def _customer_po_sheet_rows(rows: list[dict[str, Any]]) -> list[list[Any]]:
    out = []
    for r, line in zip(rows, _pending_po_sheet_rows(rows)):
        line = line[1:]  # drop "PO No"
        i = _CUSTOMER_PO_HEADERS.index("Customer PO No")
        line[i] = _short_po(r.get("customer_po_no") or r.get("supplier_po_no"))
        out.append(line)
    return out


def _open_task_sheet_rows(rows: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [t["title"], t["priority"], t["status"], t["signal"], t["task_source"],
         t["supplier_name"], t["supplier_po_no"], t["due_date"], t["days_overdue"],
         t["progress_percent"]]
        for t in rows
    ]


@router.get("/workload/export")
def workload_export(
    db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> StreamingResponse:
    from openpyxl import Workbook

    data = workload_report(db=db, scope=scope)
    wb = Workbook()

    o = data["overall"]
    _add_sheet(wb, "Overview", ["Metric", "Value"], [
        ["Generated", o["generated_at"]],
        ["Internal users", o["internal_users"]],
        ["Active suppliers", o["suppliers_active"]],
        ["Active customers", o.get("customers_active", 0)],
        ["PO lines", o["pos"]["total"]],
        ["Pending POs", o["pos"]["pending"]],
        ["Overdue POs", o["pos"]["overdue"]],
        *_signal_rows(o["pos"]),
        ["Open tasks", o["tasks"]["open"]],
        ["Overdue tasks", o["tasks"]["overdue"]],
        ["Tasks done", o["tasks"]["done"]],
        ["Open escalations", o["tasks"]["escalations"]],
        ["Unassigned open tasks", o["unassigned_open_tasks"]],
        ["Unread inbound mail", o["unread_inbound"]],
        ["ASNs in transit", o["asns_in_transit"]],
    ])
    _add_sheet(
        wb, "Users",
        ["User", "Role", "Emp Code", "PO Lines", "Pending POs", "Overdue POs",
         "Green POs", "Yellow POs", "Red POs", "Black POs", "Open Tasks", "Overdue Tasks",
         "Due Today", "Done", "Open Escalations", "Last Login"],
        [
            [u["name"], u["role"], u["emp_code"], u["pos"]["total"], u["pos"]["pending"],
             u["pos"]["overdue"], u["pos"]["green"], u["pos"]["yellow"],
             u["pos"]["red"], u["pos"]["black"], u["tasks"]["open"],
             u["tasks"]["overdue"], u["tasks"]["due_today"], u["tasks"]["done"],
             u["tasks"]["escalations"], u["last_login_at"]]
            for u in data["users"]
        ],
    )
    _add_sheet(
        wb, "Suppliers",
        ["Supplier", "Worst Signal", "PO Lines", "Pending POs", "Overdue POs",
         "Green POs", "Yellow POs", "Red POs", "Black POs", "Avg Follow-ups", "Open Tasks", "Open Escalations",
         "Mail In", "Mail Out", "Unread", "ASNs", "In Transit", "Delivered"],
        [
            [s["supplier_name"], s["worst_signal"], s["pos"]["total"], s["pos"]["pending"],
             s["pos"]["overdue"], s["pos"]["green"], s["pos"]["yellow"],
             s["pos"]["red"], s["pos"]["black"],
             s["pos"]["avg_followups"], s["tasks"]["open"], s["tasks"]["escalations"],
             s["mails"]["incoming"], s["mails"]["outgoing"], s["mails"]["unread"],
             s["asns"]["total"], s["asns"]["in_transit"], s["asns"]["delivered"]]
            for s in data["suppliers"]
        ],
    )
    # Per client feedback (2026-07-20): no "Overdue" column here — the signal
    # split (Green/Yellow/Red/Black) is the language the client thinks in.
    _add_sheet(
        wb, "Customers",
        ["Customer", "Worst Signal", "Suppliers", "PO Lines", "Pending POs",
         "Green", "Yellow", "Red", "Black"],
        [
            [c["customer_name"], c["worst_signal"], c["suppliers"], c["pos"]["total"],
             c["pos"]["pending"], c["pos"]["green"],
             c["pos"]["yellow"], c["pos"]["red"], c["pos"]["black"]]
            for c in data.get("customers", [])
        ],
    )
    stamp = datetime.utcnow().strftime("%Y-%m-%d")
    return _xlsx_response(_workbook_bytes(wb), f"workload-report-{stamp}.xlsx")


def _entity_workbook(detail: dict[str, Any], summary_rows: list[list[Any]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    _add_sheet(wb, "Summary", ["Metric", "Value"], summary_rows)
    _add_sheet(wb, "Pending POs", _PENDING_PO_HEADERS,
               _pending_po_sheet_rows(detail["pending_pos"]))
    _add_sheet(wb, "Open Tasks", _OPEN_TASK_HEADERS,
               _open_task_sheet_rows(detail["open_tasks"]))
    if "asns" in detail:
        _add_sheet(
            wb, "Shipments",
            ["ASN", "PO No", "Status", "Progress %", "Carrier", "Tracking", "ETA", "Alert"],
            [
                [a["asn_no"], a["supplier_po_no"], a["status_label"] or a["status"],
                 a["progress_percent"], a["carrier_name"], a["tracking_no"],
                 a["eta"], "YES" if a["alert"] else ""]
                for a in detail["asns"]
            ],
        )
    return _workbook_bytes(wb)


@router.get("/workload/users/{user_id}/export")
def workload_user_export(
    user_id: int, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> StreamingResponse:
    _check_own_user(scope, user_id)
    d = _user_detail(db, user_id)
    u, p, t = d["user"], d["pos"], d["tasks"]
    rows = [
        ["User", u["name"]], ["Role", u["role"]], ["Emp code", u["emp_code"]],
        ["Generated", datetime.utcnow()],
        ["PO lines owned", p["total"]], ["Pending POs", p["pending"]],
        ["Overdue POs", p["overdue"]],
        *_signal_rows(p),
        ["Open tasks", t["open"]], ["Overdue tasks", t["overdue"]],
        ["Due today", t["due_today"]], ["Done", t["done"]],
        ["Open escalations", t["escalations"]],
        ["Avg task cycle (hours)", d["avg_cycle_hours"]],
    ]
    slug = "".join(ch for ch in (u["name"] or "user") if ch.isalnum() or ch in " -_").strip().replace(" ", "-")[:40]
    return _xlsx_response(_entity_workbook(d, rows), f"workload-{slug or 'user'}.xlsx")


def _add_quantity_sheet(wb: Any, q: dict[str, Any]) -> None:
    _add_sheet(
        wb, f'{q["signal"].title()} Quantities',
        ["Customer", "Buyer", "Buyer Code", "Supplier", "PO No.", "Material", "UOM",
         "PO Qty", "GRN Qty", "Leftover Qty (PO - GRN)", "Invoiced Qty (ASN)"],
        [[x["customer_name"], x["buyer_name"], x["buyer_emp_code"], x["supplier_name"],
          x["supplier_po_no"], x["material_name"], x["uom"], x["po_qty"], x["grn_qty"],
          x["leftover_qty"], x["invoiced_qty"]] for x in q["rows"]],
    )


@router.get("/workload/signal-detail/export")
def workload_signal_export(
    signal: str, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> StreamingResponse:
    from openpyxl import Workbook

    d = _overall_signal_detail(db, signal, scope)
    sig = d["signal"]
    wb = Workbook()
    _add_sheet(wb, "Summary", ["Metric", "Value"], [
        ["Report", f"{sig.title()} POs — follow-up report"],
        ["Generated", datetime.utcnow()],
        [f"{sig.title()} PO lines", d["count"]],
        ["Overdue (ship date passed)", d["overdue"]],
        ["Never followed up", d["never_followed_up"]],
        ["Follow-ups made", d["followups"]],
        ["Suppliers", d["suppliers"]], ["Customers", d["customers"]],
        ["Buyers", d["buyers"]],
        ["All pending POs", d["pos"]["pending"]],
        *_signal_rows(d["pos"]),
    ])
    _add_sheet(wb, f"{sig.title()} PO Lines", _PENDING_PO_HEADERS,
               _pending_po_sheet_rows(d["pending_pos"]))
    _add_quantity_sheet(wb, _quantity_lines(db, _po_scope(scope), sig))
    stamp = datetime.utcnow().strftime("%Y-%m-%d")
    return _xlsx_response(_workbook_bytes(wb), f"workload-{sig.lower()}-pos-{stamp}.xlsx")


@router.get("/workload/customer-detail/export")
def workload_customer_export(
    name: str, signal: Optional[str] = None, db: Session = Depends(get_db),
    scope: WorkloadScopeDep = None,
) -> StreamingResponse:
    from openpyxl import Workbook

    d = _customer_detail(db, name, signal, scope)
    p = d["pos"]
    wb = Workbook()
    _add_sheet(wb, "Summary", ["Metric", "Value"], [
        ["Customer", d["customer_name"]], ["Generated", datetime.utcnow()],
        ["Worst signal", d["worst_signal"]], ["Suppliers", d["suppliers"]],
        ["PO lines", p["total"]], ["Pending POs", p["pending"]],
        *_signal_rows(p),
        ["Signal filter", d["signal_filter"] or "ALL"],
    ])
    _add_sheet(wb, "PO Lines", _CUSTOMER_PO_HEADERS,
               _customer_po_sheet_rows(d["pending_pos"]))
    if d["signal_filter"]:
        _add_quantity_sheet(wb, _signal_quantity_lines(db, name, d["signal_filter"], scope))
    slug = "".join(
        ch for ch in (d["customer_name"] or "customer") if ch.isalnum() or ch in " -_"
    ).strip().replace(" ", "-")[:40]
    suffix = f"-{d['signal_filter'].lower()}" if d["signal_filter"] else ""
    return _xlsx_response(_workbook_bytes(wb), f"workload-{slug or 'customer'}{suffix}.xlsx")


@router.get("/workload/suppliers/{supplier_id}/export")
def workload_supplier_export(
    supplier_id: int, db: Session = Depends(get_db), scope: WorkloadScopeDep = None
) -> StreamingResponse:
    d = _supplier_detail(db, supplier_id, scope)
    s, p, t, m = d["supplier"], d["pos"], d["tasks"], d["mails"]
    rows = [
        ["Supplier", s["supplier_name"]], ["Generated", datetime.utcnow()],
        ["Worst signal", d["worst_signal"]],
        ["PO lines", p["total"]], ["Pending POs", p["pending"]],
        ["Overdue POs", p["overdue"]],
        *_signal_rows(p),
        ["Avg follow-ups per line", p["avg_followups"]],
        ["Open tasks", t["open"]], ["Open escalations", t["escalations"]],
        ["Mail incoming / outgoing", f'{m["incoming"]} / {m["outgoing"]}'],
        ["Unread inbound", m["unread"]],
        ["Reply rate (in/out)", m["response_rate"]],
        ["Shipments (total)", len(d["asns"])],
    ]
    slug = "".join(ch for ch in (s["supplier_name"] or "supplier") if ch.isalnum() or ch in " -_").strip().replace(" ", "-")[:40]
    return _xlsx_response(_entity_workbook(d, rows), f"workload-{slug or 'supplier'}.xlsx")
