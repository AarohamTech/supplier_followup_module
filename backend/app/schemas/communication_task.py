import re
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


# A status is a board column key: the seven built-ins or an admin-defined custom
# column (C_*). Shape-checked here; membership is checked against the live board
# config by the routers (task_board_service.valid_status_keys).
TaskStatus = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9_]{1,32}$")]
TaskPriority = Literal["LOW", "MEDIUM", "HIGH"]
TaskSignal = Literal["GREEN", "YELLOW", "RED", "BLACK"]
TaskSource = Literal["SUPPLIER", "CUSTOMER", "INTERNAL", "ESCALATION", "CALL"]


class CommunicationTaskBase(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    supplier_id: Optional[int] = None
    supplier_name: Optional[str] = None
    supplier_po_no: Optional[str] = None
    procurement_record_id: Optional[int] = None
    linked_mail_id: Optional[int] = None
    customer_mail_id: Optional[int] = None
    material_name: Optional[str] = None
    task_source: TaskSource = "SUPPLIER"
    created_from_mail_id: Optional[int] = None
    # Communication Hub message the task was assigned from (source mail context).
    source_message_id: Optional[int] = None
    assigned_to: Optional[str] = None
    assigned_to_user_id: Optional[int] = None
    assigned_by: Optional[str] = None
    watchers: list[int] = Field(default_factory=list)
    priority: TaskPriority = "MEDIUM"
    status: TaskStatus = "TODO"
    signal: TaskSignal = "YELLOW"
    escalation_level: int = 0
    progress_percent: int = Field(default=0, ge=0, le=100)
    due_date: Optional[datetime] = None
    reminder_at: Optional[datetime] = None


class CommunicationTaskCreate(CommunicationTaskBase):
    pass


class CommunicationTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    assigned_to: Optional[str] = None
    assigned_to_user_id: Optional[int] = None
    watchers: Optional[list[int]] = None
    priority: Optional[TaskPriority] = None
    status: Optional[TaskStatus] = None
    signal: Optional[TaskSignal] = None
    task_source: Optional[TaskSource] = None
    material_name: Optional[str] = None
    escalation_level: Optional[int] = None
    due_date: Optional[datetime] = None
    reminder_at: Optional[datetime] = None
    progress_percent: Optional[int] = Field(default=None, ge=0, le=100)


# Legacy P0-P3 rows may still exist in pre-migration data. Map them so serving an
# old row never crashes the whole list endpoint (response-model validation is strict).
_LEGACY_PRIORITY = {"P0": "HIGH", "P1": "HIGH", "P2": "MEDIUM", "P3": "LOW"}


class SourceCallOut(BaseModel):
    """The call a CALL task came from, inlined on the task for other apps."""

    call_id: int
    external_ref: str
    contact_name: Optional[str] = None
    phone_number: Optional[str] = None
    started_at: Optional[datetime] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    contact_mood: Optional[str] = None
    complaint: bool = False
    escalation_risk: Optional[str] = None


class CommunicationTaskOut(CommunicationTaskBase):
    model_config = ConfigDict(from_attributes=True)

    @field_validator("watchers", mode="before")
    @classmethod
    def _coerce_watchers(cls, v):
        if not v:
            return []
        out: list[int] = []
        for item in v:
            try:
                out.append(int(item))
            except (TypeError, ValueError):
                continue  # drop legacy free-text watcher names (pre-migration data)
        return out

    # Output only: coerce any legacy/unknown enum value to a safe default so a
    # single stale row can't 500 the list. Input models stay strict (bad creates 422).
    @field_validator("priority", mode="before")
    @classmethod
    def _coerce_priority(cls, v):
        if v in ("LOW", "MEDIUM", "HIGH"):
            return v
        return _LEGACY_PRIORITY.get(v, "MEDIUM")

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_status(cls, v):
        return v if isinstance(v, str) and re.match(r"^[A-Z0-9_]{1,32}$", v) else "TODO"

    @field_validator("signal", mode="before")
    @classmethod
    def _coerce_signal(cls, v):
        return v if v in ("GREEN", "YELLOW", "RED", "BLACK") else "YELLOW"

    @field_validator("task_source", mode="before")
    @classmethod
    def _coerce_source(cls, v):
        return v if v in ("SUPPLIER", "CUSTOMER", "INTERNAL", "ESCALATION", "CALL") else "INTERNAL"

    id: int

    # Where the task came from, when it was mirrored in over /api/bridge.
    # Declared here rather than on `CommunicationTaskBase` on purpose: putting
    # them on the base would give `CommunicationTaskCreate` the same fields and
    # let a staff user hand-write a task claiming to be a ZanFlow material
    # line — and then collide with the real one on the idempotency key. The
    # upsert in `bridge_service` stays the only writer.
    external_system: Optional[str] = None
    external_ref: Optional[str] = None
    external_url: Optional[str] = None

    # Tasks found in a recorded call (task_source "CALL"). `source_call` is
    # filled in by the routes that serve other apps (GET /api/me/tasks) so they
    # can show "From call with …" without a second request; elsewhere it is null
    # and the web fetches the call by `bridge_call_id` when it needs it.
    bridge_call_id: Optional[int] = None
    ai_confidence: Optional[float] = None
    ai_evidence: Optional[str] = None
    ai_review_suggested: Optional[bool] = None
    source_call: Optional[SourceCallOut] = None

    assigned_by_user_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    comments_count: int = 0
    attachment_count: int = 0
    closed_at: Optional[datetime] = None
    assigned_at: Optional[datetime] = None
    ai_summary: Optional[str] = None
    ai_summary_at: Optional[datetime] = None
    ai_summary_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime
