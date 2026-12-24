"use client";

import { useState } from "react";
import type { ReactNode } from "react";

import { Download, FileText, Loader2, Paperclip, X } from "@/components/icons";
import { downloadXlsx } from "@/components/reports/WorkloadShared";
import { fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { PaymentAttachment, PaymentRequestDetail } from "@/lib/types";

// ── The form's dropdown lists (copied from the HARIOMTECH Google Form) ───────
// Edit these lists to add or remove a choice; nothing else needs to change.
export const COMPANY_NAMES = ["HARIOM ENTERPRISES KOP", "HARIOM TECH", "HARIOM ENTERPRISES UKD"];
export const HARIOM_PEOPLE = [
  "Vijay Parit", "Sudarshan Shitole", "Ganesh Dherekar", "Suraj Bargale", "Kapil Patil", "Vaibhav Utture",
  "Avinash Khot", "Harshal Shivalkar", "Prashant Gaikwad", "Sandeep Munde", "Pramod Parit", "Siddhesh Bhagat",
  "Omkar Balugade", "Umesh Sutar", "Yuvraj Kesarkar", "Shahrukh Shaikh", "Ashok Patil", "Prathmesh Dixit",
  "Shubham Shendre",
];
export const CUSTOMER_NAMES = [
  "SRF", "SJI", "ALPL", "KFPL", "KFPLU1", "EDS", "ZEE", "ACC", "SRF-UKD", "SRF-DEWAS", "ALL COMPANIES",
];

/** The list, plus the current value when it is not one of the choices (older rows). */
export function choicesWith(list: string[], current: string): string[] {
  return current && !list.some((c) => c.toLowerCase() === current.toLowerCase()) ? [current, ...list] : list;
}

// ── Badge tones ───────────────────────────────────────────────────────────────
export const TONE = {
  grey: "bg-subtle text-brand-muted",
  blue: "bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300",
  cyan: "bg-cyan-50 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300",
  amber: "bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300",
  violet: "bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300",
  green: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300",
  red: "bg-red-50 text-signal-red dark:bg-red-500/15 dark:text-red-300",
} as const;
export type Tone = keyof typeof TONE;

// ── The sheet's dropdown columns: stored code → sheet label + colour ─────────
export type SheetChoiceField = "gst_status" | "sunil_status" | "payment_status";
export const SHEET_OPTIONS: Record<SheetChoiceField, { value: string; label: string; tone: Tone }[]> = {
  gst_status: [
    { value: "GST_OK", label: "GST OK", tone: "green" },
    { value: "GST_NOT_OK", label: "GST NOT OK", tone: "red" },
    { value: "URD", label: "URD", tone: "amber" },
  ],
  sunil_status: [
    { value: "MAKE_PAYMENT", label: "Make Payment", tone: "green" },
    { value: "SVP_APPROVAL", label: "SVP Approval", tone: "amber" },
    { value: "GST_ISSUE", label: "GST Issue", tone: "red" },
    { value: "WRONG_DETAILS", label: "Wrong Details", tone: "violet" },
    { value: "FROM_REGULAR", label: "From Regular", tone: "blue" },
    { value: "ADV_FROM_CUST", label: "Adv From Cust", tone: "cyan" },
  ],
  payment_status: [
    { value: "DONE", label: "DONE", tone: "green" },
    { value: "NOT_DONE", label: "NOT Done", tone: "red" },
    { value: "DOUBLE", label: "DOUBLE", tone: "violet" },
  ],
};

export function isChoiceField(field?: string | null): field is SheetChoiceField {
  return field === "gst_status" || field === "sunil_status" || field === "payment_status";
}

export function sheetOption(field: SheetChoiceField, value?: string | null) {
  return SHEET_OPTIONS[field].find((o) => o.value === value) ?? null;
}

/** Sheet header for each column (names kept exactly as the team's Google Sheet). */
export const COLUMN_LABELS: Record<string, string> = {
  submitted_at: "Timestamp",
  company_name: "COMPANY NAME",
  supplier_name: "SUPPLIER NAME",
  requested_amount: "AMOUNT",
  material_description: "MATERIAL DESCRIPTION",
  delivery_days: "DELIVERY TIME (DAYS ONLY)",
  hariom_person: "HARIOM PERSON",
  customer_contact_person: "CUSTOMER CONTACT PERSON",
  customer_name: "CUSTOMER NAME",
  customer_po_no: "CUSTOMER PO NUMBER",
  sale_bill_no: "SALE BILL NUMBER",
  cust_bill_status: "CUST BILL STATUS",
  gst_status: "GST STATUS",
  gst_remarks: "GST Remark",
  sunil_status: "ACCOUNT STATUS",
  sunil_remarks: "ACCOUNT Remark",
  payment_status: "PAYMENT STATUS",
  attachment: "PO / PI Attachment",
};

/** A dropdown value as a coloured badge; a blank cell as a dash. */
export function SheetBadge({ field, value, className }: { field: SheetChoiceField; value?: string | null; className?: string }) {
  const { t } = useT();
  const o = sheetOption(field, value);
  if (!value) return <span className="text-brand-muted">—</span>;
  return <span className={cn("badge whitespace-nowrap", TONE[o?.tone ?? "grey"], className)}>{t(o?.label ?? value)}</span>;
}

export function StageBadge({ stage }: { stage: string }) {
  const { t } = useT();
  return stage === "DRAFT"
    ? <span className={cn("badge whitespace-nowrap", TONE.grey)}>{t("Draft")}</span>
    : <span className={cn("badge whitespace-nowrap", TONE.blue)}>{t("Submitted")}</span>;
}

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
        className="side-panel-right relative flex h-full w-full max-w-2xl flex-col bg-brand-surface shadow-2xl"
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
  EDITED: "Request edited by requester",
  SUBMITTED: "Submitted to Accounts",
  RESUBMITTED: "Corrected and resubmitted",
  DOCUMENT_ADDED: "PO / PI attached",
};

