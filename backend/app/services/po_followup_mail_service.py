"""PO follow-up mail generation and automatic queueing."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html import escape
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.mail_history import MailHistory
from ..models.procurement import ProcurementRecord
from .po_visibility import is_supplier_visible, supplier_visible_clause
from .po_open_lines import chaseable_line_clause, is_chaseable_line
from . import ai_service, brand_email, communication_message_service as msg_service
from . import embeddings_service, followup_audit_service, po_followup_service, vector_store
from .followup_engine import apply_followup_logic

log = logging.getLogger(__name__)
from .mail_template_service import (
    PO_MAIL_TYPE_BY_SIGNAL,
    build_po_group_context,
    pick_po_template,
    render,
    render_po_materials_table_html,
    render_po_reply_table_html,
    _fmt_date,
)

TYPE_LABELS_PO = {
    "PO_FOLLOWUP_GREEN": "PO Follow-up",
    "PO_FOLLOWUP_YELLOW": "PO Reminder",
    "PO_FOLLOWUP_RED": "Urgent PO Follow-up",
    "PO_FOLLOWUP_BLACK": "Critical PO Escalation",
    "PO_FOLLOWUP_GROUP": "PO Follow-up",
}

ACTIVE_AUTO_STATUSES = {"READY", "SENT", "FAILED"}


@dataclass(frozen=True)
class PoMailQueueResult:
    created: bool
    reused_existing: bool = False
    skipped_reason: str | None = None
    history_id: int | None = None
    message_id: int | None = None
    procurement_record_id: int | None = None
    supplier_name: str | None = None
    supplier_po_no: str | None = None
    mail_type: str | None = None
    overall_signal: str | None = None
    material_count: int = 0
    to_emails: list[str] | None = None
    cc_emails: list[str] | None = None
    bcc_emails: list[str] | None = None
    escalation_emails: list[str] | None = None
    subject: str | None = None
    body: str | None = None
    body_html: str | None = None
    materials: list[dict[str, Any]] | None = None
    notes: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "created": self.created,
            "reused_existing": self.reused_existing,
            "skipped_reason": self.skipped_reason,
            "history_id": self.history_id,
            "message_id": self.message_id,
            "procurement_record_id": self.procurement_record_id,
            "supplier_name": self.supplier_name,
            "supplier_po_no": self.supplier_po_no,
            "mail_type": self.mail_type,
            "overall_signal": self.overall_signal,
            "material_count": self.material_count,
            "to_emails": self.to_emails or [],
            "cc_emails": self.cc_emails or [],
            "bcc_emails": self.bcc_emails or [],
            "escalation_emails": self.escalation_emails or [],
            "subject": self.subject,
            "body": self.body,
            "body_html": self.body_html,
            "materials": self.materials or [],
            "notes": self.notes,
        }


def _po_subject(mail_type: str, supplier_name: str | None, po_no: str, count: int) -> str:
    label = TYPE_LABELS_PO.get(mail_type, "PO Follow-up")
    return f"{label} | PO No. {po_no} | {count} material(s) | {supplier_name or ''}".strip()


def _group_po_display(group: dict[str, Any]) -> str:
    """Supplier-facing PO number for mail subjects/bodies: the PO document
    reference (CRM PoShortRefTrnNo, e.g. 2627-001703) when the feed gave one,
    else the internal counter. The counter (CRM PoNo) is recycled across
    suppliers and is NOT the number printed on the supplier's PO document."""
    return str(group.get("po_ref") or group.get("supplier_po_no") or "-")


def _portal_po_url(po_no: str | None) -> str | None:
    """Deep link to the supplier portal PO page (commitment form)."""
    base = (settings.APP_BASE_URL or "").strip().rstrip("/")
    if not base or not po_no:
        return None
    from urllib.parse import quote

    return f"{base}/portal/pos/{quote(str(po_no))}"


def _commitment_instruction_text(po_no: str | None) -> str:
    url = _portal_po_url(po_no)
    if url:
        return (
            "Please provide a committed dispatch date for each material in the "
            f"supplier portal:\n{url}"
        )
    return (
        "Please log in to the supplier portal and provide a committed dispatch "
        "date for each material."
    )


def _po_fallback_body(group: dict[str, Any], table_text: str) -> str:
    return (
        f"Dear {group.get('supplier_name') or 'Supplier'},\n\n"
        f"Status update is required for PO No. {_group_po_display(group)}.\n"
        f"Overall signal: {group.get('overall_signal')}.\n"
        f"Earliest required dispatch: {_fmt_date(group.get('earliest_due_date')) or '-'}.\n\n"
        "Material-wise summary:\n"
        f"{table_text}\n\n"
        f"{_commitment_instruction_text(group.get('supplier_po_no'))}\n\n"
        "Regards,\nProcurement"
    )


