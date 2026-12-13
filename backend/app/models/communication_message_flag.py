"""Per-user Important (star) and Pin flags on Communication Hub mails.

Like the read state, each staff user has their own flags: starring or pinning
a mail changes nothing for anyone else. Rows live in each company's schema.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class CommunicationMessageFlag(Base):
    __tablename__ = "communication_message_flags"
    __table_args__ = (
        UniqueConstraint("message_id", "user_id", name="uq_comm_msg_flag_user"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Soft references (no FK): tenant tables point at the shared users table.
    message_id: Mapped[int] = mapped_column(index=True, nullable=False)
    user_id: Mapped[int] = mapped_column(index=True, nullable=False)
    is_important: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
