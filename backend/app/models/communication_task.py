from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, JSON, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


# Status / signal vocab
TASK_STATUSES = (
    "BACKLOG",
    "TODO",
    "IN_PROGRESS",
    "WAITING_SUPPLIER",
    "WAITING_CUSTOMER",
    "BLOCKED",
    "DONE",
)
TASK_PRIORITIES = ("LOW", "MEDIUM", "HIGH")
TASK_SIGNALS = ("GREEN", "YELLOW", "RED", "BLACK")
# CALL: extracted by AI from a recorded phone call (Call Recording Sync).
TASK_SOURCES = ("SUPPLIER", "CUSTOMER", "INTERNAL", "ESCALATION", "CALL")


class CommunicationTask(Base):
    """Lightweight task model that links suppliers / POs / mail threads to follow-up actions."""

    __tablename__ = "communication_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Linkage (all optional so users can create tasks at any granularity)
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("supplier_master.id"), index=True
    )
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    supplier_po_no: Mapped[str | None] = mapped_column(String(64), index=True)
    procurement_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("procurement_records.id"), index=True
    )
    linked_mail_id: Mapped[int | None] = mapped_column(
        ForeignKey("mail_history.id"), index=True
    )
    customer_mail_id: Mapped[int | None] = mapped_column(Integer, index=True)
    material_name: Mapped[str | None] = mapped_column(String(500))
    task_source: Mapped[str] = mapped_column(String(16), default="SUPPLIER", index=True)
    created_from_mail_id: Mapped[int | None] = mapped_column(Integer, index=True)
    # The Communication Hub message (communication_messages.id) this task was
    # assigned from. Its subject/sender/body and attachments are shown on the
    # task as read-only "source mail" context — the attachment rows are
    # referenced, never copied. Soft reference (no FK) so schema-evolve can add it.
    source_message_id: Mapped[int | None] = mapped_column(Integer, index=True)

    # Provenance for tasks mirrored in from another system over /api/bridge.
    # `(external_system, external_ref)` is the idempotency key — one task per
    # ZanFlow material line however many times ZanFlow pushes it. Enforced in
    # `services/bridge_service.py` rather than as a unique constraint, because
    # `core/schema_evolve.py` only ever ADDs columns to the live schema (the
    # same reason `users.username` uniqueness lives in app code).
    external_system: Mapped[str | None] = mapped_column(String(32), index=True)
    external_ref: Mapped[str | None] = mapped_column(String(64), index=True)
    #: Deep link back into the owning system, so whoever picks the task up can
    #: open the material line it came from.
    external_url: Mapped[str | None] = mapped_column(String(512))

    # Tasks the AI found in a recorded phone call (task_source "CALL"): the
    # bridge_calls row they came from (soft reference, so schema-evolve can add
    # it), the AI's certainty that the task is real, the Marathi words it came
    # from, and whether it was flagged "check before acting" (confidence < 0.6).
    bridge_call_id: Mapped[int | None] = mapped_column(Integer, index=True)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    ai_evidence: Mapped[str | None] = mapped_column(Text)
    ai_review_suggested: Mapped[bool | None] = mapped_column(Boolean)

    # Content
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    # Assignment
    assigned_to: Mapped[str | None] = mapped_column(String(128), index=True)
    assigned_by: Mapped[str | None] = mapped_column(String(128))
    # Who last (re)assigned the task — drives the "Assigned by you" panel.
    # NULL on rows from before this column; those fall back to `assigned_by`.
    assigned_by_user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    # Who created the task (never changes). Drives task visibility for
    # non-admins together with the assignee, assigner and watchers. NULL on
    # system-created rows and on rows from before this column.
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    # Real-user assignment (FK is source of truth; `assigned_to` keeps the
    # denormalized display name so cards render without a join).
    assigned_to_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), index=True
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime)
    watchers: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # Workflow
    priority: Mapped[str] = mapped_column(String(8), default="MEDIUM", index=True)
    status: Mapped[str] = mapped_column(String(32), default="TODO", index=True)
    signal: Mapped[str] = mapped_column(String(16), default="YELLOW", index=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    progress_percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Timing
    due_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Counters (kept simple, denormalized for now)
    comments_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    attachment_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # AI summary (cached; regenerated on demand)
    ai_summary: Mapped[str | None] = mapped_column(Text)
    ai_summary_at: Mapped[datetime | None] = mapped_column(DateTime)
    ai_summary_by: Mapped[str | None] = mapped_column(String(128))

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