def _po_body_html(
    group: dict[str, Any],
    table_html: str,
    reply_table_html: str | None = None,
    intro_html: str | None = None,
) -> str:
    supplier = escape(str(group.get("supplier_name") or "Supplier"))
    po_no = escape(_group_po_display(group))
    count = escape(str(group.get("material_count") or 0))
    signal = escape(str(group.get("overall_signal") or "GREEN"))
    due = escape(str(_fmt_date(group.get("earliest_due_date")) or "-"))
    signal_bg = {
        "GREEN": "#dcfce7",
        "YELLOW": "#fef9c3",
        "RED": "#fee2e2",
        "BLACK": "#111827",
    }.get(signal.upper(), "#e2e8f0")
    signal_fg = "#f9fafb" if signal.upper() == "BLACK" else "#0f172a"

    # New flow: instead of asking the supplier to reply with a table, send them
    # to the portal commitment form via a clear call-to-action button.
    # Prefer the signed no-login page (set by the caller); else the portal.
    commit_url = group.get("commit_url") or _portal_po_url(group.get("supplier_po_no"))
    no_login = bool(group.get("commit_url"))
    if commit_url:
        reply_block = (
            "<div style=\"margin:18px 0 4px;text-align:center;\">"
            f"<a href=\"{escape(commit_url)}\" style=\"display:inline-block;background:#E11D2E;"
            "color:#ffffff;text-decoration:none;padding:11px 22px;border-radius:8px;"
            "font-weight:700;font-size:14px;\">Provide / update commitment dates</a>"
            "<p style=\"font-size:12px;color:#475569;margin:8px 0 0;\">"
            + (
                "Enter a committed dispatch date for each material on this PO — "
                "no login needed.</p></div>"
                if no_login else
                "Open the secure supplier portal to enter a committed dispatch date for "
                "each material on this PO.</p></div>"
            )
        )
    else:
        reply_block = (
            "<p style=\"margin:16px 0 4px;font-weight:600;color:#B01624;\">"
            "Please log in to the supplier portal to provide a committed dispatch "
            "date for each material.</p>"
        )

    # PO acknowledgement call-to-action (only while not yet acknowledged —
    # the caller puts a signed `ack_url` on the group, else it is absent).
    ack_url = group.get("ack_url")
    ack_block = (
        "<div style=\"margin:0 0 16px;padding:12px 14px;border:1px solid #bbf7d0;"
        "background:#f0fdf4;border-radius:8px;text-align:center;\">"
        "<p style=\"margin:0 0 8px;font-size:13px;color:#14532d;\">"
        "Please confirm that you have received this purchase order.</p>"
        f"<a href=\"{escape(ack_url)}\" style=\"display:inline-block;background:#15803d;"
        "color:#ffffff;text-decoration:none;padding:10px 22px;border-radius:8px;"
        "font-weight:700;font-size:14px;\">Acknowledge PO</a>"
        "<p style=\"margin:8px 0 0;font-size:11px;color:#475569;\">"
        "One click — no login needed.</p></div>"
    ) if ack_url else ""

    # Dates our team rejected, with the reason, so the supplier sends a new one.
    rejected = group.get("rejected_lines") or []
    reject_block = (
        "<div style=\"margin:0 0 16px;padding:12px 14px;border:1px solid #fecaca;"
        "background:#fef2f2;border-radius:8px;\">"
        "<p style=\"margin:0 0 6px;font-size:13px;font-weight:700;color:#991b1b;\">"
        "Committed date not accepted — please send a new date</p>"
        "<ul style=\"margin:0;padding-left:18px;font-size:13px;color:#7f1d1d;\">"
        + "".join(
            f"<li><b>{escape(str(r.get('material_name') or ''))}</b>: "
            f"{escape(str(_fmt_date(r.get('proposed_date')) or ''))} — "
            f"{escape(str(r.get('reason') or ''))}"
            + (f" — <b>we need it by {escape(str(_fmt_date(r.get('asked_date')) or ''))}</b>"
               if r.get("asked_date") else "")
            + "</li>"
            for r in rejected
        )
        + "</ul></div>"
    ) if rejected else ""

    inner = (
        brand_email.header_html("Procurement Follow-up")
        + "<div style=\"padding:20px;color:#1f2937;font-size:13px;line-height:1.5;\">"
        + (
            intro_html
            or (
                f"<p style=\"margin:0 0 12px;\">Dear {supplier},</p>"
                "<p style=\"margin:0 0 14px;\">We request a material-wise status update for the "
                "following purchase order. Kindly review the summary below and enter a committed "
                "dispatch date for each material using the button provided.</p>"
            )
        )
        + ack_block
        + reject_block
        +
        # PO summary card
        "<table role=\"presentation\" style=\"border-collapse:collapse;width:100%;margin:0 0 16px;\">"
        "<tr>"
        "<td style=\"background:#fff5f6;border:1px solid #f4d6da;padding:10px 12px;font-size:12px;\">"
        f"<div style=\"color:#9b6b70;\">PO Number</div><div style=\"font-weight:700;font-size:14px;color:#1f2937;\">{po_no}</div>"
        "</td>"
        "<td style=\"background:#fff5f6;border:1px solid #f4d6da;padding:10px 12px;font-size:12px;\">"
        f"<div style=\"color:#9b6b70;\">Materials</div><div style=\"font-weight:700;font-size:14px;color:#1f2937;\">{count}</div>"
        "</td>"
        "<td style=\"background:#fff5f6;border:1px solid #f4d6da;padding:10px 12px;font-size:12px;\">"
        f"<div style=\"color:#9b6b70;\">Earliest Due</div><div style=\"font-weight:700;font-size:14px;color:#1f2937;\">{due}</div>"
        "</td>"
        "<td style=\"background:#fff5f6;border:1px solid #f4d6da;padding:10px 12px;font-size:12px;\">"
        f"<div style=\"color:#9b6b70;\">Risk Signal</div>"
        f"<div><span style=\"display:inline-block;padding:2px 10px;border-radius:9999px;"
        f"background:{signal_bg};color:{signal_fg};font-weight:700;font-size:12px;\">{signal}</span></div>"
        "</td>"
        "</tr></table>"
        # Material summary table
        "<p style=\"margin:0 0 4px;font-weight:600;color:#B01624;\">Material-wise summary</p>"
        f"{table_html}"
        # Reply table
        f"{reply_block}"
        # Footer
        "<p style=\"margin:18px 0 0;\">Regards,<br/><strong>Procurement Team</strong></p>"
        "</div>"
        + brand_email.footer_html(
            "This is an automated follow-up from Harmony × Hariom. "
            "Please use the button above to provide your commitment dates in the portal."
        )
    )
    return brand_email.shell(inner, max_width=760)


