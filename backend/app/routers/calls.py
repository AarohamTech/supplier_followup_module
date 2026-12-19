"""`/api/calls`: the recorded calls Call Recording Sync has pushed in.

Backs the Calls page for staff (`/calls`) and employees (`/eportal/calls`).
Who sees what (client rule 2026-12-19): **everyone, admins included, sees only
the calls they made.** Nobody gets a company-wide view.

`DELETE /api/calls/{id}` deletes a call and the tasks it created; the person who
made the call or an admin may do it. Deleted calls never show again.

Supplier accounts are refused. The company is the caller's, from the JWT, like
every other signed-in route.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.orm import Session, defer

from ..database import get_db
from ..models.bridge_call import BridgeCall
from ..models.communication_task import CommunicationTask
from ..models.user import User
from ..services import callsync_service
from .me_tasks import get_current_internal_user

router = APIRouter(prefix="/api/calls", tags=["calls"])

# IST is fixed UTC+5:30 (no DST); "today" and "this week" are Indian days.
_IST = timedelta(hours=5, minutes=30)


def _sees_all(user: User) -> bool:
    """Nobody sees other people's calls (client rule 2026-12-19). Kept as one
    switch so the list, detail and phone APIs stay in step."""
    return False


def _when():
    """When the call happened: the phone's start time, else when it arrived."""
    return func.coalesce(BridgeCall.started_at, BridgeCall.received_at, BridgeCall.created_at)


def _has_task():
    return exists().where(CommunicationTask.bridge_call_id == BridgeCall.id)


_VIEWS = {
    "all": None,
    "complaints": lambda: BridgeCall.complaint.is_(True),
    "high_risk": lambda: BridgeCall.escalation_risk == "high",
    "has_tasks": _has_task,
}


