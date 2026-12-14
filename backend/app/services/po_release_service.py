"""PO release gate: an employee releases a new CRM PO before the supplier sees it.

Unit of release is the vendor PO: one supplier + ``po_short_ref`` (the Vendor PO
No.), or the CRM counter when a line has no ref. Every line of that PO shares one
decision, so a line the CRM adds later to a released PO is released with it.

Lifecycle per line (``procurement_records.release_status``):
  NULL      line from before the gate went live; visible as before
  PENDING   new from the CRM API; waits for release
  RELEASED  an employee released the PO
  ON_HOLD   an employee held it back, with a reason; can be released later

Only CRM-approved lines reach the approval list: a line still NOT APPROVED in the
CRM is not in the gate yet. Once the CRM approves it, the owner is notified.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from ..models.app_setting import AppSetting
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.supplier_email import SupplierEmail
from ..models.user import User
from . import notification_service as notif
from .po_open_lines import open_line_clause
from .po_visibility import (
    RELEASE_ON_HOLD,
    RELEASE_PENDING,
    RELEASED,
    crm_approved_clause,
)

log = logging.getLogger(__name__)

R = ProcurementRecord
GATE_KEY = "po_release_gate_v1"
STATUSES = (RELEASE_PENDING, RELEASE_ON_HOLD, RELEASED)


class ReleaseError(ValueError):
    pass


def _key_name(name: str | None) -> str:
    return (name or "").strip().upper()


def po_ref(rec: ProcurementRecord) -> str:
    return (rec.po_short_ref or rec.supplier_po_no or "").strip()


def group_key(rec: ProcurementRecord) -> str:
    return f"{_key_name(rec.supplier_name)}|{po_ref(rec)}"


def split_key(key: str) -> tuple[str, str]:
    name, _, ref = key.partition("|")
    if not name or not ref:
        raise ReleaseError(f"Unknown PO {key}")
    return name, ref


def _group_clause(supplier_key: str, ref: str):
    return and_(
        func.upper(func.trim(R.supplier_name)) == supplier_key,
        or_(R.po_short_ref == ref, and_(R.po_short_ref.is_(None), R.supplier_po_no == ref)),
    )


# ── Go-live ───────────────────────────────────────────────────────────────────
def ensure_gate_ready(db: Session) -> bool:
    """One-time switch-on per company schema. Lines already in the system stay
    visible (NULL), except those the CRM has not approved yet: no supplier has
    seen them, so they wait for release like any new PO. Returns True if it ran."""
    if db.get(AppSetting, GATE_KEY) is not None:
        return False
    n = db.execute(
        update(R)
        .where(R.release_status.is_(None), ~crm_approved_clause(R))
        .values(release_status=RELEASE_PENDING)
        .execution_options(synchronize_session=False)
    ).rowcount
    db.add(AppSetting(key=GATE_KEY, value={"ready_at": datetime.utcnow().isoformat(), "held_back": n}))
    db.commit()
    log.info("[po-release] gate switched on; %s unapproved line(s) set to PENDING", n)
    return True


# ── After every CRM sync ──────────────────────────────────────────────────────
def sync_pending(db: Session, *, notify: bool = True) -> dict[str, int]:
    """Settle PENDING lines that are CRM-approved:

    * a line whose PO is already visible to the supplier (another line released,
      or from before the gate) is released automatically;
    * a PO reaching the gate for the first time notifies its owner once.
    """
    ensure_gate_ready(db)
    pending = db.scalars(
        select(R).where(R.release_status == RELEASE_PENDING, crm_approved_clause(R), open_line_clause())
    ).all()
    groups: dict[str, list[ProcurementRecord]] = defaultdict(list)
    for r in pending:
        if po_ref(r):
            groups[group_key(r)].append(r)

    now = datetime.utcnow()
    auto = 0
    announced: list[list[ProcurementRecord]] = []
    for key, lines in groups.items():
        name, ref = split_key(key)
        shown = db.scalar(
            select(func.count(R.id)).where(
                _group_clause(name, ref),
                crm_approved_clause(R),
                or_(R.release_status == RELEASED,
                    and_(R.release_status.is_(None), R.delisted_at.is_(None))),
            )
        )
        if shown:
            for r in lines:
                r.release_status = RELEASED
                r.release_decided_by = "Auto: PO already released"
                r.release_decided_at = now
            auto += len(lines)
            continue
        fresh = [r for r in lines if r.release_requested_at is None]
        for r in lines:
            r.release_requested_at = r.release_requested_at or now
        if fresh and len(fresh) == len(lines):
            announced.append(lines)
    db.commit()

    if notify:
        for lines in announced:
            first = lines[0]
            notif.safe(
                notif.notify_po_owners, db,
                supplier_po_no=first.supplier_po_no,
                type="PO_RELEASE_APPROVAL",
                title=f"New PO waiting for release: {po_ref(first)}",
                body=f"{first.supplier_name}: {len(lines)} line(s). The supplier sees it after you release it.",
                link="/po-approvals",
            )
    return {"auto_released": auto, "announced": len(announced)}


# ── List ──────────────────────────────────────────────────────────────────────
def _num(v: Any) -> float | None:
    return float(v) if v is not None else None


def _day(v: Any):
    if v is None:
        return None
    return v.date() if isinstance(v, datetime) else v


def _group_out(key: str, lines: list[ProcurementRecord]) -> dict[str, Any]:
    first = lines[0]
    statuses = {r.release_status for r in lines}
    status = RELEASE_ON_HOLD if RELEASE_ON_HOLD in statuses else (
        RELEASE_PENDING if RELEASE_PENDING in statuses else RELEASED)
    decided = max((r for r in lines if r.release_decided_at), key=lambda r: r.release_decided_at, default=None)
    needs = [_day(r.shipment_date) for r in lines if r.shipment_date]
    value = sum(float(r.rate or 0) * float(r.qty or 0) for r in lines if r.rate and r.qty)
    signals = {(r.signal or "").upper() for r in lines}
    worst = next((s for s in ("BLACK", "RED", "YELLOW", "GREEN") if s in signals), None)
    return {
        "key": key,
        "supplier_name": first.supplier_name,
        "po_ref": po_ref(first),
        "supplier_po_nos": sorted({r.supplier_po_no for r in lines if r.supplier_po_no}),
        "customer_name": next((r.customer_name for r in lines if r.customer_name), None),
        "owner_emp_code": next((r.owner_emp_code for r in lines if r.owner_emp_code), None),
        "po_date": next((r.po_date for r in lines if r.po_date), None),
        "earliest_need": min(needs) if needs else None,
        "value": round(value, 2) if value else None,
        "signal": worst,
        "status": status,
        "requested_at": min((r.release_requested_at or r.created_at for r in lines), default=None),
        "decided_by": decided.release_decided_by if decided else None,
        "decided_at": decided.release_decided_at if decided else None,
        "reason": next((r.release_reason for r in lines if r.release_reason and r.release_status == RELEASE_ON_HOLD), None),
        "lines": [
            {
                "id": r.id,
                "material_name": r.material_name,
                "crm_no": r.crm_no,
                "qty": _num(r.qty),
                "uom": r.uom,
                "rate": _num(r.rate),
                "need_date": _day(r.shipment_date),
                "signal": r.signal,
            }
            for r in sorted(lines, key=lambda x: (x.material_name or "", x.id))
        ],
    }


def _attach_created_by(db: Session, items: list[dict[str, Any]]) -> None:
    """``created_by``: the name of the employee who owns (created) the PO in the
    CRM, resolved from owner_emp_code; falls back to the code itself."""
    codes = {g["owner_emp_code"] for g in items if g["owner_emp_code"]}
    names: dict[str, str] = {}
    if codes:
        for code, full_name, username, email in db.execute(
            select(User.emp_code, User.full_name, User.username, User.email).where(User.emp_code.in_(codes))
        ).all():
            # Several accounts can share an emp_code; prefer one with a real name.
            if full_name or code not in names:
                names[code] = full_name or username or email
    for g in items:
        code = g["owner_emp_code"]
        g["created_by"] = names.get(code, code) if code else None


def _attach_email_mapping(db: Session, items: list[dict[str, Any]]) -> None:
    """``email_mapped`` / ``supplier_emails``: read-only view of Email Master.

    The supplier is matched by name exactly as the follow-up mailer finds its
    recipients (``po_followup_service``): upper-cased name to SupplierMaster,
    then that supplier's active ``supplier_emails`` rows. Every To address of
    every active row is listed, de-duplicated. Two queries for the whole page."""
    names = {_key_name(g["supplier_name"]) for g in items if _key_name(g["supplier_name"])}
    master_by_name: dict[str, int] = {}
    if names:
        for sid, sname in db.execute(
            select(SupplierMaster.id, SupplierMaster.supplier_name)
            .where(func.upper(SupplierMaster.supplier_name).in_(names))
            .order_by(SupplierMaster.id)
        ).all():
            master_by_name.setdefault(_key_name(sname), sid)
    mapped: set[int] = set()
    emails_by_id: dict[int, list[str]] = defaultdict(list)
    if master_by_name:
        for m in db.scalars(
            select(SupplierEmail)
            .where(SupplierEmail.supplier_id.in_(set(master_by_name.values())),
                   SupplierEmail.is_active.is_(True))
            .order_by(SupplierEmail.id)
        ).all():
            mapped.add(m.supplier_id)
            seen = {e.lower() for e in emails_by_id[m.supplier_id]}
            for e in m.to_emails or []:
                e = (e or "").strip()
                if e and e.lower() not in seen:
                    seen.add(e.lower())
                    emails_by_id[m.supplier_id].append(e)
    for g in items:
        sid = master_by_name.get(_key_name(g["supplier_name"]))
        g["email_mapped"] = sid in mapped
        g["supplier_emails"] = list(emails_by_id.get(sid, [])) if sid in mapped else []


def list_groups(db: Session, scope_conds: Iterable[Any], *, status: str, search: str | None,
                limit: int = 300) -> dict[str, Any]:
    """CRM-approved, open lines in the gate, grouped by vendor PO."""
    stmt = select(R).where(
        R.release_status.in_(STATUSES), crm_approved_clause(R), open_line_clause(), *scope_conds
    )
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(or_(R.supplier_name.ilike(like), R.po_short_ref.ilike(like),
                              R.supplier_po_no.ilike(like), R.material_name.ilike(like),
                              R.customer_name.ilike(like)))
    groups: dict[str, list[ProcurementRecord]] = defaultdict(list)
    for r in db.scalars(stmt).all():
        if po_ref(r):
            groups[group_key(r)].append(r)
    items = [_group_out(k, v) for k, v in groups.items()]
    _attach_created_by(db, items)
    counts = {s: 0 for s in STATUSES}
    for g in items:
        counts[g["status"]] += 1
    items = [g for g in items if g["status"] == status]
    if status == RELEASE_PENDING:
        items.sort(key=lambda g: (g["requested_at"] or datetime.min))
    else:
        items.sort(key=lambda g: (g["decided_at"] or datetime.min), reverse=True)
    items = items[:limit]
    _attach_email_mapping(db, items)
    return {"items": items, "counts": counts}


# ── Decide ────────────────────────────────────────────────────────────────────
def group_lines(db: Session, key: str, scope_conds: Iterable[Any] = ()) -> list[ProcurementRecord]:
    name, ref = split_key(key)
    return list(db.scalars(select(R).where(_group_clause(name, ref), *scope_conds)).all())


def release(db: Session, key: str, *, user: User, scope_conds: Iterable[Any] = ()) -> list[ProcurementRecord]:
    lines = [r for r in group_lines(db, key, scope_conds)
             if r.release_status in (RELEASE_PENDING, RELEASE_ON_HOLD)]
    if not lines:
        raise ReleaseError(f"PO {split_key(key)[1]} has nothing waiting for release")
    now = datetime.utcnow()
    for r in lines:
        r.release_status = RELEASED
        r.release_decided_by_user_id = user.id
        r.release_decided_by = user.email
        r.release_decided_at = now
        r.release_reason = None
    return lines


def hold(db: Session, key: str, *, user: User, reason: str, scope_conds: Iterable[Any] = ()) -> list[ProcurementRecord]:
    reason = (reason or "").strip()
    if not reason:
        raise ReleaseError("A reason is required to hold a PO")
    lines = [r for r in group_lines(db, key, scope_conds) if r.release_status == RELEASE_PENDING]
    if not lines:
        raise ReleaseError(f"PO {split_key(key)[1]} is not waiting for release")
    now = datetime.utcnow()
    for r in lines:
        r.release_status = RELEASE_ON_HOLD
        r.release_decided_by_user_id = user.id
        r.release_decided_by = user.email
        r.release_decided_at = now
        r.release_reason = reason[:500]
    return lines


def notify_supplier_released(db: Session, lines: list[ProcurementRecord]) -> None:
    visible = [r for r in lines if r.supplier_po_no]
    if not visible:
        return
    first = visible[0]
    supplier_id = db.scalar(
        select(SupplierMaster.id).where(func.upper(func.trim(SupplierMaster.supplier_name)) == _key_name(first.supplier_name))
    )
    notif.safe(
        notif.notify_supplier, db, supplier_id,
        type="PO_RELEASED",
        title=f"New purchase order: {po_ref(first)}",
        body=f"{len(visible)} line(s) are ready for your commitment dates.",
        link=f"/portal/pos/{first.supplier_po_no}",
        supplier_id=supplier_id,
        supplier_po_no=first.supplier_po_no,
    )
