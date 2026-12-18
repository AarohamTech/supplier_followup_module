"""One PO cancellation request sent to the ERP.

A request covers one or more material lines, possibly across several POs. The
lines themselves carry the live state (``ProcurementRecord.cancellation_status``
and ``cancel_request_id``); this row records what was sent, the ERP's
acknowledgement, and its latest decision. Contract: docs/PO_CANCEL_ERP_API_v2.md.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base

# send_status: SENT = the ERP acknowledged it (2xx); FAILED = not delivered.
SEND_STATUSES = ("SENT", "FAILED")
# status: OPEN while any line awaits the ERP decision, CLOSED once all are decided.
REQUEST_STATUSES = ("OPEN", "CLOSED")


class PoCancelRequest(Base):
    __tablename__ = "po_cancel_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Our id, e.g. HC-CXL-20261213-00007. Sent to the ERP and echoed back.
    request_id: Mapped[str | None] = mapped_column(String(40), unique=True, index=True)
    company_id: Mapped[str | None] = mapped_column(String(32))
    created_by_user_id: Mapped[int | None] = mapped_column(index=True)
    created_by: Mapped[str | None] = mapped_column(String(64))
    created_by_name: Mapped[str | None] = mapped_column(String(255))
    remark: Mapped[str | None] = mapped_column(String(500))
    # ProcurementRecord ids in this request (soft references).
    line_ids: Mapped[list | None] = mapped_column(JSON)
    # ERP line keys per line, frozen when the request is raised so a resend
    # sends the same values even after the line leaves the CRM feed:
    # {"<LineId>": {"CancelLevel", "RefTrnNo", "CustMaterialCode", "PoRefTrnNo", "PoMaterialCode"}}
    line_keys: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", nullable=False)

    send_status: Mapped[str | None] = mapped_column(String(16))
    send_error: Mapped[str | None] = mapped_column(Text)
    send_attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    erp_http_status: Mapped[int | None] = mapped_column()
    erp_response: Mapped[dict | list | str | None] = mapped_column(JSON)
    erp_request_no: Mapped[str | None] = mapped_column(String(64))

    last_action_by: Mapped[str | None] = mapped_column(String(128))
    last_action_at: Mapped[datetime | None] = mapped_column(DateTime)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
