"""Per-user read / unread state of Communication Hub supplier mails.

Each staff user has their own read state (Gmail-style): opening a thread marks
its supplier mails read for that user only, and "Mark as unread" brings the
badge back for that user only. Rows live in each company's schema, so the
state is also per company.

No row for (message, user) means the user never touched it; the default then
comes from the message (see services/message_read_service.py).
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class CommunicationMessageRead(Base):
    __tablename__ = "communication_message_reads"
    __table_args__ = (
        UniqueConstraint("message_id", "user_id", name="uq_comm_msg_read_user"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Soft references (no FK): tenant tables point at the shared users table.
    message_id: Mapped[int] = mapped_column(index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(index=True, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
