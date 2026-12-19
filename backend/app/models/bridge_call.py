"""A recorded phone call pushed in by Call Recording Sync ("callsync").

One row per call, keyed on `(external_system, external_ref)` — e.g.
`("callsync", "CALL-1234")`. The tasks the AI found in the call are ordinary
`communication_tasks` rows pointing back here through `bridge_call_id`, so they
show up on the staff board and in `GET /api/me/tasks` like any other task.

This is a new table, so `create_all` builds it with the unique constraint
(unlike columns added later by `schema_evolve`, which can only ADD columns), and
`create_company_schema` copies it, constraint included, into each company
schema. The constraint is the backstop; `services/callsync_service.py` looks the
row up first so a resend updates instead of colliding.
"""
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class BridgeCall(Base):
    __tablename__ = "bridge_calls"
    __table_args__ = (
        UniqueConstraint("external_system", "external_ref", name="uq_bridge_calls_ref"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    external_system: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    external_ref: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Who made the call. `owner_user_id` is the H-Connect users.id when it
    # resolved to an active account (soft reference: users lives in `public`,
    # this table in each company schema). The name/email are what the phone
    # reported, kept so an unmapped call still says whose it was.
    owner_user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    owner_name: Mapped[str | None] = mapped_column(String(128))
    owner_email: Mapped[str | None] = mapped_column(String(255))

    # Call details from the phone's call log.
    contact_name: Mapped[str | None] = mapped_column(String(255), index=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), index=True)
    direction: Mapped[str | None] = mapped_column(String(16))
    started_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    duration_sec: Mapped[float | None] = mapped_column(Float)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)

    # The PO this call was about, linked by a person from the phone app
    # (`POST /api/me/calls/{id}/link-po`), or filled automatically from a PO
    # number the call mentions when nobody linked one (`po_linked_by_user_id`
    # NULL then). A push never replaces a link that is already there.
    # `supplier_po_no` form, as on tasks.
    po_number: Mapped[str | None] = mapped_column(String(64), index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255))
    po_linked_by_user_id: Mapped[int | None] = mapped_column(Integer)
    po_linked_at: Mapped[datetime | None] = mapped_column(DateTime)

    # AI analysis (English) and Marathi sentiment. `title`, `summary_points`
    # and `decisions` are the HELI-style summary (a 5-8 word title, 3-6
    # bullets, what was agreed); older pushes only carry `summary`.
    title: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    summary_points: Mapped[list | None] = mapped_column(JSON)
    decisions: Mapped[list | None] = mapped_column(JSON)
    contact_mood: Mapped[str | None] = mapped_column(String(16), index=True)
    complaint: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    escalation_risk: Mapped[str | None] = mapped_column(String(8), index=True)
    mood_reason: Mapped[str | None] = mapped_column(String(300))
    sentiment_json: Mapped[dict | None] = mapped_column(JSON)

    # Transcript (Marathi, Devanagari).
    transcript_language: Mapped[str | None] = mapped_column(String(8))
    transcript_text: Mapped[str | None] = mapped_column(Text)
    transcript_truncated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The conversation split by voice: [{speaker, role, start, end, text,
    # text_en}] in time order (HCONNECT_SPEAKER_TURNS.md). NULL / [] when the
    # call was not split; the transcript text is shown then.
    transcript_turns: Mapped[list | None] = mapped_column(JSON)

    # The task list exactly as last received, keyed by the task's external_ref.
    # Used to tell whether a person has edited a task since: if its title etc.
    # still match what we last sent, nobody touched it and a resend may refresh it.
    tasks_json: Mapped[list | None] = mapped_column(JSON)
    generated_by: Mapped[dict | None] = mapped_column(JSON)

    # Deleted from the Calls page. The row stays as a tombstone (content
    # cleared) so a later push of the same external_ref cannot bring it back.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    deleted_by_user_id: Mapped[int | None] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
