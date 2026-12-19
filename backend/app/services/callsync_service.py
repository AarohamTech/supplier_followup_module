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
* Linking (HELI-style hints from the AI): a task whose `assignee_hint` names
  exactly one H-Connect user goes to that person on creation, with the call's
  owner as a watcher; otherwise the owner keeps it. `po_hint` / `supplier_hint`
  fill a task's PO and supplier while nobody has set them. The call itself gets
  the first PO found, unless a person already linked (or unlinked) one.
* Speaker turns, title, summary points and decisions are stored as sent and
  replaced by a resend, like the summary.

The caller commits: the call and all its tasks land in one transaction.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from ..models.bridge_call import BridgeCall
from ..models.communication_task import CommunicationTask
from ..models.customer_mail import CustomerMail
from ..models.task_collaboration import TaskActivityLog, TaskComment
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster as Supplier
from ..models.user import User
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


def match_user(db: Session, hint: str, owner_id: int | None) -> tuple[int, str] | None:
    """The one active staff/employee account a spoken name refers to, or None.

    Tried in order: full name or username, then first name alone. Only a
    single match counts: "Prasad" with two Prasads stays with the owner rather
    than guess. Limited to the owner's company when the owner has one.
    """
    key = " ".join((hint or "").split()).casefold()
    if not key:
        return None
    stmt = select(User).where(User.is_active.is_(True), User.supplier_id.is_(None))
    owner = db.get(User, owner_id) if owner_id else None
    if owner is not None and owner.company_id is not None:
        stmt = stmt.where(or_(User.company_id == owner.company_id, User.company_id.is_(None)))
    users = list(db.scalars(stmt))

    def full(u: User) -> str:
        return " ".join((u.full_name or "").split()).casefold()

    exact = [u for u in users if key in (full(u), (u.username or "").casefold())]
    if not exact and " " not in key:
        exact = [u for u in users if full(u).split(" ")[:1] == [key]]
    if len(exact) != 1:
        return None
    return exact[0].id, bridge_service.assign.display_name(exact[0])


def match_po(db: Session, hint: str) -> ProcurementRecord | None:
    """The PO line a spoken PO number refers to (supplier PO no. or short ref)."""
    key = (hint or "").strip().lstrip("#").strip().upper()
    if not key:
        return None
    R = ProcurementRecord
    return db.scalars(
        select(R)
        .where(or_(func.upper(R.supplier_po_no) == key, func.upper(R.po_short_ref) == key))
        .order_by(R.id)
        .limit(1)
    ).first()


def match_supplier(db: Session, hint: str) -> str | None:
    """The supplier a spoken name refers to: the exact name, else the only
    supplier whose name contains it (4+ letters, so "a" matches nothing)."""
    key = " ".join((hint or "").split())
    if not key:
        return None
    name = func.lower(Supplier.supplier_name)
    exact = db.scalars(select(Supplier.supplier_name).where(name == key.lower())).first()
    if exact:
        return exact
    if len(key) < 4:
        return None
    like = "%" + key.lower().replace("\\", "").replace("%", "").replace("_", "") + "%"
    found = list(db.scalars(select(Supplier.supplier_name).where(name.like(like)).limit(2)))
    return found[0] if len(found) == 1 else None


