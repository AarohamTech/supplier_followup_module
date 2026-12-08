"""Which PO lines a SUPPLIER may see or be mailed about.

Two gates, both required:

1. CRM approval. The CRM desk feed carries every PO line regardless of approval:
   ``PoStatus`` is ``APPROVED``, ``NOT APPROVED`` or ``NOT GENERATED``. Only the
   explicit "NOT …" states are hidden. A NULL status (legacy rows) or any other
   value (``CONFIRMED`` / ``DISPATCHED`` … written back from supplier replies)
   stays visible, so a PO does not vanish the moment the supplier replies.
2. Employee release (po_release_service). A PO arriving from the CRM API waits as
   PENDING until an employee releases it; ON_HOLD keeps it hidden. NULL means the
   line predates the gate and stays visible as before.

One predicate, used by every supplier-facing query: the portal, auto follow-up
mails, the portal assistant and the Communication Hub. Staff and employees still
see every line in their own views (to chase approvals internally).
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_
from sqlalchemy.sql import ColumnElement

from ..models.procurement import ProcurementRecord

APPROVED = "APPROVED"
_HIDDEN_PREFIX = "NOT "

RELEASE_PENDING = "PENDING"
RELEASED = "RELEASED"
RELEASE_ON_HOLD = "ON_HOLD"


def is_awaiting_approval(po_status: str | None) -> bool:
    """True for the feed's NOT APPROVED / NOT GENERATED states."""
    return (po_status or "").strip().upper().startswith(_HIDDEN_PREFIX)


def is_released(release_status: str | None) -> bool:
    return release_status is None or release_status.upper() == RELEASED


def is_supplier_visible(rec: ProcurementRecord) -> bool:
    return not is_awaiting_approval(rec.po_status) and is_released(rec.release_status)


def crm_approved_clause(model: type[ProcurementRecord] = ProcurementRecord) -> ColumnElement[bool]:
    """SQL form of ``not is_awaiting_approval(po_status)``."""
    status = func.upper(func.trim(model.po_status))
    return or_(model.po_status.is_(None), status.notlike(f"{_HIDDEN_PREFIX}%"))


def released_clause(model: type[ProcurementRecord] = ProcurementRecord) -> ColumnElement[bool]:
    return or_(model.release_status.is_(None), model.release_status == RELEASED)


def supplier_visible_clause(model: type[ProcurementRecord] = ProcurementRecord) -> ColumnElement[bool]:
    """SQL form of :func:`is_supplier_visible` for ``select().where(...)``."""
    return and_(crm_approved_clause(model), released_clause(model))
