"""Central message store for the Communication Hub.

Holds BOTH incoming supplier replies (fetched via IMAP / webhook) and
outgoing system mails (drafts, ready-to-send, sent). Replaces the role of
`mail_history` going forward; `mail_history` is kept for backward compatibility
during migration.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


# Vocab
MESSAGE_DIRECTIONS = ("INCOMING", "OUTGOING")
MESSAGE_CHANNELS = ("EMAIL",)
MESSAGE_STATUSES = (
    "RECEIVED",     # incoming, parsed or unparsed
    "DRAFT",        # outgoing, being composed
    "READY",        # outgoing, queued for send
    "SENT",         # outgoing, successfully sent
    "FAILED",       # outgoing, send failed
    "COPIED",       # outgoing, copied to clipboard (manual flow)
    "MAILTO_OPENED",  # outgoing, opened in user's mail client (manual flow)
    "SENT_MANUALLY",  # outgoing, user marked as sent manually
    "SKIPPED",      # outgoing, dropped by the send worker (e.g. PO closed before send)
)


class CommunicationMessage(Base):
    __tablename__ = "communication_messages"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Linkage (all nullable so unmatched supplier replies can still be stored)
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("supplier_master.id"), index=True
    )
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    procurement_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("procurement_records.id"), index=True
    )
    supplier_po_no: Mapped[str | None] = mapped_column(String(64), index=True)
    # Set when this is an outbound reply to a customer-inbox mail.
    customer_mail_id: Mapped[int | None] = mapped_column(
        ForeignKey("customer_mails.id"), index=True
    )

    # Origin metadata
    direction: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), default="EMAIL", nullable=False)
    mail_type: Mapped[str | None] = mapped_column(String(64), index=True)

    # Envelope
    subject: Mapped[str | None] = mapped_column(String(500), index=True)
    body: Mapped[str | None] = mapped_column(Text)
    body_html: Mapped[str | None] = mapped_column(Text)
    sender_email: Mapped[str | None] = mapped_column(String(255), index=True)
    receiver_email: Mapped[str | None] = mapped_column(String(255), index=True)
    to_emails: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    cc_emails: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    bcc_emails: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # Workflow
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", index=True)
    # App-user ids an incoming supplier mail was routed to (supplier→people mapping).
    assigned_user_ids: Mapped[list | None] = mapped_column(JSON, default=list)

    # DEPRECATED — the "Supplier Inbox" feature was removed; this column is no
    # longer read or written. Kept (nullable) only because online schema-evolve
    # can't drop columns; remove in a future destructive migration.
    is_supplier_inbox: Mapped[bool | None] = mapped_column(Boolean, index=True)

    # Provider linkage (for IMAP de-dup)
    message_uid: Mapped[str | None] = mapped_column(String(255), index=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(255), index=True)

    # Parsed result (denormalized for fast filtering / display)
    parsed_status: Mapped[str | None] = mapped_column(String(64), index=True)
    parsed_qty: Mapped[float | None] = mapped_column()
    parsed_date: Mapped[datetime | None] = mapped_column(DateTime)
    parsed_payload: Mapped[dict | None] = mapped_column(JSON)

    raw_payload: Mapped[dict | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(Text)

    # Timestamps
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Staff/employee side: when an INCOMING supplier reply was read in the hub.
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    # True once read state for this mail is tracked per user (Gmail-style, see
    # communication_message_reads). read_at then only means "someone opened it"
    # (reports use that); each staff user's own unread badge comes from their
    # row. Mails read before per-user tracking keep read_at as read-for-all.
    read_tracked: Mapped[bool | None] = mapped_column(Boolean, default=False)
    # Supplier-portal side: when the supplier read an OUTGOING (buyer) message.
    # Tracks the opposite direction from `read_at` so the supplier portal gets
    # its own unread badge without clobbering the staff-side read state.
    portal_read_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
