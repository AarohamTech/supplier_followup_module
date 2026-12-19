"use client";

import { useState } from "react";
import type { ReactNode } from "react";

import { Download, FileText, Loader2, Paperclip, X } from "@/components/icons";
import { downloadXlsx } from "@/components/reports/WorkloadShared";
import { fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { PaymentDocKind, PaymentRequestDetail, PaymentStage } from "@/lib/types";

// ── Labels + badge tones ──────────────────────────────────────────────────────
const TONE = {
  grey: "bg-subtle text-brand-muted",
  blue: "bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300",
  amber: "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300",
  violet: "bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300",
  green: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300",
  red: "bg-red-50 text-signal-red dark:bg-red-500/15 dark:text-red-300",
  dark: "bg-ink text-white",
} as const;
type Tone = keyof typeof TONE;

export const STAGE_META: Record<PaymentStage, { label: string; tone: Tone }> = {
  DRAFT: { label: "Draft", tone: "grey" },
  NEW: { label: "New", tone: "blue" },
  IN_VERIFICATION: { label: "In Verification", tone: "amber" },
  CORRECTION_REQUIRED: { label: "Correction Required", tone: "violet" },
  APPROVAL_PENDING: { label: "Approval Pending", tone: "amber" },
  APPROVED: { label: "Approved", tone: "green" },
  PAYMENT_PROCESSING: { label: "Payment Processing", tone: "blue" },
  COMPLETED: { label: "Payment Completed", tone: "dark" },
  REJECTED: { label: "Rejected", tone: "red" },
};

const VALUE_META: Record<string, { label: string; tone: Tone }> = {
  PENDING: { label: "Pending", tone: "grey" },
  VERIFIED: { label: "Verified", tone: "green" },
  REJECTED: { label: "Rejected", tone: "red" },
  IN_REVIEW: { label: "In Review", tone: "amber" },
  CORRECTION_REQUIRED: { label: "Correction Required", tone: "violet" },
  APPROVED: { label: "Approved", tone: "green" },
  PAYMENT_INITIATED: { label: "Payment Initiated", tone: "blue" },
  PARTIALLY_PAID: { label: "Partially Paid", tone: "amber" },
  PAID: { label: "Paid", tone: "dark" },
  FAILED: { label: "Failed", tone: "red" },
};

export function valueLabel(v?: string | null): string {
  if (!v) return "—";
  return VALUE_META[v]?.label ?? STAGE_META[v as PaymentStage]?.label ?? v.replaceAll("_", " ").toLowerCase();
}

export function StageBadge({ stage }: { stage: PaymentStage }) {
  const { t } = useT();
  const m = STAGE_META[stage] ?? { label: stage, tone: "grey" as Tone };
  return <span className={cn("badge whitespace-nowrap", TONE[m.tone])}>{t(m.label)}</span>;
}

export function StatusBadge({ value }: { value?: string | null }) {
  const { t } = useT();
  if (!value) return <span className="text-brand-muted">—</span>;
  const m = VALUE_META[value] ?? { label: valueLabel(value), tone: "grey" as Tone };
  return <span className={cn("badge whitespace-nowrap", TONE[m.tone])}>{t(m.label)}</span>;
}

export const CHECK_LABELS: Record<string, string> = {
  supplier: "Supplier Verification",
  po: "PO Verification",
  amount: "Amount Verification",
  documents: "Document Verification",
};

export const DOC_LABELS: Record<PaymentDocKind, string> = {
  PO: "PO Attachment",
  SUPPORTING: "Supporting Documents",
  PAYMENT: "Payment Attachment",
};

// ── Formatting ────────────────────────────────────────────────────────────────
export function money(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(Number(n));
}

export function moneyShort(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency", currency: "INR", notation: "compact", maximumFractionDigits: 1,
  }).format(Number(n));
}

