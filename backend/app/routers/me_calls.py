"""`/api/me/calls`: recorded calls for the phone app (callsync).

Same calls and the same visibility as the Calls page (`/api/calls`): everyone,
admins included, sees only their own calls. The
user comes from the bearer token only. Shapes follow what the Android app
(`com.harmony.callsync` 1.7.1) parses:

* `GET  /api/me/calls?limit=` → JSON array of calls, newest first.
* `GET  /api/me/calls/{id}` → one call with its transcript and its tasks.
* `DELETE /api/me/calls/{id}` → delete the call and the tasks it created
  (owner or admin), as on the Calls page.
* `POST /api/me/calls/{id}/link-po` `{"po_number": "…"}` → link the call to a
  PO (blank unlinks). The app ignores the body; we return the updated call.

`summary_points`, `decisions` and `transcript.turns` are what callsync sent
(`[]` for calls from before they existed); each turn may carry `text_en`, its
English translation. `date_change` is not held yet and is always `null`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from ..database import get_db
from ..models.bridge_call import BridgeCall
from ..models.communication_task import CommunicationTask
from ..models.user import User
from ..schemas.communication_task import CommunicationTaskOut
from ..services.callsync_service import attach_source_calls
from . import calls as calls_router
from .calls import _filters, _iso, _task_counts, _when
from .me_tasks import _find_po, get_current_internal_user, get_current_internal_writer

router = APIRouter(prefix="/api/me", tags=["me"])


def _call_out(c: BridgeCall, task_count: int, tasks: Optional[list] = None, *,
              transcript: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": c.id,
        "call_id": c.id,
        "external_ref": c.external_ref,
        "owner_user_id": c.owner_user_id,
        "owner_name": c.owner_name,
        "contact_name": c.contact_name,
        "phone_number": c.phone_number,
        "supplier_name": c.supplier_name,
        "po_number": c.po_number,
        "direction": c.direction,
        "started_at": _iso(c.started_at or c.received_at or c.created_at),
        "duration_sec": int(round(c.duration_sec)) if c.duration_sec is not None else None,
        "title": c.title,
        "summary": c.summary,
        "summary_points": c.summary_points or [],
        "decisions": c.decisions or [],
        "contact_mood": c.contact_mood,
        "complaint": bool(c.complaint),
        "escalation_risk": c.escalation_risk,
        "mood_reason": c.mood_reason,
        "date_change": None,
        "task_count": task_count,
        # Where the data came from, and that the analysis is finished: a call
        # only reaches H-Connect once callsync has processed it.
        "source": "hconnect",
        "status": "ready",
    }
    if transcript:
        out["transcript"] = {
            "language": c.transcript_language,
            "text": c.transcript_text,
            "truncated": bool(c.transcript_truncated),
            "turns": c.transcript_turns or [],
        }
    if tasks is not None:
        out["tasks"] = [CommunicationTaskOut.model_validate(t).model_dump(mode="json") for t in tasks]
    return out


def _visible_call_or_404(db: Session, user: User, call_id: int) -> BridgeCall:
    return calls_router.visible_call_or_404(db, user, call_id)


def _detail(db: Session, call: BridgeCall) -> dict[str, Any]:
    tasks = list(db.scalars(
        select(CommunicationTask)
        .where(CommunicationTask.bridge_call_id == call.id)
        .order_by(CommunicationTask.external_ref, CommunicationTask.id)
    ))
    attach_source_calls(db, tasks)
    return _call_out(call, len(tasks), tasks, transcript=True)


@router.get("/calls")
def my_calls(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
    q: Optional[str] = Query(default=None, max_length=100),
    days: Optional[int] = Query(default=None, ge=1, le=3650),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    """Calls the caller may see, newest first. No transcript (open one call
    for that); `task_count` says how many tasks came from each."""
    rows = list(db.scalars(
        select(BridgeCall)
        .options(defer(BridgeCall.transcript_text), defer(BridgeCall.tasks_json),
                     defer(BridgeCall.transcript_turns))
        .where(*_filters(user, None, q, days))
        .order_by(_when().desc(), BridgeCall.id.desc())
        .limit(limit)
        .offset(offset)
    ))
    counts = _task_counts(db, [c.id for c in rows])
    return [_call_out(c, counts.get(c.id, 0)) for c in rows]


@router.get("/calls/{call_id}")
def my_call(
    call_id: int,
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _detail(db, _visible_call_or_404(db, user, call_id))


class LinkPoIn(BaseModel):
    po_number: Optional[str] = Field(default=None, max_length=64)


@router.delete("/calls/{call_id}")
def delete_my_call(
    call_id: int,
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return calls_router.delete_call(call_id=call_id, user=user, db=db)


@router.post("/calls/{call_id}/link-po")
def link_call_to_po(
    call_id: int,
    body: LinkPoIn,
    user: User = Depends(get_current_internal_writer),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Say which PO a call was about. The PO number may be the supplier PO
    number or the short ref; employees may only pick their own POs. A blank
    number removes the link."""
    call = _visible_call_or_404(db, user, call_id)
    typed = (body.po_number or "").strip()
    if typed:
        rec = _find_po(db, user, typed, blank_hint="or clear it to remove the link")
        call.po_number = rec.supplier_po_no
        call.supplier_name = rec.supplier_name
    else:
        call.po_number = None
        call.supplier_name = None
    call.po_linked_by_user_id = user.id
    call.po_linked_at = datetime.utcnow()
    db.commit()
    db.refresh(call)
    return _detail(db, call)
