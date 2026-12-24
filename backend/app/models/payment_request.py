"""Payment requests and the Account Workload Report (the advance payment sheet).

A requester (staff user, or an employee-portal login for their own POs) raises
a payment request and submits it. The Account Department then works it the way
it worked its Google Sheet: every row is a request, and any account user edits
the account columns (GST STATUS / Remark, ACCOUNT STATUS / Remark, PAYMENT STATUS,
CUST BILL STATUS) straight in the grid. Every cell change is logged.

Two per-company tables:
  * payment_requests        — one row per request (the sheet row)
  * payment_request_events  — append-only audit history; never updated/deleted

Cross-table links are soft integers, like every other tenant table (`users` is
shared in `public`; the rest are copied into each company schema).
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

# DRAFT = the requester's own; SUBMITTED = a row on the Account sheet.
STAGES = ("DRAFT", "SUBMITTED")

# The sheet's dropdown values: stored code → label shown in the app and Excel.
# A blank cell is stored as NULL.
GST_STATUSES = {"GST_OK": "GST OK", "GST_NOT_OK": "GST NOT OK", "URD": "URD"}
SUNIL_STATUSES = {
    "MAKE_PAYMENT": "Make Payment",
    "SVP_APPROVAL": "SVP Approval",
    "GST_ISSUE": "GST Issue",
    "WRONG_DETAILS": "Wrong Details",
    "FROM_REGULAR": "From Regular",
    "ADV_FROM_CUST": "Adv From Cust",
}
PAYMENT_STATUSES = {"DONE": "DONE", "NOT_DONE": "NOT Done", "DOUBLE": "DOUBLE"}
# Only one document slot on the sheet: "PO / PI Attachment".
DOC_KINDS = ("PO",)


class PaymentRequest(Base):
    __tablename__ = "payment_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Human reference, e.g. PR-00042 (set from the id right after insert).
    request_no: Mapped[str | None] = mapped_column(String(24), index=True)
    stage: Mapped[str] = mapped_column(String(16), default="DRAFT", index=True, nullable=False)

    # ── Requester ("HARIOM PERSON") ─────────────────────────────────────────
    requested_by_user_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    requested_by_name: Mapped[str | None] = mapped_column(String(255), index=True)
    requested_by_kind: Mapped[str] = mapped_column(String(16), default="staff", nullable=False)
    requester_emp_code: Mapped[str | None] = mapped_column(String(32))

    # ── Form columns ────────────────────────────────────────────────────────
    company_code: Mapped[str | None] = mapped_column(String(32))
    company_name: Mapped[str | None] = mapped_column(String(255))
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    supplier_id: Mapped[int | None] = mapped_column(Integer, index=True)
    requested_amount: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    material_description: Mapped[str | None] = mapped_column(Text)
    delivery_days: Mapped[int | None] = mapped_column(Integer)
    customer_name: Mapped[str | None] = mapped_column(String(255), index=True)
    customer_po_no: Mapped[str | None] = mapped_column(String(64), index=True)
    sale_bill_no: Mapped[str | None] = mapped_column(String(64), index=True)
    customer_contact_person: Mapped[str | None] = mapped_column(String(255))
    # "HARIOM PERSON" picked on the form; blank on older rows (they show
    # requested_by_name, the person who filled the form in).
    hariom_person: Mapped[str | None] = mapped_column(String(255), index=True)
    request_remarks: Mapped[str | None] = mapped_column(Text)
    # Optional link to the supplier PO the request was raised from (prefills
    # the form; shown with the PO / PI attachment). Not a sheet column.
    procurement_record_id: Mapped[int | None] = mapped_column(Integer)
    supplier_po_no: Mapped[str | None] = mapped_column(String(64), index=True)
    po_no: Mapped[str | None] = mapped_column(String(64))
    supplier_gst_number: Mapped[str | None] = mapped_column(String(20))

    # ── Account columns (edited in the grid) ────────────────────────────────
    cust_bill_status: Mapped[str | None] = mapped_column(String(255))
    gst_status: Mapped[str | None] = mapped_column(String(16), index=True)
    gst_remarks: Mapped[str | None] = mapped_column(Text)
    sunil_status: Mapped[str | None] = mapped_column(String(24), index=True)
    sunil_remarks: Mapped[str | None] = mapped_column(Text)
    payment_status: Mapped[str | None] = mapped_column(String(16), index=True)
    last_edited_by_user_id: Mapped[int | None] = mapped_column(Integer)
    last_edited_by: Mapped[str | None] = mapped_column(String(255))
    last_edited_at: Mapped[datetime | None] = mapped_column(DateTime)

    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    resubmission_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), index=True, nullable=False
    )

    # Optimistic lock: two writes to the same row at the same instant can never
    # both land (the second gets a 409 and reloads).
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __mapper_args__ = {"version_id_col": version}


class PaymentRequestEvent(Base):
    """Append-only audit history of a request: who changed which cell, old → new, when."""

    __tablename__ = "payment_request_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_request_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # Which column changed (gst_status / sunil_remarks / requested_amount / ...).
    field: Mapped[str | None] = mapped_column(String(32), index=True)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    remarks: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    actor_user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    actor_name: Mapped[str | None] = mapped_column(String(255))
    actor_kind: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), index=True, nullable=False
    )