/** API errors arrive as "<status> <statusText> <detail>"; show just the detail. */
export function errMsg(e: unknown): string {
  const raw = (e as Error)?.message ?? String(e);
  const m = raw.match(/^\d{3}\s+(?:[A-Z][A-Za-z ]*?\s(?=[A-Z0-9'"(]|$))?([\s\S]*)$/);
  const detail = (m?.[1] ?? raw).trim();
  return detail || raw;
}

export function isConflict(e: unknown): boolean {
  return ((e as Error)?.message ?? "").startsWith("409");
}

// ── Layout bits ───────────────────────────────────────────────────────────────
export function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  const { t } = useT();
  return (
    <section className="rounded-lg border border-brand-border bg-card">
      <div className="flex items-center justify-between gap-2 border-b border-brand-border px-4 py-2.5">
        <h3 className="text-sm font-semibold text-brand-dark">{t(title)}</h3>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  const { t } = useT();
  return (
    <div className={cn("min-w-0", wide && "sm:col-span-2")}>
      <div className="text-[11px] font-medium text-brand-muted">{t(label)}</div>
      <div className="mt-0.5 break-words text-sm text-brand-dark">{children ?? "—"}</div>
    </div>
  );
}

export function Remark({ label, text, by, at, tone = "grey" }: {
  label: string; text?: string | null; by?: string | null; at?: string | null; tone?: Tone;
}) {
  const { t } = useT();
  if (!text) return null;
  return (
    <div className={cn("rounded-md px-3 py-2 text-sm", TONE[tone])}>
      <div className="text-[11px] font-semibold uppercase tracking-wide opacity-80">{t(label)}</div>
      <div className="mt-0.5 whitespace-pre-wrap text-brand-dark">{text}</div>
      {(by || at) && (
        <div className="mt-1 text-[11px] opacity-80">{[by, at ? fmtDateTime(at) : null].filter(Boolean).join(" · ")}</div>
      )}
    </div>
  );
}

/** Right-hand drawer used by both the requester and Account views. */
export function Drawer({ open, onClose, title, subtitle, children }: {
  open: boolean; onClose: () => void; title: ReactNode; subtitle?: ReactNode; children: ReactNode;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="modal-overlay absolute inset-0 bg-black/30" onClick={onClose} aria-hidden />
      <aside
        role="dialog"
        aria-modal="true"
        className="side-panel-right relative flex h-full w-full max-w-3xl flex-col bg-brand-surface shadow-2xl"
      >
        <header className="flex items-start justify-between gap-3 border-b border-brand-border bg-card px-5 py-3.5">
          <div className="min-w-0">
            <div className="truncate text-base font-semibold text-brand-dark">{title}</div>
            {subtitle && <div className="mt-0.5 text-xs text-brand-muted">{subtitle}</div>}
          </div>
          <button className="btn-ghost h-8 w-8 p-0" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </header>
        <div className="flex-1 space-y-4 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  );
}

// ── History timeline ──────────────────────────────────────────────────────────
const ACTION_LABEL: Record<string, string> = {
  CREATED: "Request created",
  EDITED: "Request edited",
  SUBMITTED: "Submitted to Accounts",
  RESUBMITTED: "Resubmitted after correction",
  AUTO_ASSIGNED: "Auto-assigned",
  ASSIGNED: "Assigned",
  REVIEW_STARTED: "Verification started",
  VERIFICATION_REOPENED: "Verification reopened",
  CHECK: "Check updated",
  GST: "GST checked",
  VERIFIED: "Marked verified",
  REMARK: "Remark added",
  CORRECTION_REQUESTED: "Correction requested",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  REOPENED: "Reopened",
  PAYMENT: "Payment updated",
  PAYMENT_STATUS: "Payment status",
  STAGE: "Stage changed",
  DOCUMENT_ADDED: "Document added",
};

function eventTitle(e: PaymentRequestDetail["history"][number]): string {
  let base = ACTION_LABEL[e.action] ?? e.action;
  if (e.field?.startsWith("check:")) base = CHECK_LABELS[e.field.slice(6)] ?? base;
  return base;
}

export function History({ items }: { items: PaymentRequestDetail["history"] }) {
  const { t } = useT();
  // Stage moves duplicate the action that caused them; keep the timeline readable.
  const shown = items.filter((e) => e.action !== "STAGE" && e.action !== "PAYMENT_STATUS").slice().reverse();
  if (shown.length === 0) return <div className="text-sm text-brand-muted">{t("No history yet.")}</div>;
  return (
    <ol className="relative space-y-3 border-l border-brand-border pl-4">
      {shown.map((e) => (
        <li key={e.id} className="relative">
          <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-card bg-brand-muted" />
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
            <span className="font-medium text-brand-dark">{t(eventTitle(e))}</span>
            {(e.from_status || e.to_status) && e.field !== "assignee" && (
              <span className="flex items-center gap-1 text-xs">
                {e.from_status && <StatusBadge value={e.from_status} />}
                {e.from_status && e.to_status && <span className="text-brand-muted">→</span>}
                {e.to_status && <StatusBadge value={e.to_status} />}
              </span>
            )}
            {e.field === "assignee" && (
              <span className="text-xs text-brand-muted">→ {e.to_status}</span>
            )}
            {e.amount != null && <span className="text-xs font-semibold tabular-nums text-brand-dark">{money(e.amount)}</span>}
          </div>
          {e.remarks && <div className="mt-0.5 whitespace-pre-wrap text-sm text-brand-dark/90">{e.remarks}</div>}
          <div className="mt-0.5 text-[11px] text-brand-muted">
            {e.actor_name ?? "System"}
            {e.actor_kind && e.actor_kind !== "system" ? ` (${e.actor_kind})` : ""} · {fmtDateTime(e.created_at)}
          </div>
        </li>
      ))}
    </ol>
  );
}

// ── Attachments ───────────────────────────────────────────────────────────────
export function Attachments({
  detail,
  kinds,
  canUpload,
  uploadKinds,
  downloadUrl,
  onUpload,
}: {
  detail: PaymentRequestDetail;
  kinds: PaymentDocKind[];
  canUpload: boolean;
  uploadKinds: PaymentDocKind[];
  downloadUrl: (attId: number) => string;
  onUpload: (kind: PaymentDocKind, file: File) => Promise<void>;
}) {
  const { t } = useT();
  const [busy, setBusy] = useState<PaymentDocKind | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [dl, setDl] = useState<number | null>(null);

  return (
    <div className="space-y-3">
      {!detail.attachments_enabled && (
        <div className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
          {t("File storage is not configured on this server, so documents cannot be uploaded or downloaded yet.")}
        </div>
      )}
      {err && <div className="rounded-md bg-red-50 px-3 py-2 text-xs text-signal-red">{err}</div>}
      {kinds.map((kind) => {
        const files = detail.attachments.filter((a) => (a.doc_kind ?? "SUPPORTING") === kind);
        const mayUpload = canUpload && detail.attachments_enabled && uploadKinds.includes(kind);
        return (
          <div key={kind}>
            <div className="mb-1 flex items-center justify-between">
              <div className="text-xs font-semibold text-brand-muted">{t(DOC_LABELS[kind])}</div>
              {mayUpload && (
                <label className="btn-ghost h-7 cursor-pointer px-2 text-xs">
                  {busy === kind ? <Loader2 size={12} className="animate-spin" /> : <Paperclip size={12} />}
                  {t("Attach")}
                  <input
                    type="file"
                    className="hidden"
                    disabled={busy !== null}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = "";
                      if (!f) return;
                      setBusy(kind);
                      setErr(null);
                      onUpload(kind, f).catch((x) => setErr(errMsg(x))).finally(() => setBusy(null));
                    }}
                  />
                </label>
              )}
            </div>
            {files.length === 0 ? (
              <div className="text-xs text-brand-muted">{t("None attached.")}</div>
            ) : (
              <ul className="space-y-1">
                {files.map((a) => (
                  <li key={a.id} className="flex items-center justify-between gap-2 rounded-md border border-brand-border px-2.5 py-1.5">
                    <span className="flex min-w-0 items-center gap-2 text-sm">
                      <FileText size={14} className="shrink-0 text-brand-muted" />
                      <span className="truncate">{a.filename}</span>
                      <span className="shrink-0 text-[11px] text-brand-muted">
                        {(a.size_bytes / 1024).toFixed(0)} KB{a.uploaded_by ? ` · ${a.uploaded_by}` : ""}
                      </span>
                    </span>
                    <button
                      className="btn-ghost h-7 px-2 text-xs"
                      disabled={dl === a.id}
                      onClick={() => {
                        setDl(a.id);
                        setErr(null);
                        downloadXlsx(downloadUrl(a.id), a.filename)
                          .catch((x) => setErr(errMsg(x)))
                          .finally(() => setDl(null));
                      }}
                    >
                      {dl === a.id ? <Loader2 size={12} className="animate-spin" /> : <Download size={12} />}
                      {t("Download")}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Small read-only grid of the request's own fields (shared by both views). */
export function RequestInfo({ d }: { d: PaymentRequestDetail }) {
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      <Field label="Request ID">{d.request_no}</Field>
      <Field label="Request Date">{d.submitted_at ? fmtDateTime(d.submitted_at) : "Not submitted"}</Field>
      <Field label="Requested By">{d.requested_by_name}{d.requested_by_kind === "employee" ? " (employee)" : ""}</Field>
      <Field label="Company">{d.company_name ?? "—"}</Field>
      <Field label="Supplier">{d.supplier_name ?? "—"}</Field>
      <Field label="Supplier GST Number"><span className="font-mono">{d.supplier_gst_number ?? "—"}</span></Field>
      <Field label="PO Number">{d.supplier_po_no}{d.po_no ? <span className="text-brand-muted"> · {d.po_no}</span> : null}</Field>
      <Field label="Customer Name">{d.customer_name ?? "—"}</Field>
      <Field label="Material Description" wide>{d.material_description ?? "—"}</Field>
      <Field label="Delivery Days">{d.delivery_days ?? "—"}</Field>
      <Field label="Requested Amount"><span className="font-semibold tabular-nums">{money(d.requested_amount)}</span></Field>
      {d.request_remarks && <Field label="Requester Remarks" wide>{d.request_remarks}</Field>}
    </div>
  );
}
