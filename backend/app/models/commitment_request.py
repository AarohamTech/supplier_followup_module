"""Supplier commitment-date requests and their approval history.

Every date a supplier enters in the portal becomes one row here (an
"iteration"). Staff/employees approve or reject it; only an approved row is
written to the line's official commitment date. Once a line has an approved
row it is frozen: the supplier can only raise a CHANGE request, which goes
through approval again. Rows are never deleted, so the table is the full
history shown to both sides.

A date that arrives by email for a frozen line is recorded with status
NOT_APPLIED (source EMAIL) and never touches the official date.
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

REQUEST_STATUSES = ("PENDING", "APPROVED", "REJECTED", "NOT_APPLIED")
REQUEST_KINDS = ("INITIAL", "CHANGE")
REQUEST_SOURCES = ("PORTAL", "EMAIL", "LINK")  # LINK = the no-login page from the follow-up mail


class CommitmentRequest(Base):
    __tablename__ = "commitment_requests"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Soft references (tenant tables keep cross-table links soft).
    procurement_record_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(Integer, index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    supplier_po_no: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    po_short_ref: Mapped[str | None] = mapped_column(String(64))
    material_name: Mapped[str] = mapped_column(String(500), nullable=False)
    crm_no: Mapped[str | None] = mapped_column(String(128))
    uom: Mapped[str | None] = mapped_column(String(32))
    owner_emp_code: Mapped[str | None] = mapped_column(String(64), index=True)
    need_date: Mapped[date | None] = mapped_column(Date)

    iteration: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="INITIAL", nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="PORTAL", nullable=False)

    proposed_date: Mapped[date] = mapped_column(Date, nullable=False)
    proposed_qty: Mapped[float | None] = mapped_column(Numeric(18, 3))
    supplier_status: Mapped[str | None] = mapped_column(String(32))
    supplier_remark: Mapped[str | None] = mapped_column(Text)
    previous_date: Mapped[date | None] = mapped_column(Date)  # approved date when raised

    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True, nullable=False)

    requested_by_user_id: Mapped[int | None] = mapped_column(Integer)
    requested_by: Mapped[str | None] = mapped_column(String(255))
    requested_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)

    decided_by_user_id: Mapped[int | None] = mapped_column(Integer)
    decided_by: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    # On a rejection the buyer may give the date we need instead. The supplier
    # then only answers Yes (approved at once) or No (sends their own date).
    asked_date: Mapped[date | None] = mapped_column(Date)
