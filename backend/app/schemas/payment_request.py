"""Request bodies for payment requests + Account Workload cell edits.

Requester edits carry `version` (the version they were looking at) so a stale
form can't overwrite a newer one. Account cell edits carry `expected`: the
value the user saw in that cell. If someone changed the cell since, the edit
is refused with 409 instead of silently overwriting them.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class PaymentRequestIn(BaseModel):
    # Optional link to one of the requester's supplier POs (prefills the form).
    supplier_po_no: Optional[str] = Field(default=None, max_length=64)
    supplier_name: Optional[str] = Field(default=None, max_length=255)
    supplier_gst_number: Optional[str] = Field(default=None, max_length=32)
    requested_amount: Optional[float] = None
    material_description: Optional[str] = Field(default=None, max_length=4000)
    delivery_days: Optional[int] = None
    customer_name: Optional[str] = Field(default=None, max_length=255)
    customer_po_no: Optional[str] = Field(default=None, max_length=64)
    sale_bill_no: Optional[str] = Field(default=None, max_length=64)
    customer_contact_person: Optional[str] = Field(default=None, max_length=255)
    # Picked from the form's dropdowns (the Google Form's lists).
    company_name: Optional[str] = Field(default=None, max_length=255)
    hariom_person: Optional[str] = Field(default=None, max_length=255)
    request_remarks: Optional[str] = Field(default=None, max_length=4000)


class PaymentRequestCreate(PaymentRequestIn):
    submit: bool = False


class PaymentRequestUpdate(PaymentRequestIn):
    version: Optional[int] = None


class VersionIn(BaseModel):
    version: Optional[int] = None


class CellEditIn(BaseModel):
    field: str = Field(max_length=32)
    value: Any = None
    # The value the user saw in the cell before editing it.
    expected: Any = None
