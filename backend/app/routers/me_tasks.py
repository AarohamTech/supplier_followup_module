"""`GET /api/me/tasks`: the logged-in user's own tasks, for other apps.

Built for a separate app that signs users in with their H-Connect login
(`POST /api/auth/login` or `/api/auth/mobile/login`) and then shows that
user's tasks. The user is taken **only** from the bearer token: there is no
user id / email parameter, so a caller can never ask for someone else's tasks.

Same rule as the "My tasks" export: tasks the user is involved in (assigned to
them, created or assigned by them, or watching). Admins also get their
completed tasks; everyone else gets open tasks only.

Works for staff and employee logins. Supplier logins are refused: their tasks
live in the supplier portal (`/api/portal/*`). Read-only, no side effects.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..core.account_kind import is_supplier_account
from ..core.deps import get_current_user
from ..database import get_db
from ..models.communication_task import CommunicationTask
from ..models.user import User
from ..schemas.communication_task import CommunicationTaskOut
from ..services.callsync_service import attach_source_calls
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


@router.get("/tasks", response_model=list[CommunicationTaskOut])
def my_tasks(
    user: User = Depends(get_current_internal_user),
    db: Session = Depends(get_db),
    task_status: Optional[str] = Query(default=None, alias="status"),
    overdue: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[CommunicationTask]:
    """The caller's tasks, ordered by due date (tasks with no due date last)."""
    rows = my_tasks_rows(db, user)
    if task_status:
        wanted = task_status.strip().upper()
        rows = [t for t in rows if (t.status or "").upper() == wanted]
    if overdue:
        now = datetime.utcnow()
        rows = [
            t for t in rows
            if (t.status or "").upper() != "DONE" and t.due_date is not None and t.due_date < now
        ]
    rows = rows[:limit]
    # Tasks found in a recorded call carry a short `source_call` summary, so
    # the phone app can show "From call with …" without another request.
    attach_source_calls(db, rows)
    return rows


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