def _link_task_po(db: Session, task: CommunicationTask, task_in: CallTaskIn) -> ProcurementRecord | None:
    """Fill the task's PO / supplier from the AI's hints while nobody has set them."""
    if task.supplier_po_no or task.supplier_name:
        return None
    rec = match_po(db, task_in.po_hint)
    if rec is not None:
        task.supplier_po_no = rec.supplier_po_no
        task.supplier_name = rec.supplier_name
        task.procurement_record_id = rec.id
        return rec
    supplier = match_supplier(db, task_in.supplier_hint)
    if supplier:
        task.supplier_name = supplier
    return None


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
    if call is not None and call.deleted_at is not None:
        # Deleted on the Calls page: a push (or a retry) must not restore it.
        return {"call_id": call.id, "created": False, "tasks": [], "unmapped_owner": unmapped}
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
    call.title = payload.title or None
    call.summary = payload.summary or None
    call.summary_points = list(payload.summary_points) or None
    call.decisions = list(payload.decisions) or None
    call.contact_mood = payload.contact_mood
    call.complaint = payload.complaint
    call.escalation_risk = payload.escalation_risk
    call.mood_reason = payload.mood_reason or None
    call.sentiment_json = payload.sentiment.model_dump() if payload.sentiment else None
    t = payload.transcript
    call.transcript_language = t.language if t else None
    call.transcript_text = (t.text or None) if t else None
    call.transcript_truncated = bool(t and t.truncated)
    call.transcript_turns = [x.model_dump(mode="json") for x in t.turns] if t and t.turns else None
    call.generated_by = payload.generated_by
    # Merge, never drop: a task left out of this push keeps its last-sent entry.
    merged = dict(previous)
    for task_in in payload.tasks:
        merged[task_in.external_ref] = task_in.model_dump(mode="json")
    call.tasks_json = list(merged.values())
    db.flush()  # call.id for the tasks below

    out_tasks: list[dict[str, Any]] = []
    found_po: ProcurementRecord | None = None
    for task_in in payload.tasks:
        fields = _task_fields(task_in)
        task = bridge_service.find_external_task(
            db, external_system=SYSTEM, external_ref=task_in.external_ref
        )
        task_created = task is None
        if task_created:
            # The call may name someone else as the doer ("Prasad will check").
            doer = match_user(db, task_in.assignee_hint, assignee_id)
            doer_id, doer_name = doer if doer else (assignee_id, assignee_name)
            task = CommunicationTask(
                external_system=SYSTEM,
                external_ref=task_in.external_ref,
                task_source=TASK_SOURCE,
                status="TODO",
                progress_percent=0,
                assigned_by=ASSIGNED_BY,
                assigned_to_user_id=doer_id,
                assigned_to=doer_name,
                assigned_at=datetime.utcnow() if doer_id else None,
                supplier_name=None,
                # The owner keeps sight of a task the call handed to someone else.
                watchers=[assignee_name] if doer and assignee_name and doer_id != assignee_id else [],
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

        rec = _link_task_po(db, task, task_in)
        if rec is not None and found_po is None:
            found_po = rec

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

    _link_call_po(db, call, payload, found_po)

    return {
        "call_id": call.id,
        "created": created,
        "tasks": out_tasks,
        "unmapped_owner": unmapped,
    }


def _link_call_po(db: Session, call: BridgeCall, payload: BridgeCallIn,
                  found_po: ProcurementRecord | None) -> None:
    """Link the call to the PO it was about, unless a person already decided
    (linked one, or cleared it: `po_linked_by_user_id` is then set)."""
    if call.po_number or call.po_linked_by_user_id is not None:
        return
    rec = match_po(db, payload.po_hint) or found_po
    if rec is not None:
        call.po_number = rec.supplier_po_no
        call.supplier_name = rec.supplier_name
        call.po_linked_at = datetime.utcnow()
    elif not call.supplier_name:
        call.supplier_name = match_supplier(db, payload.supplier_hint)


def can_delete_call(user: User, call: BridgeCall) -> bool:
    """The person who made the call, or an admin."""
    from .task_visibility import is_task_admin

    return call.owner_user_id == user.id or is_task_admin(user)


# Everything the call carried; cleared on delete, so only a tombstone is left.
_CONTENT_FIELDS = (
    "contact_name", "phone_number", "title", "summary", "summary_points", "decisions",
    "contact_mood", "escalation_risk", "mood_reason", "sentiment_json",
    "transcript_language", "transcript_text", "transcript_turns", "tasks_json",
    "generated_by", "po_number", "supplier_name",
)


def delete_call(db: Session, call: BridgeCall, user: User) -> int:
    """Delete a call and the tasks it created. Returns the number of tasks deleted.

    The tasks go with their comments, activity log and attachments; customer
    mails linked to them are unlinked. The call row stays as a tombstone (content
    cleared, ``deleted_at`` set) so callsync cannot push it back. Commits.
    """
    from . import attachment_service

    task_ids = list(db.scalars(
        select(CommunicationTask.id).where(CommunicationTask.bridge_call_id == call.id)
    ))
    keys: list[str] = []
    if task_ids:
        for tid in task_ids:
            for att in attachment_service.for_task(db, tid):
                keys.append(att.storage_key)
                db.delete(att)
        db.execute(delete(TaskComment).where(TaskComment.task_id.in_(task_ids)))
        db.execute(delete(TaskActivityLog).where(TaskActivityLog.task_id.in_(task_ids)))
        db.execute(
            update(CustomerMail).where(CustomerMail.linked_task_id.in_(task_ids)).values(linked_task_id=None)
        )
        db.execute(delete(CommunicationTask).where(CommunicationTask.id.in_(task_ids)))
    for field in _CONTENT_FIELDS:
        setattr(call, field, None)
    call.complaint = False
    call.transcript_truncated = False
    call.deleted_at = datetime.utcnow()
    call.deleted_by_user_id = user.id
    db.commit()
    # The files only once their rows are gone for good.
    attachment_service.delete_objects(keys)
    return len(task_ids)


def source_call_info(call: BridgeCall) -> dict[str, Any]:
    """The short call summary inlined on CALL tasks (`source_call`)."""
    return {
        "call_id": call.id,
        "external_ref": call.external_ref,
        "contact_name": call.contact_name,
        "phone_number": call.phone_number,
        # Aware, so it serialises with "Z" (stored naive UTC).
        "started_at": call.started_at.replace(tzinfo=timezone.utc) if call.started_at else None,
        "title": call.title,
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
    calls = {c.id: c for c in db.scalars(
        select(BridgeCall).where(BridgeCall.id.in_(ids), BridgeCall.deleted_at.is_(None))
    )}
    for t in tasks:
        call = calls.get(t.bridge_call_id) if t.bridge_call_id else None
        if call is not None:
            t.source_call = source_call_info(call)
