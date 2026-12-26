from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class CommitmentRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    procurement_record_id: int
    supplier_id: Optional[int] = None
    supplier_name: Optional[str] = None
    supplier_po_no: str
    po_short_ref: Optional[str] = None
    material_name: str
    crm_no: Optional[str] = None
    uom: Optional[str] = None
    owner_emp_code: Optional[str] = None
    need_date: Optional[date] = None
    iteration: int
    kind: str
    source: str
    proposed_date: date
    proposed_qty: Optional[float] = None
    supplier_status: Optional[str] = None
    supplier_remark: Optional[str] = None
    previous_date: Optional[date] = None
    status: str
    requested_by: Optional[str] = None
    requested_at: Optional[datetime] = None
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    decision_reason: Optional[str] = None
    asked_date: Optional[date] = None        # "date we need", given on a rejection
    # Derived: days the date moved vs the last approved one, and vs the need date.
    moved_days: Optional[int] = None
    late_days: Optional[int] = None


class CommitmentRequestList(BaseModel):
    items: list[CommitmentRequestOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class CommitmentApproveIn(BaseModel):
    ids: list[int] = Field(default_factory=list)


class CommitmentRejectIn(BaseModel):
    reason: str
    # Optional "date we need": the supplier then just answers Yes / No.
    asked_date: Optional[date] = None


class CommitmentDecisionResult(BaseModel):
    done: list[int] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
