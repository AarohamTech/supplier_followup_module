from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class ProcurementRecord(Base):
    """
    Latest procurement intake schema.

    Business unique key: crm_no + supplier_po_no + material_name.
    """

    __tablename__ = "procurement_records"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Latest Excel / ERP source fields.
    crm_no: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    material_name: Mapped[str] = mapped_column(String(500), nullable=False)
    uom: Mapped[str | None] = mapped_column(String(16))
    lead_time: Mapped[int | None] = mapped_column(Integer) 
    shipment_date: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    signal: Mapped[str | None] = mapped_column(String(16), index=True)
    stock: Mapped[float | None] = mapped_column(Numeric(18, 3))
    qty: Mapped[float | None] = mapped_column(Numeric(18, 3))
    po_status: Mapped[str | None] = mapped_column(String(32))
    adv_status: Mapped[str | None] = mapped_column(String(32))
    supplier_po_no: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    supplier_date: Mapped[date | None] = mapped_column(Date)
    supplier_name: Mapped[str | None] = mapped_column(String(255), index=True)
    quantity: Mapped[float | None] = mapped_column("supplier_quantity", Numeric(18, 3))
    rate: Mapped[float | None] = mapped_column(Numeric(18, 4))

    # CRM employee/desk owner code (CRM `EmpCode`). Scopes a PO to the employee
    # portal: an employee sees POs where owner_emp_code == their emp_code.
    owner_emp_code: Mapped[str | None] = mapped_column(String(32), index=True)

    # Content hash of the CRM source fields — lets live ingestion skip unchanged
    # rows and report accurate added/changed counts in the fetch history.
    source_hash: Mapped[str | None] = mapped_column(String(64), index=True)

    # Deprecated source columns retained for old local SQLite databases only.
    crm_date: Mapped[date | None] = mapped_column(Date)
    mdn_no: Mapped[str | None] = mapped_column(String(64), index=True)
    mdn_date: Mapped[date | None] = mapped_column(Date)
    rate_given_date: Mapped[datetime | None] = mapped_column(DateTime)
    po_no: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    po_date: Mapped[date | None] = mapped_column(Date)
    po_validity: Mapped[date | None] = mapped_column(Date)
    customer_name: Mapped[str | None] = mapped_column(String(255), index=True)

    # System-generated fields.
    followup_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    mail_status: Mapped[str] = mapped_column(String(32), default="NOT_SENT")
    followup_count: Mapped[int] = mapped_column(Integer, default=0)
    last_followup_date: Mapped[datetime | None] = mapped_column(DateTime)
    last_supplier_reply: Mapped[str | None] = mapped_column(Text)
    commitment_date: Mapped[date | None] = mapped_column(Date)
    delay_reason: Mapped[str | None] = mapped_column(String(500))
    escalation_level: Mapped[str] = mapped_column(String(32), default="NONE")
    ai_required: Mapped[bool] = mapped_column(Boolean, default=False)
    next_followup_date: Mapped[datetime | None] = mapped_column(DateTime)
    # When the record first became RED — anchors the RED escalation day count
    # ("day 1" = first day late) instead of counting from the ship date.
    red_since: Mapped[datetime | None] = mapped_column(DateTime)

    # ── Predictive delay risk (heuristic, refreshed by the ai_risk cron) ─────
    # 0-100 likelihood-of-delay score; band is LOW/MEDIUM/HIGH; reason is a
    # short human-readable explanation of the top contributing factors.
    risk_score: Mapped[int | None] = mapped_column(Integer)
    risk_band: Mapped[str | None] = mapped_column(String(16), index=True)
    risk_reason: Mapped[str | None] = mapped_column(String(500))
    risk_scored_at: Mapped[datetime | None] = mapped_column(DateTime)

    # Receipt quantities from the CRM desk feed (GetPendingUserDesk):
    # po_qty = ordered qty, grn_qty = material inward (received) at Hariom,
    # pending_qty = still to receive. receipt_status is derived at ingest:
    # PENDING / PARTIAL / COMPLETED (pending_qty <= 0); NULL when the feed has no
    # quantities or the PO is an "Open" type (quantities unreliable per Hariom IT).
    # Supplier-facing PO document reference (CRM `PoShortRefTrnNo`). This is the
    # number the supplier knows from their PO document — the supplier portal shows
    # it; `supplier_po_no` (the CRM PoNo counter) stays the internal grouping key.
    po_short_ref: Mapped[str | None] = mapped_column(String(64), index=True)
    # Full PO transaction number (CRM `PoRefTrnNo`) — the join key to Hariom's
    # quantity API, whose rows carry the same value as `TrnNo`.
    po_trn_no: Mapped[str | None] = mapped_column(String(64), index=True)
    # ERP line keys for PO cancel requests (po_line_keys.py), from the CRM desk
    # feed: RefTrnNo (customer-order transaction), CustMaterialCode and
    # PoMaterialCode. NULL when the feed sends 0 / "" (e.g. PO not generated).
    ref_trn_no: Mapped[str | None] = mapped_column(String(64), index=True)
    cust_material_code: Mapped[int | None] = mapped_column(BigInteger)
    po_material_code: Mapped[int | None] = mapped_column(BigInteger)
    # PO remark from the CRM feed (`Remark`, e.g. "MONTHLY ORDER JUNE - JULY 26").
    po_remark: Mapped[str | None] = mapped_column(String(500))
    # The CRM desk row exactly as the feed returned it (every field, mapped or
    # not). Lets the ERP cancel request carry all original fields and lets us
    # re-map without re-fetching. NULL for rows ingested before this column.
    crm_raw: Mapped[dict | None] = mapped_column(JSON)
    # Set when this line stopped appearing in the CRM pending desk feed (received/
    # closed/sold on the CRM side). Delisted lines drop out of pending views and
    # follow-ups; cleared automatically if the line reappears in the feed.
    delisted_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    po_type: Mapped[str | None] = mapped_column(String(32))
    po_qty: Mapped[float | None] = mapped_column(Numeric(18, 3))
    grn_qty: Mapped[float | None] = mapped_column(Numeric(18, 3))
    pending_qty: Mapped[float | None] = mapped_column(Numeric(18, 3))
    receipt_status: Mapped[str | None] = mapped_column(String(16), index=True)

    # PO cancellation request lifecycle. NULL = not requested; "PENDING" = sent to
    # the ERP, awaiting its decision; "CANCELLED" = ERP approved; "REJECTED" = ERP
    # declined (the line stays open and can be requested again).
    cancellation_status: Mapped[str | None] = mapped_column(String(32), index=True)
    cancel_requested_by: Mapped[str | None] = mapped_column(String(64))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime)
    # Requester's reason, forwarded to the ERP cancel API.
    cancel_remark: Mapped[str | None] = mapped_column(String(500))
    # The PoCancelRequest.request_id this line was last sent in.
    cancel_request_id: Mapped[str | None] = mapped_column(String(40), index=True)
    # The ERP's decision (po-cancel-confirm webhook).
    cancel_decided_by: Mapped[str | None] = mapped_column(String(128))
    cancel_decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancel_decision_remark: Mapped[str | None] = mapped_column(String(500))

    # Release gate: an employee releases a PO to the supplier (po_release_service).
    # NULL = line from before the gate (visible as before); PENDING = waiting for
    # release; RELEASED = released; ON_HOLD = held back with a reason.
    release_status: Mapped[str | None] = mapped_column(String(16), index=True)
    release_requested_at: Mapped[datetime | None] = mapped_column(DateTime)
    release_decided_by_user_id: Mapped[int | None] = mapped_column(Integer)
    release_decided_by: Mapped[str | None] = mapped_column(String(255))
    release_decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    release_reason: Mapped[str | None] = mapped_column(String(500))

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("crm_no", "supplier_po_no", "material_name", name="uq_procurement_match_latest"),
        Index("ix_procurement_signal_status", "signal", "po_status"),
    )

    @property
    def customer_po_no(self) -> str | None:
        """The end-customer PO — stored in the po_no column (distinct from the
        recycled supplier_po_no). Exposed so schemas can read it by that name."""
        return self.po_no