def _filters(user: User, owner_user_id: Optional[int], q: Optional[str], days: Optional[int]) -> list:
    conds: list = [BridgeCall.deleted_at.is_(None)]
    if not _sees_all(user):
        conds.append(BridgeCall.owner_user_id == user.id)
    elif owner_user_id is not None:
        conds.append(BridgeCall.owner_user_id == owner_user_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(
            or_(
                BridgeCall.contact_name.ilike(like),
                BridgeCall.phone_number.ilike(like),
                BridgeCall.summary.ilike(like),
                BridgeCall.owner_name.ilike(like),
            )
        )
    if days:
        conds.append(_when() >= datetime.utcnow() - timedelta(days=days))
    return conds


def _iso(value: datetime | None) -> str | None:
    """Stored times are naive UTC; say so, or browsers read them as local time."""
    return f"{value.isoformat()}Z" if value else None


def _row(c: BridgeCall, task_count: int) -> dict[str, Any]:
    return {
        "id": c.id,
        "external_ref": c.external_ref,
        "owner_user_id": c.owner_user_id,
        "owner_name": c.owner_name,
        "contact_name": c.contact_name,
        "phone_number": c.phone_number,
        "direction": c.direction,
        "started_at": _iso(c.started_at or c.received_at or c.created_at),
        "duration_sec": c.duration_sec,
        "title": c.title,
        "summary": c.summary,
        "contact_mood": c.contact_mood,
        "complaint": bool(c.complaint),
        "escalation_risk": c.escalation_risk,
        "sentiment": c.sentiment_json,
        "task_count": task_count,
    }


def _task_counts(db: Session, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    rows = db.execute(
        select(CommunicationTask.bridge_call_id, func.count(CommunicationTask.id))
        .where(CommunicationTask.bridge_call_id.in_(ids))
        .group_by(CommunicationTask.bridge_call_id)
    ).all()
    return {cid: int(n) for cid, n in rows}


@router.get("")
def list_calls(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
    view: Literal["all", "complaints", "high_risk", "has_tasks"] = Query(default="all"),
    owner_user_id: Optional[int] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=100),
    days: Optional[int] = Query(default=None, ge=1, le=3650),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Calls newest first, plus the counts for the header and the tabs.

    `view` narrows the list only; the stats and tab counts cover everything the
    caller may see after the person, search and date filters.
    """
    conds = _filters(user, owner_user_id, q, days)

    now_ist = datetime.utcnow() + _IST
    today_start = now_ist.replace(hour=0, minute=0, second=0, microsecond=0) - _IST
    week_start = today_start - timedelta(days=6)

    def n(cond):
        return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

    agg = db.execute(
        select(
            func.count(BridgeCall.id),
            n(_when() >= today_start),
            n(_when() >= week_start),
            n(BridgeCall.complaint.is_(True)),
            n(BridgeCall.escalation_risk == "high"),
            n(_has_task()),
        ).where(*conds)
    ).one()
    total_tasks = db.scalar(
        select(func.count(CommunicationTask.id)).where(
            CommunicationTask.bridge_call_id.in_(select(BridgeCall.id).where(*conds))
        )
    ) or 0
    calls_n, today_n, week_n, complaints_n, high_n, with_tasks_n = (int(v or 0) for v in agg)

    view_conds = list(conds)
    if _VIEWS[view] is not None:
        view_conds.append(_VIEWS[view]())
    total = {"all": calls_n, "complaints": complaints_n, "high_risk": high_n, "has_tasks": with_tasks_n}[view]

    page = list(
        db.scalars(
            select(BridgeCall)
            # The list never shows the transcript or the raw task list.
            .options(defer(BridgeCall.transcript_text), defer(BridgeCall.tasks_json),
                     defer(BridgeCall.transcript_turns))
            .where(*view_conds)
            .order_by(_when().desc(), BridgeCall.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    counts = _task_counts(db, [c.id for c in page])
    return {
        "items": [_row(c, counts.get(c.id, 0)) for c in page],
        "total": total,
        "stats": {
            "calls": calls_n,
            "today": today_n,
            "week": week_n,
            "tasks": int(total_tasks),
            "complaints": complaints_n,
        },
        "tabs": {"all": calls_n, "complaints": complaints_n, "high_risk": high_n, "has_tasks": with_tasks_n},
        "can_see_all": _sees_all(user),
    }


@router.get("/owners")
def call_owners(
    user: User = Depends(get_current_internal_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """People who have calls, for the managers' person filter."""
    if not _sees_all(user):
        return []
    rows = db.execute(
        select(BridgeCall.owner_user_id, BridgeCall.owner_name, func.count(BridgeCall.id))
        .where(BridgeCall.owner_user_id.isnot(None), BridgeCall.deleted_at.is_(None))
        .group_by(BridgeCall.owner_user_id, BridgeCall.owner_name)
    ).all()
    merged: dict[int, dict[str, Any]] = {}
    for uid, name, n in rows:
        entry = merged.setdefault(uid, {"id": uid, "name": name or f"user#{uid}", "calls": 0})
        entry["calls"] += int(n)
    return sorted(merged.values(), key=lambda e: (e["name"] or "").lower())


def visible_call_or_404(db: Session, user: User, call_id: int) -> BridgeCall:
    call = db.get(BridgeCall, call_id)
    if (
        call is None
        or call.deleted_at is not None
        or (not _sees_all(user) and call.owner_user_id != user.id)
    ):
        raise HTTPException(404, "Call not found")
    return call


@router.delete("/{call_id}")
def delete_call(
    call_id: int,
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a call and the tasks it created (owner or admin)."""
    call = db.get(BridgeCall, call_id)
    if call is None or call.deleted_at is not None:
        raise HTTPException(404, "Call not found")
    if not callsync_service.can_delete_call(user, call):
        # Someone else's call: don't reveal that it exists.
        raise HTTPException(404, "Call not found")
    tasks = callsync_service.delete_call(db, call, user)
    return {"ok": True, "id": call_id, "tasks_deleted": tasks}


@router.get("/{call_id}")
def get_call(
    call_id: int,
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One call with its transcript and the live state of its tasks."""
    call = visible_call_or_404(db, user, call_id)
    tasks = db.scalars(
        select(CommunicationTask)
        .where(CommunicationTask.bridge_call_id == call.id)
        .order_by(CommunicationTask.external_ref, CommunicationTask.id)
    ).all()
    out = _row(call, len(tasks))
    out.update(
        {
            "owner_email": call.owner_email,
            "received_at": _iso(call.received_at),
            "mood_reason": call.mood_reason,
            "transcript": {
                "language": call.transcript_language,
                "text": call.transcript_text,
                "truncated": bool(call.transcript_truncated),
                "turns": call.transcript_turns or [],
            },
            "summary_points": call.summary_points or [],
            "decisions": call.decisions or [],
            "supplier_name": call.supplier_name,
            "po_number": call.po_number,
            "generated_by": call.generated_by,
            "tasks": [
                {
                    "id": t.id,
                    "external_ref": t.external_ref,
                    "title": t.title,
                    "description": t.description,
                    "status": t.status,
                    "priority": t.priority,
                    "due_date": _iso(t.due_date),
                    "assigned_to": t.assigned_to,
                    "progress_percent": t.progress_percent,
                    "ai_confidence": t.ai_confidence,
                    "ai_evidence": t.ai_evidence,
                    "ai_review_suggested": bool(t.ai_review_suggested),
                }
                for t in tasks
            ],
        }
    )
    return out