function HistoryValue({ field, value }: { field: string | null; value: string | null }) {
  if (isChoiceField(field)) return <SheetBadge field={field} value={value} />;
  if (value === null) return <span className="italic text-brand-muted">blank</span>;
  return <span className="rounded bg-subtle px-1.5 py-0.5 text-brand-dark">{value.length > 120 ? `${value.slice(0, 120)}…` : value}</span>;
}

export function History({ items }: { items: PaymentRequestDetail["history"] }) {
  const { t } = useT();
  const shown = items.slice().reverse();
  if (shown.length === 0) return <div className="text-sm text-brand-muted">{t("No history yet.")}</div>;
  return (
    <ol className="relative space-y-3 border-l border-brand-border pl-4">
      {shown.map((e) => {
        const cell = e.action === "CELL" || e.action === "RESUBMITTED";
        const title = e.action === "CELL"
          ? `${t(COLUMN_LABELS[e.field ?? ""] ?? e.field ?? "")} ${t("changed")}`
          : t(ACTION_LABEL[e.action] ?? e.action);
        return (
          <li key={e.id} className="relative">
            <span className="absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-card bg-brand-muted" />
            <div className="text-sm font-medium text-brand-dark">{title}</div>
            {cell && (
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                <HistoryValue field={e.field} value={e.from_status} />
                <span className="text-brand-muted">→</span>
                <HistoryValue field={e.field} value={e.to_status} />
              </div>
            )}
            {!cell && e.amount != null && (
              <div className="mt-0.5 text-xs font-semibold tabular-nums text-brand-dark">{money(e.amount)}</div>
            )}
            {e.remarks && <div className="mt-0.5 whitespace-pre-wrap text-sm text-brand-dark/90">{e.remarks}</div>}
            <div className="mt-0.5 text-[11px] text-brand-muted">
              {e.actor_name ?? "System"}
              {e.actor_kind && e.actor_kind !== "system" ? ` (${e.actor_kind})` : ""} · {fmtDateTime(e.created_at)}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

// ── PO / PI attachments ───────────────────────────────────────────────────────
/** File list with download, plus an Attach button when allowed. `compact` is the grid cell. */
/** PO / PI attachments: the same rules the API enforces. */
export const PO_PI_MAX_FILES = 5;
export const PO_PI_MAX_MB = 10;
export const PO_PI_ACCEPT = ".pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx";

/** Why this file can't be attached, or null when it can. */
export function poPiFileProblem(f: File): string | null {
  const ext = f.name.toLowerCase().slice(f.name.lastIndexOf("."));
  if (f.name.lastIndexOf(".") < 0 || !PO_PI_ACCEPT.split(",").includes(ext)) {
    return `${f.name}: only PDF, JPG, PNG, Word or Excel files can be attached.`;
  }
  if (f.size > PO_PI_MAX_MB * 1024 * 1024) return `${f.name}: file too large (max ${PO_PI_MAX_MB} MB).`;
  return null;
}

export function PoPiFiles({
  files,
  enabled,
  canUpload,
  downloadUrl,
  onUpload,
  compact,
}: {
  files: PaymentAttachment[];
  enabled: boolean;
  canUpload: boolean;
  downloadUrl: (attId: number) => string;
  onUpload: (file: File) => Promise<void>;
  compact?: boolean;
}) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [dl, setDl] = useState<number | null>(null);

  return (
    <div className={cn(compact ? "space-y-1" : "space-y-2")}>
      {!enabled && !compact && (
        <div className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:bg-amber-500/15 dark:text-amber-200">
          {t("File storage is not configured on this server, so documents cannot be uploaded or downloaded yet.")}
        </div>
      )}
      {err && <div className="text-xs text-signal-red">{err}</div>}
      {files.length === 0 && !compact && <div className="text-xs text-brand-muted">{t("None attached.")}</div>}
      {files.map((a) => (
        <button
          key={a.id}
          type="button"
          title={`${a.filename} · ${(a.size_bytes / 1024).toFixed(0)} KB${a.uploaded_by ? ` · ${a.uploaded_by}` : ""}`}
          disabled={dl === a.id || !enabled}
          onClick={() => {
            setDl(a.id);
            setErr(null);
            downloadXlsx(downloadUrl(a.id), a.filename).catch((x) => setErr(errMsg(x))).finally(() => setDl(null));
          }}
          className={cn(
            "flex w-full min-w-0 items-center gap-1.5 rounded-md text-left text-xs text-brand-dark hover:text-signal-red",
            !compact && "border border-brand-border px-2.5 py-1.5 text-sm",
          )}
        >
          {dl === a.id ? <Loader2 size={12} className="shrink-0 animate-spin" /> : compact ? <FileText size={12} className="shrink-0 text-brand-muted" /> : <Download size={14} className="shrink-0 text-brand-muted" />}
          <span className="truncate">{a.filename}</span>
        </button>
      ))}
      {canUpload && enabled && files.length < PO_PI_MAX_FILES && (
        <label className={cn("btn-ghost cursor-pointer text-xs", compact ? "h-6 px-1.5" : "h-7 px-2")}>
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Paperclip size={12} />}
          {t("Attach")}
          <input
            type="file"
            className="hidden"
            accept={PO_PI_ACCEPT}
            disabled={busy}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              const problem = poPiFileProblem(f);
              if (problem) return setErr(problem);
              setBusy(true);
              setErr(null);
              onUpload(f).catch((x) => setErr(errMsg(x))).finally(() => setBusy(false));
            }}
          />
        </label>
      )}
      {compact && files.length === 0 && !(canUpload && enabled) && <span className="text-brand-muted">—</span>}
    </div>
  );
}

/** The request's sheet columns, read-only (requester view + history drawer). */
export function RequestInfo({ d }: { d: PaymentRequestDetail }) {
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      <Field label="Request ID">{d.request_no}</Field>
      <Field label="Timestamp">{d.submitted_at ? fmtDateTime(d.submitted_at) : "Not submitted"}</Field>
      <Field label="COMPANY NAME">{d.company_name ?? "—"}</Field>
      <Field label="SUPPLIER NAME">{d.supplier_name ?? "—"}</Field>
      <Field label="AMOUNT"><span className="font-semibold tabular-nums">{money(d.requested_amount)}</span></Field>
      <Field label="DELIVERY TIME (DAYS ONLY)">{d.delivery_days ?? "—"}</Field>
      <Field label="MATERIAL DESCRIPTION" wide>{d.material_description ?? "—"}</Field>
      <Field label="HARIOM PERSON">{d.hariom_person ?? d.requested_by_name}</Field>
      <Field label="Filled in by">{d.requested_by_name}{d.requested_by_kind === "employee" ? " (employee)" : ""}</Field>
      <Field label="CUSTOMER CONTACT PERSON">{d.customer_contact_person ?? "—"}</Field>
      <Field label="CUSTOMER NAME">{d.customer_name ?? "—"}</Field>
      <Field label="CUSTOMER PO NUMBER">{d.customer_po_no ?? "—"}</Field>
      <Field label="SALE BILL NUMBER">{d.sale_bill_no ?? "—"}</Field>
      {d.supplier_po_no && <Field label="Supplier PO">{d.supplier_po_no}{d.po_no && d.po_no !== d.supplier_po_no ? ` · ${d.po_no}` : ""}</Field>}
      {d.supplier_gst_number && <Field label="Supplier GST Number"><span className="font-mono">{d.supplier_gst_number}</span></Field>}
      {d.request_remarks && <Field label="Requester Remarks" wide>{d.request_remarks}</Field>}
    </div>
  );
}

/** The account columns, read-only (what Accounts has set so far). */
export function AccountColumns({ d }: { d: PaymentRequestDetail }) {
  return (
    <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      <Field label="GST STATUS"><SheetBadge field="gst_status" value={d.gst_status} /></Field>
      <Field label="GST Remark">{d.gst_remarks ?? "—"}</Field>
      <Field label="ACCOUNT STATUS"><SheetBadge field="sunil_status" value={d.sunil_status} /></Field>
      <Field label="ACCOUNT Remark">{d.sunil_remarks ?? "—"}</Field>
      <Field label="PAYMENT STATUS"><SheetBadge field="payment_status" value={d.payment_status} /></Field>
      <Field label="CUST BILL STATUS">{d.cust_bill_status ?? "—"}</Field>
    </div>
  );
}
