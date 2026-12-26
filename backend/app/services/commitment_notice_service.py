"""What happens after the buyer approves or rejects committed dispatch dates.

- The supplier gets ONE email per PO listing every material just decided
  (approved / rejected + the reason), with the no-login link to send a new
  date for the rejected ones. Before, only a supplier-portal bell was raised,
  so a supplier working from the email link never heard about a rejection.
- Each rejection also opens a follow-up task for the buyer who rejected it
  ("Date rejected — call the supplier"), so the real problem gets sorted out.

Best-effort: a failure here is logged and never undoes the decision.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from html import escape
from typing import Any

from sqlalchemy.orm import Session

from ..models.commitment_request import CommitmentRequest
from ..models.communication_task import CommunicationTask
from ..models.procurement import ProcurementRecord
from ..models.user import User
from . import brand_email, po_ack_service, po_followup_service
from . import communication_message_service as msg_service

log = logging.getLogger(__name__)

MAIL_TYPE = "COMMITMENT_DECISION"


def _fmt(d: Any) -> str:
    try:
        return d.strftime("%d %b %Y")
    except AttributeError:
        return str(d or "-")


def _actor(user: User) -> str:
    return (user.full_name or user.email or user.username or f"user {user.id}")[:128]


def _groups(decided: list[CommitmentRequest]) -> dict[tuple[str, str], list[CommitmentRequest]]:
    out: dict[tuple[str, str], list[CommitmentRequest]] = {}
    for r in decided:
        out.setdefault(((r.supplier_name or "").strip().upper(), r.supplier_po_no or ""), []).append(r)
    return out


def _answer_link(link: str | None, answer: str, rid: int) -> str | None:
    if not link:
        return None
    base = link.split("#", 1)[0]
    return f"{base}?answer={answer}&line={rid}#dates"


def _asked_cell(r: CommitmentRequest, link: str | None) -> str:
    """Rejected with a "date we need": ask Yes / No instead of a new date."""
    yes = _answer_link(link, "yes", r.procurement_record_id)
    no = _answer_link(link, "no", r.procurement_record_id)
    buttons = (
        f"<div style='margin-top:8px;'>"
        f"<a href='{escape(yes)}' style='display:inline-block;background:#15803d;color:#fff;text-decoration:none;"
        f"padding:6px 14px;border-radius:6px;font-weight:700;font-size:12px;margin-right:6px;'>Yes, I can</a>"
        f"<a href='{escape(no)}' style='display:inline-block;background:#b91c1c;color:#fff;text-decoration:none;"
        f"padding:6px 14px;border-radius:6px;font-weight:700;font-size:12px;'>No</a></div>"
    ) if yes and no else ""
    return (
        f"{escape(r.decision_reason or '')}<br><b>Can you dispatch by {escape(_fmt(r.asked_date))}?</b>{buttons}"
    )


def _mail_html(supplier: str, po: str, reqs: list[CommitmentRequest], link: str | None) -> str:
    rows = "".join(
        "<tr>"
        f"<td style='padding:6px 8px;border:1px solid #e5e7eb;'>{escape(r.material_name or '')}</td>"
        f"<td style='padding:6px 8px;border:1px solid #e5e7eb;white-space:nowrap;'>{escape(_fmt(r.proposed_date))}</td>"
        + (
            "<td style='padding:6px 8px;border:1px solid #e5e7eb;color:#15803d;font-weight:700;'>Approved</td>"
            "<td style='padding:6px 8px;border:1px solid #e5e7eb;'>Date fixed</td>"
            if r.status == "APPROVED" else
            "<td style='padding:6px 8px;border:1px solid #e5e7eb;color:#b91c1c;font-weight:700;'>Not accepted</td>"
            + (
                f"<td style='padding:6px 8px;border:1px solid #e5e7eb;'>{_asked_cell(r, link)}</td>"
                if r.asked_date else
                f"<td style='padding:6px 8px;border:1px solid #e5e7eb;'>{escape(r.decision_reason or '')}</td>"
            )
        )
        + "</tr>"
        for r in reqs
    )
    any_rejected = any(r.status == "REJECTED" and not r.asked_date for r in reqs)
    button = (
        "<div style='margin:16px 0 4px;text-align:center;'>"
        f"<a href='{escape(link)}' style='display:inline-block;background:#E11D2E;color:#ffffff;"
        "text-decoration:none;padding:11px 22px;border-radius:8px;font-weight:700;font-size:14px;'>"
        "Send a new committed date</a>"
        "<p style='font-size:12px;color:#475569;margin:8px 0 0;'>No login needed.</p></div>"
    ) if any_rejected and link else ""
    intro = (
        "Some of the committed dispatch dates you sent were not accepted. Please see the reason. "
        "Where we give the date we need, just answer Yes or No; otherwise send a new date."
        if any(r.status == "REJECTED" for r in reqs) else
        "Your committed dispatch dates were approved. These dates are now fixed."
    )
    inner = (
        brand_email.header_html("Committed dispatch dates")
        + "<div style='padding:20px;color:#1f2937;font-size:13px;line-height:1.5;'>"
        f"<p style='margin:0 0 12px;'>Dear {escape(supplier)},</p>"
        f"<p style='margin:0 0 12px;'>PO <b>{escape(po)}</b>: {intro}</p>"
        "<table style='border-collapse:collapse;width:100%;font-size:13px;'>"
        "<tr style='background:#f8fafc;'>"
        "<th style='padding:6px 8px;border:1px solid #e5e7eb;text-align:left;'>Material</th>"
        "<th style='padding:6px 8px;border:1px solid #e5e7eb;text-align:left;'>Your date</th>"
        "<th style='padding:6px 8px;border:1px solid #e5e7eb;text-align:left;'>Decision</th>"
        "<th style='padding:6px 8px;border:1px solid #e5e7eb;text-align:left;'>Remark</th></tr>"
        f"{rows}</table>{button}</div>"
        + brand_email.footer_html("This is an automated message from the H-Connect supplier follow-up system.")
    )
    return brand_email.shell(inner)


def _mail_text(supplier: str, po: str, reqs: list[CommitmentRequest], link: str | None) -> str:
    lines = [f"Dear {supplier},", "", f"PO {po} — committed dispatch dates:"]
    for r in reqs:
        if r.status == "APPROVED":
            lines.append(f"- {r.material_name}: {_fmt(r.proposed_date)} — APPROVED (date fixed)")
        else:
            lines.append(f"- {r.material_name}: {_fmt(r.proposed_date)} — NOT ACCEPTED: {r.decision_reason}")
            if r.asked_date:
                lines.append(f"  Can you dispatch by {_fmt(r.asked_date)}?"
                             f" Yes: {_answer_link(link, 'yes', r.procurement_record_id)}"
                             f"  No: {_answer_link(link, 'no', r.procurement_record_id)}")
    if link and any(r.status == "REJECTED" and not r.asked_date for r in reqs):
        lines += ["", f"Send a new committed date (no login needed): {link}"]
    return "\n".join(lines)


def _mail_supplier(db: Session, reqs: list[CommitmentRequest]) -> bool:
    first = reqs[0]
    rec = db.get(ProcurementRecord, first.procurement_record_id)
    supplier = (rec.supplier_name if rec else None) or first.supplier_name or "Supplier"
    sid, to, cc, bcc, _esc, active = po_followup_service._supplier_meta(db, supplier)
    if not active or not to:
        log.info("[commitment] no active email mapping for %s — decision mail skipped", supplier)
        return False
    po = first.po_short_ref or first.supplier_po_no or "-"
    link = po_ack_service.commit_url_for_group({
        "supplier_name": supplier,
        "supplier_po_no": first.supplier_po_no,
        "po_ref": first.po_short_ref,
        "anchor_record_id": first.procurement_record_id,
    })
    rejected = [r for r in reqs if r.status == "REJECTED"]
    if rejected and all(r.asked_date for r in rejected):
        subject = f"PO {po}: can you dispatch by {_fmt(min(r.asked_date for r in rejected))}? Please answer Yes or No"
    elif rejected:
        subject = f"PO {po}: committed date not accepted — please send a new date"
    else:
        subject = f"PO {po}: committed dispatch dates approved"
    msg_service.queue_outgoing_message(
        db,
        supplier_id=sid,
        supplier_name=supplier,
        procurement_record_id=first.procurement_record_id,
        supplier_po_no=first.supplier_po_no,
        subject=subject,
        body=_mail_text(supplier, po, reqs, link),
        body_html=_mail_html(supplier, po, reqs, link),
        to_emails=to,
        cc_emails=cc,
        bcc_emails=bcc,
        mail_type=MAIL_TYPE,
        commit=False,
    )
    return True


def _task_for_rejections(db: Session, reqs: list[CommitmentRequest], user: User) -> CommunicationTask:
    first = reqs[0]
    po = first.po_short_ref or first.supplier_po_no or "-"
    lines = "\n".join(
        f"- {r.material_name}: {_fmt(r.proposed_date)} rejected — {r.decision_reason}"
        + (f" (we asked for {_fmt(r.asked_date)})" if r.asked_date else "")
        for r in reqs
    )
    task = CommunicationTask(
        supplier_id=first.supplier_id,
        supplier_name=first.supplier_name,
        supplier_po_no=first.supplier_po_no,
        procurement_record_id=first.procurement_record_id,
        material_name=first.material_name if len(reqs) == 1 else f"{len(reqs)} materials",
        title=f"Date rejected: PO {po} — follow up with {first.supplier_name or 'the supplier'}",
        description=(
            "Committed dispatch date(s) rejected. Call the supplier, find the real problem and "
            "agree a new date (they were emailed a link to send it).\n" + lines
        ),
        task_source="SUPPLIER",
        priority="HIGH",
        status="TODO",
        signal="RED",
        assigned_to=_actor(user),
        assigned_to_user_id=user.id,
        assigned_by="System",
        assigned_at=datetime.utcnow(),
        created_by_user_id=user.id,
        due_date=datetime.utcnow() + timedelta(days=1),
        watchers=[],
    )
    db.add(task)
    return task


def after_decision(db: Session, decided: list[CommitmentRequest], user: User) -> dict[str, int]:
    """Email the supplier (one mail per PO) and open a task per PO with rejections."""
    mails = tasks = 0
    for reqs in _groups([r for r in decided if r.status in ("APPROVED", "REJECTED")]).values():
        try:
            with db.begin_nested():
                if _mail_supplier(db, reqs):
                    mails += 1
        except Exception:  # noqa: BLE001
            log.exception("[commitment] decision mail failed for PO %s", reqs[0].supplier_po_no)
        rejected = [r for r in reqs if r.status == "REJECTED"]
        if rejected:
            try:
                with db.begin_nested():
                    _task_for_rejections(db, rejected, user)
                    tasks += 1
            except Exception:  # noqa: BLE001
                log.exception("[commitment] rejection task failed for PO %s", reqs[0].supplier_po_no)
    db.commit()
    return {"mails": mails, "tasks": tasks}
