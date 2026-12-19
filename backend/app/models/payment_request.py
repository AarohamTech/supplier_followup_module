"""Payment requests and the Account Department workflow.

A requester (staff user, or an employee-portal login for their own POs) raises a
payment request against a PO and submits it. The Account Department verifies
supplier / PO / GST / amount / documents, approves or rejects it (or sends it
back for correction), and then records payment progress until it is paid.

The lifecycle is kept as separate dimensions so each one answers one question
(was GST checked? is it approved? how much is paid?) and `stage` is derived
from them after every change (see services/payment_request_service.py) so the
report can count and filter by it in SQL.

Three per-company tables:
  * payment_requests          — one row per request (current state)
  * payment_request_payments  — one row per amount actually paid (partials)
  * payment_request_events    — append-only audit history; never updated/deleted

Cross-table links are soft integers, like every other tenant table (`users` is
shared in `public`; the rest are copied into each company schema).
"""
from datetime import date, datetime

from sqlalchemy import JSON, Date, DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

# Derived lifecycle stage (stored for filtering / counting).
STAGES = (
    "DRAFT",
    "NEW",
    "IN_VERIFICATION",
    "CORRECTION_REQUIRED",
    "APPROVAL_PENDING",
    "APPROVED",
    "PAYMENT_PROCESSING",
    "COMPLETED",
    "REJECTED",
)
# Individual checks an Account employee performs (GST has its own columns).
CHECK_KEYS = ("supplier", "po", "amount", "documents")
CHECK_STATUSES = ("PENDING", "VERIFIED", "REJECTED")
GST_STATUSES = ("PENDING", "VERIFIED", "REJECTED")
VERIFICATION_STATUSES = ("PENDING", "IN_REVIEW", "VERIFIED", "CORRECTION_REQUIRED", "REJECTED")
APPROVAL_STATUSES = ("PENDING", "APPROVED", "REJECTED")
PAYMENT_STATUSES = ("PENDING", "APPROVED", "PAYMENT_INITIATED", "PARTIALLY_PAID", "PAID", "FAILED")
DOC_KINDS = ("PO", "SUPPORTING", "PAYMENT")


class PaymentRequest(Base):
    __tablename__ = "payment_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Human reference, e.g. PR-00042 (set from the id right after insert).
    request_no: Mapped[str | None] = mapped_column(String(24), index=True)
    stage: Mapped[str] = mapped_column(String(24), default="DRAFT", index=True, nullable=False)

    # ── Requester ────────────────────────────────────────────────────────────
    requested_by_user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    requested_by_name: Mapped[str | None] = mapped_column(String(255), index=True)
    requested_by_kind: Mapped[str] = mapped_column(String(16), default="staff", nullable=False)
    requester_emp_code: Mapped[str | None] = mapped_column(String(32))

    # ── What is being paid (snapshot of the PO at request time) ─────────────
    company_code: Mapped[str | None] = mapped_column(String(32))
    company_name: Mapped[str | None] = mapped_column(String(255))
    procurement_record_id: Mapped[int | None] = mapped_column(Integer)
    supplier_po_no: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    po_no: Mapped[str | None] = mapped_column(String(64))
    supplier_id: Mapped[int | None] = mapped_column(Integer, index=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    supplier_gst_number: Mapped[str | None] = mapped_column(String(20))
    customer_name: Mapped[str | None] = mapped_column(String(255))
    material_description: Mapped[str | None] = mapped_column(Text)
    delivery_days: Mapped[int | None] = mapped_column(Integer)
    requested_amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    request_remarks: Mapped[str | None] = mapped_column(Text)

    # ── Verification ────────────────────────────────────────────────────────
    # {"supplier": {"status", "remarks", "by", "by_user_id", "at"}, "po": {...}, ...}
    checks: Mapped[dict | None] = mapped_column(JSON)
    gst_status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True, nullable=False)
    gst_remarks: Mapped[str | None] = mapped_column(Text)
    gst_checked_by_user_id: Mapped[int | None] = mapped_column(Integer)
    gst_checked_by: Mapped[str | None] = mapped_column(String(255))
    gst_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    verification_status: Mapped[str] = mapped_column(
        String(24), default="PENDING", index=True, nullable=False
    )
    account_remarks: Mapped[str | None] = mapped_column(Text)
    verified_by_user_id: Mapped[int | None] = mapped_column(Integer)
    verified_by: Mapped[str | None] = mapped_column(String(255))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ── Approval ────────────────────────────────────────────────────────────
    approval_status: Mapped[str] = mapped_column(
        String(16), default="PENDING", index=True, nullable=False
    )
    approved_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    approval_remarks: Mapped[str | None] = mapped_column(Text)
    approved_by_user_id: Mapped[int | None] = mapped_column(Integer)
    approved_by: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    rejected_by_user_id: Mapped[int | None] = mapped_column(Integer)
    rejected_by: Mapped[str | None] = mapped_column(String(255))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime)
    correction_remarks: Mapped[str | None] = mapped_column(Text)
    correction_requested_by: Mapped[str | None] = mapped_column(String(255))
    correction_requested_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ── Payment ─────────────────────────────────────────────────────────────
    payment_status: Mapped[str] = mapped_column(
        String(24), default="PENDING", index=True, nullable=False
    )
    paid_amount: Mapped[float] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    payment_date: Mapped[date | None] = mapped_column(Date)
    payment_reference: Mapped[str | None] = mapped_column(String(128))
    payment_remarks: Mapped[str | None] = mapped_column(Text)
    payment_updated_by: Mapped[str | None] = mapped_column(String(255))
    payment_updated_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ── Assignment ──────────────────────────────────────────────────────────
    assigned_to_user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    assigned_to_name: Mapped[str | None] = mapped_column(String(255))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime)

    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    resubmission_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), index=True, nullable=False
    )

    # Optimistic lock: every UPDATE checks and bumps it, so two people acting on
    # the same request at once can never both win (the second gets a 409).
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __mapper_args__ = {"version_id_col": version}


class PaymentRequestPayment(Base):
    """One amount actually paid against a request (several for partial payments)."""

    __tablename__ = "payment_request_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_request_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str] = mapped_column(String(128), nullable=False)
    remarks: Mapped[str | None] = mapped_column(Text)
    recorded_by_user_id: Mapped[int | None] = mapped_column(Integer)
    recorded_by: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class PaymentRequestEvent(Base):
    """Append-only audit history of a request: who did what, from → to, when."""

    __tablename__ = "payment_request_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_request_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # Which dimension changed (stage / gst / check:po / approval / payment / ...).
    field: Mapped[str | None] = mapped_column(String(32))
    from_status: Mapped[str | None] = mapped_column(String(64))
    to_status: Mapped[str | None] = mapped_column(String(64))
    remarks: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    actor_user_id: Mapped[int | None] = mapped_column(Integer)
    actor_name: Mapped[str | None] = mapped_column(String(255))
    actor_kind: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), index=True, nullable=False
    )
