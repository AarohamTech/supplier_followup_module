"""Helpers for creating/querying CommunicationMessage rows.

This is the only writer that other services/workers should use so that all
business invariants (linkage, status vocab, dedupe) stay in one place.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.communication_message import (
    MESSAGE_DIRECTIONS,
    MESSAGE_STATUSES,
    CommunicationMessage,
)
from ..models.procurement import ProcurementRecord
from ..models.supplier import SupplierMaster
from ..models.supplier_email import SupplierEmail

log = logging.getLogger(__name__)


# Delivery-status daemons — never a person, never a supplier. Covers the
# common (and the misspelled) variants seen in real bounce senders.
_BOUNCE_LOCALPART_RE = re.compile(
    r"^(mailer-d(?:ae|ea)mon|postmaster|bounce|no-?reply)", re.IGNORECASE
)


def internal_mail_domains() -> set[str]:
    """The company's own mail domains: derived from the configured mailboxes,
    plus any comma-separated extras in INTERNAL_MAIL_DOMAINS."""
    domains: set[str] = set()
    for account in (
        getattr(settings, "IMAP_USER", None),
        getattr(settings, "SMTP_USER", None),
    ):
        if account and "@" in account:
            domains.add(account.rsplit("@", 1)[-1].strip().lower())
    for extra in (getattr(settings, "INTERNAL_MAIL_DOMAINS", "") or "").split(","):
        if extra.strip():
            domains.add(extra.strip().lower())
    return domains


def is_internal_sender(email: str | None) -> bool:
    """True when a sender must never be attributed to a supplier: our own
    staff (supplier mappings legitimately carry staff addresses in cc /
    escalation, so an array match is NOT proof the mail came from the
    supplier) and bounce daemons (their bodies quote our own PO mails, which
    the PO body-scan would otherwise link back to a supplier)."""
    if not email or "@" not in email:
        return False
    local, _, domain = email.strip().lower().rpartition("@")
    if _BOUNCE_LOCALPART_RE.match(local):
        return True
    return domain in internal_mail_domains()


def _validate(direction: str, status: str) -> None:
    if direction not in MESSAGE_DIRECTIONS:
        raise ValueError(f"direction must be one of {MESSAGE_DIRECTIONS}")
    if status not in MESSAGE_STATUSES:
        raise ValueError(f"status must be one of {MESSAGE_STATUSES}")


_REPLY_PREFIX_RE = re.compile(r"^\s*(re|fwd|fw)\s*:\s*", re.IGNORECASE)


def normalize_subject(subject: str | None) -> str:
    """Canonical key for grouping a mail conversation by subject.

    Strips any number of leading Re:/Fwd:/Fw: prefixes, collapses whitespace and
    lowercases so "Re: Quotation request" and "quotation request" group together.
    """
    s = (subject or "").strip()
    while True:
        stripped = _REPLY_PREFIX_RE.sub("", s, count=1).strip()
        if stripped == s:
            break
        s = stripped
    return re.sub(r"\s+", " ", s).lower()


def reply_subject(subject: str | None) -> str:
    """Subject line for a reply: original prefixed with "Re: " (once), case kept."""
    s = (subject or "").strip()
    if not s:
        return "Re:"
    return s if s.lower().startswith("re:") else f"Re: {s}"


def find_supplier_by_email(db: Session, email: str | None) -> tuple[int | None, str | None]:
    """Lookup supplier by an email present in to/cc/bcc/escalation arrays.

    Internal senders never resolve: staff addresses live in cc/escalation
    arrays by design, so matching them would attribute the company's own
    forwards to the supplier (the Vedant Tools bug)."""
    if not email:
        return None, None
    if is_internal_sender(email):
        return None, None
    email_lc = email.strip().lower()
    if not email_lc:
        return None, None
    rows = db.scalars(select(SupplierEmail).where(SupplierEmail.is_active.is_(True))).all()
    for row in rows:
        emails: list[str] = []
        for arr in (row.to_emails, row.cc_emails, row.bcc_emails, row.escalation_emails):
            if arr:
                emails.extend(arr)
        if any(e and e.strip().lower() == email_lc for e in emails):
            return row.supplier_id, row.supplier_name
    return None, None


def find_procurement_record(
    db: Session,
    supplier_po_no: str | None,
    subject: str | None,
    body: str | None,
    supplier_name: str | None = None,
) -> Optional[ProcurementRecord]:
    """Best-effort match of an incoming mail to a procurement record.

    The CRM PoNo counter (`supplier_po_no`) is recycled across suppliers, so
    every match is scoped to the sender's supplier when it is known. Suppliers
    usually quote their own PO document number (`po_short_ref`, e.g.
    2627-001703) rather than our internal counter, so that reference is matched
    too — and first, since it is the more specific number.

    Where to look, in order: the parsed hint, then the subject, then what the
    sender wrote in this mail (above the quoted history), then the whole body.
    Within one text the number that appears FIRST wins — a reply's quoted
    history often mentions other POs of the same supplier.

    Sender not mapped to a supplier (``supplier_name`` empty): only a PO
    document number that belongs to exactly one supplier is matched; a bare
    counter is never matched, since it can belong to several suppliers.
    """
    scoped_name = (supplier_name or "").strip().upper() or None

    def _scoped(stmt):
        if scoped_name:
            stmt = stmt.where(func.upper(ProcurementRecord.supplier_name) == scoped_name)
        return stmt

    def _by_ref(ref: str) -> Optional[ProcurementRecord]:
        stmt = select(ProcurementRecord).where(func.upper(ProcurementRecord.po_short_ref) == ref.upper())
        if not scoped_name:
            names = {
                (n or "").strip().upper()
                for n in db.scalars(stmt.with_only_columns(ProcurementRecord.supplier_name).distinct())
            }
            if len(names) != 1:
                return None  # unknown, or shared by several suppliers: don't guess
        return db.scalar(_scoped(stmt).order_by(ProcurementRecord.created_at.desc()))

    def _by_counter(po: str) -> Optional[ProcurementRecord]:
        if not scoped_name:
            return None  # recycled across suppliers
        return db.scalar(
            _scoped(select(ProcurementRecord).where(ProcurementRecord.supplier_po_no == po))
            .order_by(ProcurementRecord.created_at.desc())
        )

    # The parsed "PO number" may be either our counter or the supplier's own
    # document reference — try both, most specific first.
    if supplier_po_no:
        hint = supplier_po_no.strip()
        rec = _by_ref(hint) or _by_counter(hint)
        if rec:
            return rec

    texts: list[str] = []
    from .mail_parser_service import primary_reply_section

    for text in (subject, primary_reply_section(body), body):
        if text and text.strip() and text not in texts:
            texts.append(text)
    if not texts:
        return None

    refs = [p for p in db.scalars(_scoped(select(ProcurementRecord.po_short_ref)).distinct()) if p]
    counters = (
        [p for p in db.scalars(_scoped(select(ProcurementRecord.supplier_po_no)).distinct()) if p]
        if scoped_name
        else []
    )

    def _hits(text_upper: str, numbers: list[str]) -> list[tuple[int, int, str]]:
        # Standalone-token matches only ("PO-12" must not hit inside "PO-1234").
        out = []
        for po in numbers:
            pattern = r"(?<![A-Za-z0-9])" + re.escape(po.upper()) + r"(?![A-Za-z0-9])"
            out.extend((m.start(), m.end(), po) for m in re.finditer(pattern, text_upper))
        return out

    for text in texts:
        upper = text.upper()
        ref_hits = _hits(upper, refs)
        # A counter inside a matched document number (e.g. "001703" inside
        # "2627-001703") is part of that number, not a separate PO.
        counter_hits = [
            h for h in _hits(upper, counters)
            if not any(rs <= h[0] and h[1] <= re_ for rs, re_, _ in ref_hits)
        ]
        candidates = [(s, -(e - s), 0, po) for s, e, po in ref_hits] + [
            (s, -(e - s), 1, po) for s, e, po in counter_hits
        ]
        # Earliest first; at the same spot the longer number, then a document number.
        for _start, _neg_len, kind, po in sorted(candidates):
            rec = _by_ref(po) if kind == 0 else _by_counter(po)
            if rec:
                return rec
    return None


def message_exists(db: Session, message_uid: str | None) -> bool:
    if not message_uid:
        return False
    return db.scalar(
        select(func.count(CommunicationMessage.id)).where(
            CommunicationMessage.message_uid == message_uid
        )
    ) > 0


def create_message(
    db: Session,
    *,
    direction: str,
    status: str,
    supplier_id: int | None = None,
    supplier_name: str | None = None,
    procurement_record_id: int | None = None,
    supplier_po_no: str | None = None,
    customer_mail_id: int | None = None,
    subject: str | None = None,
    body: str | None = None,
    body_html: str | None = None,
    sender_email: str | None = None,
    receiver_email: str | None = None,
    to_emails: list[str] | None = None,
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
    mail_type: str | None = None,
    message_uid: str | None = None,
    in_reply_to: str | None = None,
    parsed_status: str | None = None,
    parsed_qty: float | None = None,
    parsed_date: datetime | None = None,
    parsed_payload: dict[str, Any] | None = None,
    raw_payload: dict[str, Any] | None = None,
    received_at: datetime | None = None,
    sent_at: datetime | None = None,
    commit: bool = True,
) -> CommunicationMessage:
    _validate(direction, status)
    msg = CommunicationMessage(
        direction=direction,
        status=status,
        channel="EMAIL",
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        procurement_record_id=procurement_record_id,
        supplier_po_no=supplier_po_no,
        customer_mail_id=customer_mail_id,
        subject=subject,
        body=body,
        body_html=body_html,
        sender_email=sender_email,
        receiver_email=receiver_email,
        to_emails=to_emails or [],
        cc_emails=cc_emails or [],
        bcc_emails=bcc_emails or [],
        mail_type=mail_type,
        message_uid=message_uid,
        in_reply_to=in_reply_to,
        parsed_status=parsed_status,
        parsed_qty=parsed_qty,
        parsed_date=parsed_date,
        parsed_payload=parsed_payload,
        raw_payload=raw_payload,
        received_at=received_at,
        sent_at=sent_at,
    )
    db.add(msg)
    if commit:
        db.commit()
        db.refresh(msg)
    else:
        db.flush()
    return msg


def queue_outgoing_message(
    db: Session,
    *,
    supplier_id: int | None = None,
    supplier_name: str | None = None,
    procurement_record_id: int | None = None,
    supplier_po_no: str | None = None,
    customer_mail_id: int | None = None,
    subject: str | None = None,
    body: str | None = None,
    body_html: str | None = None,
    receiver_email: str | None = None,
    to_emails: list[str] | None = None,
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
    mail_type: str | None = None,
    mail_history_id: int | None = None,
    in_reply_to: str | None = None,
    commit: bool = True,
) -> CommunicationMessage:
    payload: dict[str, Any] | None = None
    if mail_history_id is not None:
        payload = {"mail_history_id": mail_history_id}

    resolved_receiver = receiver_email
    if not resolved_receiver:
        for email in to_emails or []:
            if email:
                resolved_receiver = email
                break

    return create_message(
        db,
        direction="OUTGOING",
        status="READY",
        supplier_id=supplier_id,
        supplier_name=supplier_name,
        procurement_record_id=procurement_record_id,
        supplier_po_no=supplier_po_no,
        customer_mail_id=customer_mail_id,
        subject=subject,
        body=body,
        body_html=body_html,
        receiver_email=resolved_receiver,
        to_emails=to_emails,
        cc_emails=cc_emails,
        bcc_emails=bcc_emails,
        mail_type=mail_type,
        in_reply_to=in_reply_to,
        raw_payload=payload,
        commit=commit,
    )


def mark_status(
    db: Session, message_id: int, status: str, error: str | None = None, commit: bool = True
) -> CommunicationMessage | None:
    msg = db.get(CommunicationMessage, message_id)
    if not msg:
        return None
    if status not in MESSAGE_STATUSES:
        raise ValueError(f"status must be one of {MESSAGE_STATUSES}")
    msg.status = status
    if error is not None:
        msg.error_message = error
    if status == "SENT":
        msg.sent_at = datetime.utcnow()
    if commit:
        db.commit()
        db.refresh(msg)
    return msg


def attach_supplier(
    db: Session, msg: CommunicationMessage, supplier_id: int | None, supplier_name: str | None
) -> None:
    if supplier_id and not msg.supplier_id:
        msg.supplier_id = supplier_id
    if supplier_name and not msg.supplier_name:
        msg.supplier_name = supplier_name


def resolve_supplier_id_by_name(db: Session, name: str | None) -> int | None:
    if not name:
        return None
    row = db.scalar(
        select(SupplierMaster).where(
            func.upper(SupplierMaster.supplier_name) == name.strip().upper()
        )
    )
    return row.id if row else None