def _ai_intro_html(text: str) -> str:
    """Turn an AI-written plain-text body into HTML paragraphs for the intro slot."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    return "".join(
        f'<p style="margin:0 0 12px;">{escape(b).replace(chr(10), "<br/>")}</p>'
        for b in blocks
    )


def _supplier_precedent(db: Session, supplier_name: str | None) -> str | None:
    """RAG: pull how this supplier previously responded to follow-ups (if RAG on)."""
    if not supplier_name or not (embeddings_service.is_enabled() and vector_store.available()):
        return None
    try:
        emb = embeddings_service.embed_query(
            f"follow-up reply from {supplier_name} about delivery delay or dispatch date"
        )
        hits = vector_store.search(db, embedding=emb, k=3, source_types=["supplier_reply"])
        snippets = [
            h["content"]
            for h in hits
            if (h.get("metadata") or {}).get("supplier_name", "").upper()
            == supplier_name.upper()
        ]
        return "\n---\n".join(snippets[:2]) if snippets else None
    except Exception:  # noqa: BLE001
        log.exception("supplier precedent lookup failed")
        return None


def _ai_followup_narrative(
    db: Session,
    group: dict[str, Any],
    anchor_rec: ProcurementRecord | None,
    materials_summary: str,
    instruction: str | None = None,
) -> tuple[str | None, str | None]:
    """The LLM's PROSE follow-up body only (no table — that's added as HTML).

    Returns (narrative, ai_error). narrative is None when AI is disabled or fails;
    ai_error is the error string only when AI was attempted and errored.
    """
    if not ai_service.any_enabled():
        return None, None
    try:
        due = group.get("earliest_due_date")
        days_late: int | None = None
        if due:
            try:
                days_late = (date.today() - datetime.fromisoformat(due).date()).days
            except ValueError:
                days_late = None
        body = ai_service.suggest_po_followup(
            supplier_name=group.get("supplier_name"),
            supplier_po_no=_group_po_display(group),
            overall_signal=group.get("overall_signal"),
            days_late=days_late,
            followup_count=getattr(anchor_rec, "followup_count", None),
            materials_summary=materials_summary,
            earliest_due_date=due,
            last_supplier_reply=getattr(anchor_rec, "last_supplier_reply", None),
            precedent=_supplier_precedent(db, group.get("supplier_name")),
            instruction=instruction,
            background=True,  # auto-followup worker → flex tier on the OpenAI backup
        )
        return (body.strip() if body and body.strip() else None), None
    except Exception as exc:  # noqa: BLE001
        log.exception("AI PO follow-up draft failed; using template")
        return None, str(exc)


def _maybe_ai_polish(
    db: Session,
    group: dict[str, Any],
    anchor_rec: ProcurementRecord | None,
    table_text: str,
    instruction: str | None = None,
) -> tuple[tuple[str, str] | None, str | None]:
    """Return ((plain_body, intro_html) | None, ai_error). None keeps the template.

    The LLM supplies only the prose; the material table (text + HTML) is appended
    by us, so the email always has a clean, structured table — never the model's
    own markdown.
    """
    narrative, ai_error = _ai_followup_narrative(db, group, anchor_rec, table_text, instruction)
    if not narrative:
        return None, ai_error
    plain = f"{narrative}\n\n{table_text}\n\n{_commitment_instruction_text(group.get('supplier_po_no'))}"
    return (plain, _ai_intro_html(narrative)), ai_error


def _active_window_start() -> datetime:
    return datetime.combine(date.today(), datetime.min.time())


def find_active_po_mail(
    db: Session,
    *,
    supplier_name: str | None,
    supplier_po_no: str | list[str],
    mail_type: str,
) -> MailHistory | None:
    """A live auto mail of this type for the PO — any counter of the vendor-PO
    thread when a list is given."""
    po_filter = (
        MailHistory.supplier_po_no == supplier_po_no.strip()
        if isinstance(supplier_po_no, str)
        else MailHistory.supplier_po_no.in_([p.strip() for p in supplier_po_no if p])
    )
    stmt = (
        select(MailHistory)
        .where(
            po_filter,
            MailHistory.mail_type == mail_type,
            MailHistory.sent_status.in_(ACTIVE_AUTO_STATUSES),
            MailHistory.created_at >= _active_window_start(),
        )
        .order_by(MailHistory.created_at.desc())
    )
    if supplier_name:
        stmt = stmt.where(
            func.upper(MailHistory.supplier_name) == supplier_name.strip().upper()
        )
    return db.scalar(stmt)


def _queue_history_for_auto_send(db: Session, history: MailHistory):
    return msg_service.queue_outgoing_message(
        db,
        supplier_id=history.supplier_id,
        supplier_name=history.supplier_name,
        procurement_record_id=history.procurement_record_id,
        supplier_po_no=history.supplier_po_no,
        subject=history.subject,
        body=history.body,
        body_html=history.body_html,
        to_emails=history.to_emails or [],
        cc_emails=history.cc_emails or [],
        bcc_emails=history.bcc_emails or [],
        mail_type=history.mail_type,
        mail_history_id=history.id,
        commit=False,
    )


def result_from_history(
    *,
    history: MailHistory,
    group: dict[str, Any],
    reused_existing: bool,
    notes: str | None = None,
) -> PoMailQueueResult:
    table_html = render_po_materials_table_html(group.get("materials") or [])
    reply_table_html = render_po_reply_table_html(group.get("materials") or [])
    return PoMailQueueResult(
        created=False,
        reused_existing=reused_existing,
        history_id=history.id,
        procurement_record_id=history.procurement_record_id,
        supplier_name=history.supplier_name,
        supplier_po_no=history.supplier_po_no,
        mail_type=history.mail_type,
        overall_signal=group.get("overall_signal"),
        material_count=group.get("material_count") or 0,
        to_emails=history.to_emails or [],
        cc_emails=history.cc_emails or [],
        bcc_emails=history.bcc_emails or [],
        escalation_emails=history.escalation_emails or [],
        subject=history.subject,
        body=history.body,
        body_html=history.body_html or _po_body_html(group, table_html, reply_table_html),
        materials=group.get("materials") or [],
        notes=notes,
    )


def create_po_followup_mail(
    db: Session,
    *,
    supplier_name: str,
    supplier_po_no: str,
    mail_type: str | None = None,
    force_new: bool = False,
    require_mapping: bool = False,
    commit: bool = True,
    instruction: str | None = None,
    source: str = "manual",
    record_ids: list[int] | None = None,
) -> PoMailQueueResult:
    # Only lines the supplier may still be chased for (po_open_lines): closed
    # and cancel-pending lines never appear in the mail or set its signal.
    # `record_ids` = one vendor-PO bucket (auto queue): one mail for the vendor
    # PO even when its lines sit under several recycled CRM counters.
    if record_ids:
        group = po_followup_service.get_po_group_for_records(db, record_ids)
    else:
        group = po_followup_service.get_po_group(
            db, supplier_name, supplier_po_no, chaseable_only=True
        )
    if not group:
        closed = po_followup_service.get_po_group(
            db, supplier_name, supplier_po_no, include_closed=True
        )
        if closed:
            followup_audit_service.record_safe(
                db,
                supplier_po_no=closed.get("supplier_po_no"),
                supplier_name=closed.get("supplier_name"),
                signal=closed.get("overall_signal"),
                mail_type=mail_type,
                source=source,
                outcome="SKIPPED",
                detail=PO_CLOSED_SKIP,
                commit=commit,
            )
        return PoMailQueueResult(
            created=False,
            skipped_reason=PO_CLOSED_SKIP if closed else "PO group not found",
            supplier_name=supplier_name,
            supplier_po_no=supplier_po_no,
        )

    resolved_mail_type = mail_type or PO_MAIL_TYPE_BY_SIGNAL.get(
        group["overall_signal"], "PO_FOLLOWUP_GROUP"
    )

    if not _group_has_supplier_visible_line(db, group):
        followup_audit_service.record_safe(
            db,
            supplier_po_no=group.get("supplier_po_no"),
            supplier_name=group.get("supplier_name"),
            signal=group.get("overall_signal"),
            mail_type=resolved_mail_type,
            source=source,
            outcome="SKIPPED",
            detail=NOT_APPROVED_SKIP,
            commit=commit,
        )
        return PoMailQueueResult(
            created=False,
            skipped_reason=NOT_APPROVED_SKIP,
            supplier_name=group.get("supplier_name"),
            supplier_po_no=group.get("supplier_po_no"),
            mail_type=resolved_mail_type,
            overall_signal=group.get("overall_signal"),
            material_count=group.get("material_count") or 0,
        )

    if require_mapping and not group.get("mapping_active"):
        followup_audit_service.record_safe(
            db,
            supplier_po_no=group.get("supplier_po_no"),
            supplier_name=group.get("supplier_name"),
            signal=group.get("overall_signal"),
            mail_type=resolved_mail_type,
            source=source,
            outcome="SKIPPED",
            detail="No active supplier email mapping",
            commit=commit,
        )
        return PoMailQueueResult(
            created=False,
            skipped_reason="No active supplier email mapping",
            supplier_name=group.get("supplier_name"),
            supplier_po_no=group.get("supplier_po_no"),
            mail_type=resolved_mail_type,
            overall_signal=group.get("overall_signal"),
            material_count=group.get("material_count") or 0,
        )

    if not force_new:
        existing = po_followup_service.find_today_draft(
            db,
            supplier_name=group.get("supplier_name"),
            supplier_po_no=group.get("supplier_po_nos") or group["supplier_po_no"],
            mail_type=resolved_mail_type,
        )
        if existing:
            return result_from_history(
                history=existing,
                group=group,
                reused_existing=True,
                notes="Existing mail from today reused.",
            )

    ctx = build_po_group_context(group)
    template = pick_po_template(db, group["overall_signal"])

    table_html = ctx["materials_table_html"]
    table_text = ctx["materials_table_text"]
    reply_table_html = ctx["reply_table_html"]
    body_plain = (
        render(template.body_template, ctx)
        if template and template.body_template
        else _po_fallback_body(group, table_text)
    )
    subject = (
        render(template.subject_template, ctx)
        if template and template.subject_template
        else _po_subject(
            resolved_mail_type,
            group.get("supplier_name"),
            _group_po_display(group),
            group["material_count"],
        )
    )
    # "Acknowledge PO" link (signed, public) while the supplier has not
    # acknowledged this PO yet. Read by _po_body_html via the group.
    from . import po_ack_service

    group["ack_url"] = po_ack_service.ack_url_for_group(db, group)
    group["commit_url"] = po_ack_service.commit_url_for_group(group)
    group["rejected_lines"] = _rejected_lines(db, group.get("procurement_record_ids") or [])
    body_html = _po_body_html(group, table_html, reply_table_html)

    anchor_id = group["anchor_record_id"]
    anchor_rec = db.get(ProcurementRecord, anchor_id)
    if anchor_rec is None:
        return PoMailQueueResult(
            created=False,
            skipped_reason="Anchor procurement record missing",
            supplier_name=group.get("supplier_name"),
            supplier_po_no=group.get("supplier_po_no"),
            mail_type=resolved_mail_type,
            overall_signal=group.get("overall_signal"),
        )

    # AI-polish when (a) the user gave an explicit instruction/command, or
    # (b) it's a high-risk RED/BLACK follow-up and AI polishing is enabled.
    # Keeps the structured material + reply tables; replaces the intro/tone.
    ai_used = False
    ai_error: str | None = None
    if (instruction and instruction.strip()) or (
        getattr(settings, "AI_PO_FOLLOWUP_ENABLED", False)
        and (group.get("overall_signal") or "").upper() in {"RED", "BLACK"}
    ):
        polished, ai_error = _maybe_ai_polish(db, group, anchor_rec, table_text, instruction=instruction)
        if polished:
            body_plain, intro_html = polished
            body_html = _po_body_html(group, table_html, reply_table_html, intro_html=intro_html)
            ai_used = True

    if group.get("ack_url") and group["ack_url"] not in (body_plain or ""):
        body_plain = (
            f"{(body_plain or '').rstrip()}\n\n"
            f"Please acknowledge receipt of this PO (one click):\n{group['ack_url']}"
        )
    if group.get("commit_url") and group["commit_url"] not in (body_plain or ""):
        body_plain = (
            f"{(body_plain or '').rstrip()}\n\n"
            f"Enter committed dispatch dates (no login needed):\n{group['commit_url']}"
        )

    history = MailHistory(
        procurement_record_id=anchor_id,
        supplier_id=group.get("supplier_id"),
        supplier_name=group.get("supplier_name"),
        supplier_po_no=group["supplier_po_no"],
        material_name=f"ALL MATERIALS ({group['material_count']})",
        to_emails=group.get("to_emails") or [],
        cc_emails=group.get("cc_emails") or [],
        bcc_emails=group.get("bcc_emails") or [],
        escalation_emails=group.get("escalation_emails") or [],
        subject=subject,
        body=body_plain,
        body_html=body_html,
        mail_type=resolved_mail_type,
        sent_status="READY",
    )
    db.add(history)
    db.flush()
    msg = _queue_history_for_auto_send(db, history)
    if resolved_mail_type == "PO_FOLLOWUP_GREEN" and msg is not None:
        _attach_po_pdf_to_green_ack(db, msg, group)

    for rid in group["procurement_record_ids"]:
        rec = db.get(ProcurementRecord, rid)
        if rec:
            rec.mail_status = "READY"

    followup_audit_service.record_safe(
        db,
        supplier_po_no=group["supplier_po_no"],
        supplier_name=group.get("supplier_name"),
        signal=group.get("overall_signal"),
        mail_type=resolved_mail_type,
        source=source,
        outcome="QUEUED",
        detail=None if group.get("mapping_active") else "No active email mapping",
        ai_used=ai_used,
        ai_error=ai_error,
        history_id=history.id,
        message_id=getattr(msg, "id", None),
        commit=False,
    )

    if commit:
        db.commit()
        db.refresh(history)

    notes = None
    if not group.get("mapping_active"):
        notes = (
            f"No active email mapping found for '{group.get('supplier_name')}'. "
            "Please add one in Email Master."
        )

    return PoMailQueueResult(
        created=True,
        history_id=history.id,
        message_id=getattr(msg, "id", None),
        procurement_record_id=anchor_id,
        supplier_name=group.get("supplier_name"),
        supplier_po_no=group["supplier_po_no"],
        mail_type=resolved_mail_type,
        overall_signal=group["overall_signal"],
        material_count=group["material_count"],
        to_emails=group.get("to_emails") or [],
        cc_emails=group.get("cc_emails") or [],
        bcc_emails=group.get("bcc_emails") or [],
        escalation_emails=group.get("escalation_emails") or [],
        subject=subject,
        body=body_plain,
        body_html=body_html,
        materials=group["materials"],
        notes=notes,
    )


def _group_po_trn_no(db: Session, group: dict[str, Any]) -> str | None:
    """CRM transaction number of the PO document this group is about. Taken
    from the group's own lines: the counter (supplier_po_no) is recycled across
    suppliers, so looking it up by counter alone can return another supplier's
    PO. Prefers the line whose vendor ref matches the one shown in the mail."""
    ids = group.get("procurement_record_ids") or []
    # NOT GENERATED lines carry the placeholder TrnNo "0" — never a real PO.
    stmt = select(ProcurementRecord.po_trn_no, ProcurementRecord.po_short_ref).where(
        ProcurementRecord.po_trn_no.isnot(None), ProcurementRecord.po_trn_no != "0"
    )
    if ids:
        stmt = stmt.where(ProcurementRecord.id.in_(ids))
    else:
        name = (group.get("supplier_name") or "").strip().upper()
        if not name or not group.get("supplier_po_no"):
            return None
        stmt = stmt.where(
            ProcurementRecord.supplier_po_no == group["supplier_po_no"],
            func.upper(ProcurementRecord.supplier_name) == name,
        )
    rows = db.execute(stmt.order_by(ProcurementRecord.id)).all()
    ref = group.get("po_ref")
    match = next((r.po_trn_no for r in rows if ref and r.po_short_ref == ref), None)
    return match or (rows[0].po_trn_no if rows else None)


def _attach_po_pdf_to_green_ack(db: Session, msg: Any, group: dict[str, Any]) -> None:
    """Client decision (2026-07-20): the GREEN acknowledgement mail carries the
    official PO PDF for the supplier, and the internal PO owners are notified.
    Best-effort — a CRM or storage hiccup must never block the ACK itself."""
    from . import attachment_service
    from . import notification_service as notif
    from .crm_config import get_current_crm_config

    attached = False
    try:
        if attachment_service.storage_enabled():
            trn = _group_po_trn_no(db, group)
            cfg = get_current_crm_config(db) if trn else None
            if trn and cfg:
                from . import crm_ingest_service

                content, media = crm_ingest_service.fetch_po_pdf(cfg, trn)
                att = attachment_service.save_upload(
                    db, data=content,
                    filename=f"PO-{_group_po_display(group)}.pdf",
                    content_type=media,
                    uploaded_by_kind="system", uploaded_by_id=None,
                    uploaded_by_label="green-ack",
                    commit=False,
                )
                attachment_service.bind(db, msg.id, [att.id], commit=False)
                attached = True
    except Exception:  # noqa: BLE001
        log.exception("green-ack PO PDF attach failed (ACK still goes out)")

    notif.safe(
        notif.notify_po_owners, db,
        type="GREEN_ACK_SENT",
        title=f"Green acknowledgement queued for PO {_group_po_display(group)}",
        body=(
            f"To {group.get('supplier_name') or 'supplier'}"
            + (" — official PO PDF attached." if attached else ".")
        ),
        link="/mail-history",
        supplier_id=group.get("supplier_id"),
        supplier_po_no=group.get("supplier_po_no"),
    )


NOT_APPROVED_SKIP = "PO not approved yet — suppliers are not mailed about unapproved POs"
PO_CLOSED_SKIP = (
    "PO closed — every line is received, cancelled (or cancel pending) or "
    "removed from the CRM pending desk"
)


def _group_has_supplier_visible_line(db: Session, group: dict[str, Any]) -> bool:
    """A PO group may be mailed to its supplier only if at least one of its lines
    is APPROVED (see po_visibility). Groups with no record ids (tests / legacy
    payloads) are treated as visible so existing callers keep working."""
    ids = group.get("procurement_record_ids") or []
    if not ids:
        return True
    for rid in ids:
        rec = db.get(ProcurementRecord, rid)
        if rec is not None and is_supplier_visible(rec):
            return True
    return False


def _rejected_lines(db: Session, record_ids: list[int]) -> list[dict[str, Any]]:
    """Lines whose latest committed date our team rejected (no new date sent
    since): material, the rejected date and the reason, for the follow-up mail."""
    from . import commitment_approval_service as commitment_svc

    out: list[dict[str, Any]] = []
    try:
        for rows in commitment_svc.history(db, record_ids).values():
            rej = commitment_svc.state_of(rows)["last_rejected"]
            if rej is not None and commitment_svc.state_of(rows)["state"] == "REJECTED":
                out.append({"material_name": rej.material_name, "proposed_date": rej.proposed_date,
                            "reason": rej.decision_reason, "asked_date": rej.asked_date})
    except Exception:  # noqa: BLE001 — never block a follow-up
        log.exception("Could not read rejected commitment dates")
    return out


def _waiting_or_committed(db: Session, materials: list[dict[str, Any]], record_ids: list[int]) -> bool:
    """True when every material has either an approved commitment date or a
    date waiting for our approval — nothing left to ask the supplier for."""
    from . import commitment_approval_service as commitment_svc

    if not materials:
        return False
    hist = commitment_svc.history(db, record_ids)
    pending = {rid for rid, rows in hist.items() if commitment_svc.state_of(rows)["pending"] is not None}
    for m in materials:
        if (m.get("commitment") or {}).get("commitment_date"):
            continue
        if m.get("procurement_record_id") in pending:
            continue
        return False
    return True


def _record_due_for_auto_mail(rec: ProcurementRecord, now: datetime) -> bool:
    # Closed (delisted / fully received / cancelled / closed status) or
    # cancel-pending lines are done — never chase the supplier for them.
    # One shared definition: po_open_lines.
    if not is_chaseable_line(rec):
        return False
    if (rec.mail_status or "").upper() == "READY":
        return False
    if (rec.mail_status or "").upper() == "SENT":
        # No next date scheduled -> treat as due so critical POs don't freeze.
        if rec.next_followup_date is None:
            return True
        return rec.next_followup_date <= now
    if rec.next_followup_date is not None and rec.next_followup_date > now:
        return False
    return True


def _send_realtime_now(db: Session, results: list[dict[str, Any]]) -> int:
    """Send the PO confirmations (GREEN acks) just queued, right now.

    The supplier expects the confirmation the moment the PO is released, so it
    must not wait for the next send-cron tick. At most `per_minute_limit` go out
    here (the SMTP provider's ceiling); any overflow stays READY and the cron
    sends it first, since GREEN is a priority type. Best-effort, never raises.
    """
    from ..workers import mail_send_worker
    from . import settings_service

    ids = [
        r["message_id"]
        for r in results
        if r.get("created") and r.get("message_id")
        and (r.get("mail_type") or "").upper() in mail_send_worker.REALTIME_MAIL_TYPES
    ]
    if not ids:
        return 0
    try:
        cap = int(settings_service.get_mail_send_window(db).get("per_minute_limit") or 25)
    except Exception:  # noqa: BLE001
        cap = 25
    sent = 0
    for mid in ids[:cap]:
        try:
            if mail_send_worker.send_message_now(db, mid).get("sent"):
                sent += 1
        except Exception:  # noqa: BLE001
            log.exception("Immediate GREEN ack send failed for message id=%s (left READY)", mid)
    return sent


def queue_due_po_followups(
    db: Session,
    *,
    limit: int = 50,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not getattr(settings, "AUTO_PO_FOLLOWUP_ENABLED", False):
        return {"enabled": False, "queued": 0, "skipped": 0, "results": []}

    now = datetime.utcnow()
    # Suppliers are only ever mailed about APPROVED lines: unapproved / not-yet-
    # generated POs are internal until the CRM flips them (po_visibility).
    # Closed / cancel-pending lines are dropped here too (po_open_lines), so they
    # never join a group, never lift its signal and never appear in the mail.
    records = db.scalars(
        select(ProcurementRecord)
        .where(
            ProcurementRecord.supplier_po_no.isnot(None),
            supplier_visible_clause(),
            chaseable_line_clause(),
        )
        .order_by(ProcurementRecord.supplier_name.asc(), ProcurementRecord.supplier_po_no.asc())
    ).all()

    # One mail per VENDOR PO (po_short_ref), not per CRM counter: the counter is
    # recycled and one vendor PO can sit under several counters, which sent the
    # supplier two mails for the same PO (25-Nov: 2627-019982 = 012736 + 012738).
    by_supplier: dict[str, list[ProcurementRecord]] = {}
    for rec in records:
        if not rec.supplier_po_no:
            continue
        by_supplier.setdefault((rec.supplier_name or "").strip().upper(), []).append(rec)
    buckets: dict[tuple[str, str], list[ProcurementRecord]] = {}
    for sup, recs in by_supplier.items():
        for vkey, items in po_followup_service.vendor_ref_buckets(recs).items():
            buckets[(sup, vkey)] = items

    results: list[dict[str, Any]] = []
    queued = 0
    skipped = 0

    # Never-mailed POs (the GREEN confirmation candidates) go first so a run that
    # hits `limit` on routine chasers never pushes a fresh PO's confirmation to
    # the next tick. sorted() is stable, so supplier/PO order holds within each.
    def _never_mailed(recs: list[ProcurementRecord]) -> bool:
        return any((r.mail_status or "NOT_SENT").upper() == "NOT_SENT" for r in recs)

    ordered = sorted(buckets.values(), key=lambda recs: 0 if _never_mailed(recs) else 1)

    for group_records in ordered:
        if queued >= limit:
            break

        due_records = [rec for rec in group_records if _record_due_for_auto_mail(rec, now)]
        first = group_records[0]
        if not due_records:
            skipped += 1
            results.append({
                "created": False,
                "supplier_name": first.supplier_name,
                "supplier_po_no": first.supplier_po_no,
                "skipped_reason": "No due records",
            })
            continue

        for rec in group_records:
            apply_followup_logic(rec, db=db)

        group = po_followup_service.build_po_group_payload(
            db,
            group_records,
            first.supplier_name,
            first.supplier_po_no,
        )
        mail_type = PO_MAIL_TYPE_BY_SIGNAL.get(group["overall_signal"], "PO_FOLLOWUP_GROUP")

        # Chase until commitment: keep auto-following-up while any material is
        # still missing a committed dispatch date; once EVERY material on the PO
        # has a commitment date, stop chasing this PO.
        materials = group.get("materials") or []
        if materials and all((m.get("commitment") or {}).get("commitment_date") for m in materials):
            skipped += 1
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "skipped_reason": "Commitment date captured — follow-up stopped",
            })
            continue
        # Paused, not stopped: the supplier has sent a date for every material
        # still missing one, and it waits for OUR approval — don't chase them
        # meanwhile. A rejection (or no answer) makes the PO due again.
        if _waiting_or_committed(db, materials, group.get("procurement_record_ids") or []):
            skipped += 1
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "skipped_reason": "Dates waiting for buyer approval — follow-up paused",
            })
            continue

        if not group.get("supplier_name"):
            skipped += 1
            followup_audit_service.record_safe(
                db, supplier_po_no=group.get("supplier_po_no"), supplier_name=None,
                signal=group.get("overall_signal"), mail_type=mail_type, source="auto",
                outcome="SKIPPED", detail="Supplier name missing", commit=False,
            )
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "skipped_reason": "Supplier name missing",
            })
            continue
        if not group.get("mapping_active"):
            skipped += 1
            followup_audit_service.record_safe(
                db, supplier_po_no=group.get("supplier_po_no"),
                supplier_name=group.get("supplier_name"), signal=group.get("overall_signal"),
                mail_type=mail_type, source="auto", outcome="SKIPPED",
                detail="No active supplier email mapping", commit=False,
            )
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "skipped_reason": "No active supplier email mapping",
            })
            continue
        existing = find_active_po_mail(
            db,
            supplier_name=group.get("supplier_name"),
            supplier_po_no=group.get("supplier_po_nos") or group["supplier_po_no"],
            mail_type=mail_type,
        )
        if existing:
            skipped += 1
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "history_id": existing.id,
                "skipped_reason": f"Existing {existing.sent_status} mail in active window",
            })
            continue

        if dry_run:
            queued += 1
            results.append({
                "created": False,
                "dry_run": True,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "material_count": group.get("material_count") or 0,
            })
            continue

        try:
            result = create_po_followup_mail(
                db,
                supplier_name=group["supplier_name"],
                supplier_po_no=group["supplier_po_no"],
                mail_type=mail_type,
                require_mapping=True,
                commit=False,
                source="auto",
                record_ids=[r.id for r in group_records],
            )
        except Exception as exc:  # noqa: BLE001 — record the failure, keep the run going
            log.exception("PO follow-up generation failed for %s", group.get("supplier_po_no"))
            db.rollback()
            followup_audit_service.record_safe(
                db,
                supplier_po_no=group.get("supplier_po_no"),
                supplier_name=group.get("supplier_name"),
                signal=group.get("overall_signal"),
                mail_type=mail_type,
                source="auto",
                outcome="FAILED",
                detail=str(exc)[:1000],
                commit=True,
            )
            skipped += 1
            results.append({
                "created": False,
                "supplier_name": group.get("supplier_name"),
                "supplier_po_no": group.get("supplier_po_no"),
                "mail_type": mail_type,
                "overall_signal": group.get("overall_signal"),
                "skipped_reason": f"error: {exc}",
            })
            continue
        if result.created:
            queued += 1
        else:
            skipped += 1
        results.append(result.as_dict())

    if dry_run:
        db.rollback()
    else:
        db.commit()
        _send_realtime_now(db, results)

    return {
        "enabled": True,
        "queued": queued,
        "skipped": skipped,
        "dry_run": dry_run,
        "ran_at": now.isoformat(),
        "results": results,
    }


def command_followup(
    db: Session,
    *,
    supplier_po_no: str,
    instruction: str,
    send: bool = False,
) -> dict[str, Any]:
    """Generate (and optionally send) an AI follow-up for a PO from a free-text
    user command (e.g. "also ask for a firm dispatch date by Friday").

    Preview by default (no DB writes); `send=True` queues the mail and sends it
    immediately to the mapped supplier address.
    """
    po = (supplier_po_no or "").strip()
    rec = db.scalar(
        select(ProcurementRecord)
        .where(ProcurementRecord.supplier_po_no == po)
        .order_by(ProcurementRecord.created_at.desc())
    )
    if rec is None:
        return {"found": False, "error": "PO not found"}
    supplier_name = rec.supplier_name or ""
    group = po_followup_service.get_po_group(db, supplier_name, po, chaseable_only=True)
    if not group:
        if po_followup_service.get_po_group(db, supplier_name, po, include_closed=True):
            return {"found": False, "error": PO_CLOSED_SKIP}
        return {"found": False, "error": "PO group not found"}

    mail_type = PO_MAIL_TYPE_BY_SIGNAL.get(group["overall_signal"], "PO_FOLLOWUP_GROUP")
    subject = _po_subject(
        mail_type, group.get("supplier_name"), _group_po_display(group), group["material_count"]
    )

    if send:
        result = create_po_followup_mail(
            db,
            supplier_name=group["supplier_name"],
            supplier_po_no=group["supplier_po_no"],
            force_new=True,
            require_mapping=True,
            commit=True,
            instruction=instruction,
            source="command",
        )
        sent = False
        if result.created and result.message_id is not None:
            from ..workers import mail_send_worker  # local import avoids import cycle

            send_res = mail_send_worker.send_message_now(db, result.message_id)
            sent = bool(send_res.get("sent"))
        return {
            "found": True,
            "sent": sent,
            "queued": bool(result.created and not sent),
            "subject": result.subject or subject,
            "body": result.body or "",
            "body_html": result.body_html or "",
            "source": "ai" if ai_service.any_enabled() else "template",
            "mapping_active": group.get("mapping_active"),
            "skipped_reason": result.skipped_reason,
            "message_id": result.message_id,
        }

    # Preview only — no DB writes. Return the clean prose AND the rendered HTML so
    # the UI shows exactly what the supplier will receive (branded layout + table).
    ctx = build_po_group_context(group)
    table_text = ctx["materials_table_text"]
    table_html = ctx["materials_table_html"]
    reply_table_html = ctx["reply_table_html"]
    anchor_rec = db.get(ProcurementRecord, group["anchor_record_id"])
    narrative, _ai_err = _ai_followup_narrative(db, group, anchor_rec, table_text, instruction=instruction)
    source = "ai" if narrative else "template"
    if not narrative:
        narrative = (
            f"Dear {group.get('supplier_name') or 'Supplier'},\n\n"
            f"We require an urgent dispatch status update for PO No. {_group_po_display(group)}. "
            "Kindly review the material summary below and provide your committed dispatch "
            "dates in the supplier portal.\n\n"
            "Regards,\nProcurement Team"
        )
    body_html = _po_body_html(group, table_html, reply_table_html, intro_html=_ai_intro_html(narrative))
    return {
        "found": True,
        "sent": False,
        "subject": subject,
        "body": narrative,
        "body_html": body_html,
        "source": source,
        "mapping_active": group.get("mapping_active"),
    }
