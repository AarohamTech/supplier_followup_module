"""Request bodies for payment requests + the Account Workload actions.

Every state-changing Account action carries `version` — the version of the
request the user was looking at. A stale version is refused with 409, so two
Account employees can never both approve (or approve + reject) the same request.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class PaymentRequestIn(BaseModel):
    supplier_po_no: Optional[str] = Field(default=None, max_length=64)
    # Disambiguates a PO counter the CRM recycled across suppliers.
    supplier_name: Optional[str] = Field(default=None, max_length=255)
    supplier_gst_number: Optional[str] = Field(default=None, max_length=32)
    material_description: Optional[str] = Field(default=None, max_length=4000)
    delivery_days: Optional[int] = None
    requested_amount: Optional[float] = None
    request_remarks: Optional[str] = Field(default=None, max_length=4000)


class PaymentRequestCreate(PaymentRequestIn):
    submit: bool = False


class PaymentRequestUpdate(PaymentRequestIn):
    version: Optional[int] = None


class VersionIn(BaseModel):
    version: Optional[int] = None


class StatusRemarksIn(VersionIn):
    status: str
    remarks: Optional[str] = Field(default=None, max_length=4000)


class RemarksIn(VersionIn):
    remarks: Optional[str] = Field(default=None, max_length=4000)


class ApproveIn(VersionIn):
    approved_amount: Optional[float] = None
    remarks: Optional[str] = Field(default=None, max_length=4000)


class RejectIn(VersionIn):
    reason: str = Field(max_length=4000)


class AssignIn(VersionIn):
    assignee_id: Optional[int] = None


class PaymentUpdateIn(VersionIn):
    status: str
    amount: Optional[float] = None
    payment_date: Optional[date] = None
    reference: Optional[str] = Field(default=None, max_length=128)
    remarks: Optional[str] = Field(default=None, max_length=4000)
    attachment_ids: Optional[list[int]] = None
