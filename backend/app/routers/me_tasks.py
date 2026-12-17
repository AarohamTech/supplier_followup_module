"""`/api/me/*` task routes and badge summary, for the phone app (callsync).

Built for a separate app that signs users in with their H-Connect login
(`POST /api/auth/login` or `/api/auth/mobile/login`) and then shows that
user's work. The user is taken **only** from the bearer token: there is no
user id / email parameter, so a caller can never act on someone else's data.

Works for staff and employee logins. Supplier logins are refused: their tasks
live in the supplier portal (`/api/portal/*`).

Contract (matches the Android app, `com.harmony.callsync` 1.7.1):

* `GET  /api/me/tasks?scope=mine|team|done&limit=` → JSON array of tasks.
  With no `scope` the original behaviour is kept (see `my_tasks`).
* `PATCH /api/me/tasks/{id}`  `{"status": "DONE"}` (or any board status).
* `POST  /api/me/tasks`  `{title, due_date?, po_number?, source_call_id?}`.
* `GET  /api/me/summary` → badge counts; the app's background worker polls it
  and raises its own phone notification when a `newest_id` goes up.

The app reads 404 "Not Found" / 405 / 501 as "not available yet", and shows
our `detail` text for 403 / 409 / 422, so those messages are written for people.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..core import roles as roles_mod
from ..core.account_kind import is_employee_account, is_supplier_account
from ..core.deps import get_current_user
from ..database import get_db
from ..models.bridge_call import BridgeCall
from ..models.commitment_request import CommitmentRequest
from ..models.communication_task import CommunicationTask
from ..models.procurement import ProcurementRecord
from ..models.user import User
from ..schemas.communication_task import (
    CommunicationTaskCreate,
    CommunicationTaskOut,
    CommunicationTaskUpdate,
    TaskStatus,
)
from ..services import po_release_service as po_release
from ..services import task_visibility as vis
from ..services.callsync_service import attach_source_calls
from . import communication as comm
from .communication import my_tasks_rows

router = APIRouter(prefix="/api/me", tags=["me"])


def get_current_internal_user(user: User = Depends(get_current_user)) -> User:
    """Any logged-in staff or employee account; supplier accounts get 403."""
    if is_supplier_account(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not available to supplier accounts",
        )
    return user


def get_current_internal_writer(user: User = Depends(get_current_internal_user)) -> User:
    """Like `get_current_internal_user`, but read-only (viewer) staff are
    refused, as they are on the website. Employee logins may write."""
    if not is_employee_account(user) and not roles_mod.role_at_least(user.role, roles_mod.Role.USER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account can view only. Ask an admin for edit access.",
        )
    return user


# IST is a fixed UTC+5:30. Timestamps are stored as naive UTC.
_IST = timedelta(hours=5, minutes=30)

T = CommunicationTask


def _is_open(t: CommunicationTask) -> bool:
    return (t.status or "").upper() != vis.DONE


def _scope_rows(db: Session, user: User, scope: str) -> list[CommunicationTask]:
    """The rows behind one of the app's three tabs.

    * `mine`: open tasks the user is involved in (assigned to, created, assigned
      by, watching), for admins too.
    * `team`: open tasks the user may see that sit with someone else (or with
      nobody). Admins see every task, so for them this is the whole team; for
      everyone else it is the work they handed out or follow as a watcher.
    * `done`: completed tasks the user is involved in, newest first. Completed
      tasks are admin-only (client rule 2026-11, see services/task_visibility),
      so this is empty for everyone else.
    """
    if scope == "mine":
        return [t for t in my_tasks_rows(db, user) if _is_open(t)]
    if scope == "team":
        stmt = vis.scope_stmt(select(T), user, include_done=False).where(
            or_(T.assigned_to_user_id.is_(None), T.assigned_to_user_id != user.id)
        )
        rows = db.scalars(stmt.order_by(T.due_date.is_(None), T.due_date, T.id)).all()
        return vis.filter_visible(rows, user, include_done=False)
    # done
    if not vis.is_task_admin(user):
        return []
    stmt = select(T).where(vis.involved_clause(user.id), T.status == vis.DONE)
    rows = db.scalars(stmt.order_by(T.closed_at.desc(), T.id.desc())).all()
    return [t for t in rows if vis.is_involved(user, t)]


@router.get("/tasks", response_model=list[CommunicationTaskOut])
def my_tasks(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
    scope: Optional[Literal["mine", "team", "done"]] = Query(default=None),
    task_status: Optional[str] = Query(default=None, alias="status"),
    overdue: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[CommunicationTask]:
    """The caller's tasks, ordered by due date (tasks with no due date last).

    With no `scope`: the "My tasks" rule (involved; admins also get their
    completed tasks). With a `scope`: one of the app's tabs, see `_scope_rows`.
    """
    rows = _scope_rows(db, user, scope) if scope else my_tasks_rows(db, user)
    if task_status:
        wanted = task_status.strip().upper()
        rows = [t for t in rows if (t.status or "").upper() == wanted]
    if overdue:
        now = datetime.utcnow()
        rows = [t for t in rows if _is_open(t) and t.due_date is not None and t.due_date < now]
    rows = rows[:limit]
    # Tasks found in a recorded call carry a short `source_call` summary, so
    # the phone app can show "From call with …" without another request.
    attach_source_calls(db, rows)
    return rows


class MeTaskPatch(BaseModel):
    """What the phone may change: the status (and optionally progress).
    Anything else (assignee, dates, priority…) stays on the website."""

    status: TaskStatus
    progress_percent: Optional[int] = Field(default=None, ge=0, le=100)


@router.patch("/tasks/{task_id}", response_model=CommunicationTaskOut)
def update_my_task(
    task_id: int,
    payload: MeTaskPatch,
    user: User = Depends(get_current_internal_writer),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> CommunicationTask:
    """Tick a task done (or move it back). Same rules, history, notifications
    and ZanFlow sync as the website: this hands off to the shared update."""
    changes = CommunicationTaskUpdate(**payload.model_dump(exclude_none=True))
    row = comm.update_task(
        task_id=task_id, payload=changes, db=db, actor=user, background_tasks=background_tasks
    )
    attach_source_calls(db, [row])
    return row


class MeTaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    due_date: Optional[date] = None
    po_number: Optional[str] = Field(default=None, max_length=64)
    source_call_id: Optional[int] = None


def _due_at(d: date) -> datetime:
    """A due *day* from the phone → 23:59 IST that day, stored as UTC, so the
    task turns overdue only once the day is over."""
    return datetime.combine(d, time(23, 59)) - _IST


def _find_po(db: Session, user: User, typed: str, *,
             blank_hint: str = "or leave it empty for a personal task") -> ProcurementRecord:
    """The PO line the user typed (supplier PO number or short ref, a leading
    '#' allowed). Employees may only use their own POs."""
    key = typed.strip().lstrip("#").strip()
    R = ProcurementRecord
    stmt = select(R).where(
        or_(func.upper(R.supplier_po_no) == key.upper(), func.upper(R.po_short_ref) == key.upper())
    )
    if is_employee_account(user):
        stmt = stmt.where(R.owner_emp_code == (user.emp_code or "\0"))
    rec = db.scalars(stmt.order_by(R.id).limit(1)).first() if key else None
    if rec is None:
        raise HTTPException(
            422,
            f"PO {typed} was not found among your POs. Check the number, {blank_hint}.",
        )
    return rec


def _call_sees_all(user: User) -> bool:
    return roles_mod.role_at_least(user.role, roles_mod.Role.MANAGER)


@router.post("/tasks", response_model=CommunicationTaskOut, status_code=201)
def create_my_task(
    payload: MeTaskCreate,
    user: User = Depends(get_current_internal_writer),
    db: Session = Depends(get_db),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> CommunicationTask:
    """Add a task from the phone. It is assigned to the caller, so it shows in
    their own list straight away. Optional PO and source call link it up."""
    call: Optional[BridgeCall] = None
    if payload.source_call_id is not None:
        call = db.get(BridgeCall, payload.source_call_id)
        if call is None or (not _call_sees_all(user) and call.owner_user_id != user.id):
            raise HTTPException(404, "Call not found")

    data = CommunicationTaskCreate(
        title=payload.title.strip() or payload.title,
        due_date=_due_at(payload.due_date) if payload.due_date else None,
        assigned_to_user_id=user.id,
        task_source="CALL" if call is not None else ("SUPPLIER" if payload.po_number else "INTERNAL"),
    )
    if payload.po_number and payload.po_number.strip():
        rec = _find_po(db, user, payload.po_number)
        data.supplier_po_no = rec.supplier_po_no
        data.supplier_name = rec.supplier_name
        data.procurement_record_id = rec.id
        data.material_name = rec.material_name
    elif call is not None and call.contact_name:
        data.description = f"From call with {call.contact_name}"

    row = comm.create_task(payload=data, db=db, actor=user, background_tasks=background_tasks)
    if call is not None:
        row.bridge_call_id = call.id
        db.commit()
        db.refresh(row)
        attach_source_calls(db, [row])
    return row


# ── Badge counts ─────────────────────────────────────────────────────────────
def _po_summary(db: Session, user: User) -> dict:
    """POs waiting for this person to release: the POs they own (the app says
    "waiting on you"). Same list as the PO Approvals page, PENDING tab."""
    empty = {"pending": 0, "urgent": 0, "over_budget": 0,
             "pending_value": None, "oldest_wait_days": None, "newest_id": None}
    if not user.emp_code:
        return empty
    groups = po_release.list_groups(
        db, [ProcurementRecord.owner_emp_code == user.emp_code],
        status=po_release.RELEASE_PENDING, search=None, limit=100_000,
    )["items"]
    if not groups:
        return empty
    now = datetime.utcnow()
    waits = [(now - g["requested_at"]).days for g in groups if g.get("requested_at")]
    value = sum(g["value"] or 0 for g in groups)
    return {
        "pending": len(groups),
        # "urgent" and "over budget" are not defined in H-Connect yet.
        "urgent": 0,
        "over_budget": 0,
        "pending_value": round(value, 2) if value else None,
        "oldest_wait_days": max(waits) if waits else None,
        # Highest line id among waiting POs: it goes up whenever a new PO
        # arrives, which is all the app's "New PO to approve" alert needs.
        "newest_id": max(line["id"] for g in groups for line in g["lines"]),
    }


def _commitment_summary(db: Session, user: User) -> dict:
    """Supplier date changes waiting for this person (on their own POs)."""
    C = CommitmentRequest
    rows = db.scalars(
        select(C).where(C.status == "PENDING", C.owner_emp_code == (user.emp_code or "\0"))
    ).all() if user.emp_code else []
    return {
        "to_review": len(rows),
        "slipped": sum(1 for r in rows if r.previous_date and r.proposed_date > r.previous_date),
        "on_time_pct": None,
        "newest_id": max((r.id for r in rows), default=None),
    }


def _task_summary(db: Session, user: User) -> dict:
    rows = [t for t in my_tasks_rows(db, user) if _is_open(t)]
    now = datetime.utcnow()
    today_ist = (now + _IST).date()
    return {
        "open": len(rows),
        "overdue": sum(1 for t in rows if t.due_date is not None and t.due_date < now),
        "due_today": sum(
            1 for t in rows
            if t.due_date is not None and t.due_date >= now and (t.due_date + _IST).date() == today_ist
        ),
    }


@router.get("/summary")
def my_summary(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict:
    """Badge counts for the app's tabs and its background notifications.
    Read-only. The PO and date-change counts cover the caller's own POs."""
    return {
        "po_approvals": _po_summary(db, user),
        "commitments": _commitment_summary(db, user),
        "tasks": _task_summary(db, user),
    }


# ── "My Workload": the admin per-user workload report, for the caller ───────
# The admin Workload Report (/api/reports/*) stays admin-only; this gives every
# staff and employee login the same report for themselves only. The user comes
# from the token — there is no user id parameter.
@router.get("/workload")
def my_workload(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
) -> dict:
    from .reports import _user_detail

    return _user_detail(db, user.id)


@router.get("/workload/export")
def my_workload_export(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
):
    from .reports import workload_user_export

    return workload_user_export(user_id=user.id, db=db)
