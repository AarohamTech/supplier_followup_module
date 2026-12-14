"""Call Recording Sync ("callsync") → H-Connect.

`upsert_call` stores one recorded call and the tasks the AI found in it, called
from `PUT /api/bridge/calls/{external_ref}` (`routers/bridge_calls.py`). The
contract is HCONNECT_HANDOFF.md §3. The rules that matter:

* The call is keyed on `(external_system, external_ref)`; every resend updates it.
* Each task is keyed on its own `external_ref` (`CALL-1234-T1`) and assigned to
  the person who made the call, by "Call assistant (AI)", status TODO — on
  creation only. After that people own status, assignee and progress.
* A resend refreshes a task's title, description, priority and due date only
  while the task is still TODO and nobody has edited those four fields (they
  still equal what callsync sent last time, kept in `bridge_calls.tasks_json`).
* A task missing from a later push is never deleted.

The caller commits: the call and all its tasks land in one transaction.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models.bridge_call import BridgeCall
from ..models.communication_task import CommunicationTask
from ..schemas.callsync import BridgeCallIn, CallTaskIn
from . import bridge_service
from . import task_collaboration_service as collab

SYSTEM = "callsync"
ASSIGNED_BY = "Call assistant (AI)"
#: Tasks from calls are their own source, so the board can badge and filter them.
TASK_SOURCE = "CALL"

#: The four task fields callsync may still refresh on a resend.
_REFRESHABLE = ("title", "description", "priority", "due_date")


def _utc_naive(value: datetime | None) -> datetime | None:
    """Timestamps are stored as naive UTC, like the rest of the schema."""
    if value is None:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _due(value: date | None) -> datetime | None:
    """A due *date* becomes the end of that day in India (23:59 IST = 18:29 UTC),
    so a task due today is not shown as overdue from the morning."""
    if value is None:
        return None
    return datetime(value.year, value.month, value.day, 18, 29)


def _task_fields(t: CallTaskIn) -> dict[str, Any]:
    return {
        "title": t.title.strip(),
        "description": (t.description or "").strip() or None,
        "priority": t.priority,
        "due_date": _due(t.due_date),
    }


def _sent_fields(entry: dict | None) -> dict[str, Any] | None:
    """What we stored for this task last time, in the same shape as `_task_fields`."""
    if not entry:
        return None
    due = entry.get("due_date")
    return {
        "title": (entry.get("title") or "").strip(),
        "description": (entry.get("description") or "").strip() or None,
        "priority": entry.get("priority"),
        "due_date": _due(date.fromisoformat(due)) if due else None,
    }


def _untouched(task: CommunicationTask, sent: dict[str, Any] | None) -> bool:
    """True when nobody here has changed the task since callsync last sent it."""
    if sent is None or (task.status or "").upper() != "TODO":
        return False
    return all(getattr(task, f) == sent[f] for f in _REFRESHABLE)


def find_call(db: Session, external_ref: str) -> BridgeCall | None:
    return db.scalars(
        select(BridgeCall).where(
            BridgeCall.external_system == SYSTEM, BridgeCall.external_ref == external_ref
        )
    ).first()


def upsert_call(db: Session, payload: BridgeCallIn) -> dict[str, Any]:
    """Create or update the call and its tasks. Returns the response body.

    Flushes but does not commit — the router commits once, so the call and all
    of its tasks are stored together or not at all.
    """
    owner = payload.owner
    assignee_id, assignee_name = bridge_service._resolve_assignee(
        db,
        {
            "followup_user_id": owner.hconnect_user_id,
            "email": owner.email,
            "display_name": owner.display_name or owner.username,
        }
        if owner
        else None,
    )
    unmapped = assignee_id is None

    call = find_call(db, payload.external_ref)
    created = call is None
    previous = {e.get("external_ref"): e for e in ((call.tasks_json if call else None) or [])}
    if created:
        call = BridgeCall(external_system=SYSTEM, external_ref=payload.external_ref)
        db.add(call)

    c = payload.call
    # Like task assignees: an owner can be filled in or changed, never cleared —
    # a later push from an old app version (owner null) must not hide the call
    # from the person who made it.
    if assignee_id is not None or call.owner_user_id is None:
        call.owner_user_id = assignee_id
        call.owner_name = assignee_name or (
            (owner.display_name or owner.username or owner.email) if owner else None
        ) or call.owner_name
        call.owner_email = (owner.email if owner else None) or call.owner_email
    call.contact_name = c.contact_name
    call.phone_number = c.phone_number
    call.direction = c.direction
    call.started_at = _utc_naive(c.started_at)
    call.duration_sec = c.duration_sec
    call.received_at = _utc_naive(c.received_at)
    call.summary = payload.summary or None
    call.contact_mood = payload.contact_mood
    call.complaint = payload.complaint
    call.escalation_risk = payload.escalation_risk
    call.mood_reason = payload.mood_reason or None
    call.sentiment_json = payload.sentiment.model_dump() if payload.sentiment else None
    t = payload.transcript
    call.transcript_language = t.language if t else None
    call.transcript_text = (t.text or None) if t else None
    call.transcript_truncated = bool(t and t.truncated)
    call.generated_by = payload.generated_by
    # Merge, never drop: a task left out of this push keeps its last-sent entry.
    merged = dict(previous)
    for task_in in payload.tasks:
        merged[task_in.external_ref] = task_in.model_dump(mode="json")
    call.tasks_json = list(merged.values())
    db.flush()  # call.id for the tasks below

    out_tasks: list[dict[str, Any]] = []
    for task_in in payload.tasks:
        fields = _task_fields(task_in)
        task = bridge_service.find_external_task(
            db, external_system=SYSTEM, external_ref=task_in.external_ref
        )
        task_created = task is None
        if task_created:
            task = CommunicationTask(
                external_system=SYSTEM,
                external_ref=task_in.external_ref,
                task_source=TASK_SOURCE,
                status="TODO",
                progress_percent=0,
                assigned_by=ASSIGNED_BY,
                assigned_to_user_id=assignee_id,
                assigned_to=assignee_name,
                assigned_at=datetime.utcnow() if assignee_id else None,
                supplier_name=None,
                watchers=[],
                **fields,
            )
            task.signal = bridge_service._signal_for(task.priority)
            db.add(task)
        else:
            if _untouched(task, _sent_fields(previous.get(task_in.external_ref))):
                for k, v in fields.items():
                    setattr(task, k, v)
                task.signal = bridge_service._signal_for(task.priority)
            # An owner that did not resolve before may resolve now (e.g. the
            # phone was updated). Fill an empty assignee; never replace one.
            if task.assigned_to_user_id is None and assignee_id is not None:
                task.assigned_to_user_id = assignee_id
                task.assigned_to = assignee_name
                task.assigned_at = datetime.utcnow()

        # AI provenance is callsync's to keep current.
        task.bridge_call_id = call.id
        task.ai_confidence = task_in.confidence
        task.ai_evidence = task_in.evidence or None
        task.ai_review_suggested = task_in.review_suggested
        db.flush()

        if task_created:
            collab.log_activity(
                db,
                task_id=task.id,
                activity_type="CREATED",
                new_value=task.title,
                created_by=ASSIGNED_BY,
            )
        out_tasks.append(
            {"external_ref": task_in.external_ref, "task_id": task.id, "created": task_created}
        )

    return {
        "call_id": call.id,
        "created": created,
        "tasks": out_tasks,
        "unmapped_owner": unmapped,
    }


def source_call_info(call: BridgeCall) -> dict[str, Any]:
    """The short call summary inlined on CALL tasks (`source_call`)."""
    return {
        "call_id": call.id,
        "external_ref": call.external_ref,
        "contact_name": call.contact_name,
        "phone_number": call.phone_number,
        # Aware, so it serialises with "Z" (stored naive UTC).
        "started_at": call.started_at.replace(tzinfo=timezone.utc) if call.started_at else None,
        "summary": call.summary,
        "contact_mood": call.contact_mood,
        "complaint": bool(call.complaint),
        "escalation_risk": call.escalation_risk,
    }


def attach_source_calls(db: Session, tasks: list[CommunicationTask]) -> None:
    """Set a transient `source_call` on every CALL task, in one query."""
    ids = {t.bridge_call_id for t in tasks if t.bridge_call_id}
    if not ids:
        return
    calls = {c.id: c for c in db.scalars(select(BridgeCall).where(BridgeCall.id.in_(ids)))}
    for t in tasks:
        call = calls.get(t.bridge_call_id) if t.bridge_call_id else None
        if call is not None:
            t.source_call = source_call_info(call)
