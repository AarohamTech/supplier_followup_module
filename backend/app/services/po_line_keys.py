"""The keys the ERP uses to find a material line in a PO cancel request.

Contract (docs/PO_CANCEL_ERP_API_v2.md, "Line keys"):

=====================  ===========================  ======================
Field                  PO not generated (INDENT)    PO generated (PO)
=====================  ===========================  ======================
RefTrnNo               required                     required
CustMaterialCode       required                     required
PoRefTrnNo             null                         required
PoMaterialCode         null                         required
TrnNo                  as in the feed (optional)    as in the feed (optional)
=====================  ===========================  ======================

The CRM desk feed (GetPendingUserDesk) carries all four; it sends ``0`` / ``""``
for the PO fields while the PO is not generated, which we store and send as
null. They are kept on ``ProcurementRecord`` as ``ref_trn_no``,
``cust_material_code``, ``po_trn_no`` and ``po_material_code``.

``TrnNo`` is the desk feed's own transaction number. It is not a column: it is
read from the stored raw desk row (``crm_raw``), sent as-is, and never blocks a
request when it is missing.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from ..models.procurement import ProcurementRecord

log = logging.getLogger(__name__)

INDENT = "INDENT"
PO = "PO"
NOT_GENERATED = "NOT GENERATED"
REQUIRED = {
    INDENT: ("RefTrnNo", "CustMaterialCode"),
    PO: ("RefTrnNo", "CustMaterialCode", "PoRefTrnNo", "PoMaterialCode"),
}


def to_code(value: Any) -> int | None:
    """A material code as a positive int; None for missing, 0 or non-numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def to_trn(value: Any) -> str | None:
    """A transaction number as text; None for missing, empty or 0."""
    if value is None:
        return None
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return None if s in ("", "0") else s


def keys_from_raw(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Column values for the line keys, from a CRM desk feed row."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "ref_trn_no": to_trn(raw.get("RefTrnNo")),
        "cust_material_code": to_code(raw.get("CustMaterialCode")),
        "po_material_code": to_code(raw.get("PoMaterialCode")),
    }


def cancel_level(rec: ProcurementRecord) -> str:
    status = (rec.po_status or "").strip().upper()
    return INDENT if status == NOT_GENERATED else PO


def trn_no(rec: ProcurementRecord) -> str | None:
    """The desk feed's ``TrnNo`` for ``rec``, from the stored raw row."""
    raw = rec.crm_raw if isinstance(rec.crm_raw, dict) else {}
    return to_trn(raw.get("TrnNo"))


def line_keys(rec: ProcurementRecord) -> dict[str, Any]:
    """The four ERP line keys, the cancel level and the desk ``TrnNo`` for ``rec``.

    Stored columns win; rows not backfilled yet fall back to the raw desk row,
    and RefTrnNo to the customer-order number kept in ``po_no``."""
    raw = rec.crm_raw if isinstance(rec.crm_raw, dict) else {}
    level = cancel_level(rec)
    ref = to_trn(rec.ref_trn_no) or to_trn(raw.get("RefTrnNo"))
    if ref is None and rec.po_no and rec.po_no != rec.supplier_po_no:
        ref = to_trn(rec.po_no)
    out = {
        "CancelLevel": level,
        "TrnNo": trn_no(rec),
        "RefTrnNo": ref,
        "CustMaterialCode": to_code(rec.cust_material_code) or to_code(raw.get("CustMaterialCode")),
        "PoRefTrnNo": to_trn(rec.po_trn_no) or to_trn(raw.get("PoRefTrnNo")),
        "PoMaterialCode": to_code(rec.po_material_code) or to_code(raw.get("PoMaterialCode")),
    }
    if level == INDENT:
        out["PoRefTrnNo"] = None
        out["PoMaterialCode"] = None
    return out


def missing_keys(keys: dict[str, Any]) -> list[str]:
    """Required fields that are empty for this line's cancel level."""
    return [k for k in REQUIRED[keys.get("CancelLevel") or PO] if keys.get(k) in (None, "")]


# ── backfill from the stored raw desk row ────────────────────────────────────
_PG_BACKFILL = text(r"""
UPDATE procurement_records SET
  ref_trn_no = COALESCE(ref_trn_no, NULLIF(NULLIF(TRIM(crm_raw->>'RefTrnNo'), ''), '0')),
  cust_material_code = COALESCE(cust_material_code,
      CASE WHEN TRIM(crm_raw->>'CustMaterialCode') ~ '^0*[1-9][0-9]{0,17}$'
           THEN TRIM(crm_raw->>'CustMaterialCode')::bigint END),
  po_material_code = COALESCE(po_material_code,
      CASE WHEN TRIM(crm_raw->>'PoMaterialCode') ~ '^0*[1-9][0-9]{0,17}$'
           THEN TRIM(crm_raw->>'PoMaterialCode')::bigint END)
WHERE crm_raw IS NOT NULL AND (
     (ref_trn_no IS NULL AND NULLIF(NULLIF(TRIM(crm_raw->>'RefTrnNo'), ''), '0') IS NOT NULL)
  OR (cust_material_code IS NULL AND TRIM(crm_raw->>'CustMaterialCode') ~ '^0*[1-9][0-9]{0,17}$')
  OR (po_material_code IS NULL AND TRIM(crm_raw->>'PoMaterialCode') ~ '^0*[1-9][0-9]{0,17}$')
)
""")


def backfill_line_keys(db: Session) -> int:
    """Fill empty key columns from ``crm_raw`` in the current company schema.
    Idempotent and cheap once done (it only touches rows it can fill). Lines
    without a stored raw row are left alone. Returns rows updated."""
    if db.get_bind().dialect.name == "postgresql":
        n = db.execute(_PG_BACKFILL).rowcount or 0
        db.commit()
        if n:
            log.info("line keys: backfilled %d row(s) from crm_raw", n)
        return n
    n = 0
    rows = db.scalars(select(ProcurementRecord).where(
        ProcurementRecord.crm_raw.isnot(None),
        or_(ProcurementRecord.ref_trn_no.is_(None), ProcurementRecord.cust_material_code.is_(None),
            ProcurementRecord.po_material_code.is_(None)),
    )).all()
    for r in rows:
        vals = keys_from_raw(r.crm_raw)
        changed = False
        for col, v in vals.items():
            if getattr(r, col) is None and v is not None:
                setattr(r, col, v)
                changed = True
        n += changed
    db.commit()
    return n
