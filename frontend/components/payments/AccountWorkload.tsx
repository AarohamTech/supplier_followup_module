"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import PageHeader from "@/components/layout/PageHeader";
import Pager from "@/components/ui/Pager";
import {
  ClipboardCheck, Download, History as HistoryIcon, ListFilter, Loader2, Maximize2, Minimize2, RefreshCw, Search, X,
} from "@/components/icons";
import { downloadXlsx } from "@/components/reports/WorkloadShared";
import { accountWorkloadApi } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type {
  AccountWorkloadFilters,
  AccountWorkloadSummary,
  PaymentRequestDetail,
  PaymentRequestRow,
} from "@/lib/types";
import AccountCharts from "./AccountCharts";
import {
  AccountColumns,
  Drawer,
  History,
  PoPiFiles,
  RequestInfo,
  SHEET_OPTIONS,
  Section,
  type SheetChoiceField,
  TONE,
  errMsg,
  isConflict,
  money,
  sheetOption,
} from "./shared";

const PAGE_SIZE = 100;
type SheetSize = "normal" | "large" | "full";
const SHEET_SIZE_KEY = "account-workload-sheet-size";
const SHEET_SIZES: { value: SheetSize; label: string; title: string }[] = [
  { value: "normal", label: "Normal", title: "The sheet scrolls inside its box" },
  { value: "large", label: "Large", title: "Show every row of the page, no inner scroll" },
  { value: "full", label: "Full screen", title: "Show only the sheet, over the whole screen (Esc to leave)" },
];
// The page polls a cheap change token, and only reloads the sheet when it moves.
const POLL_MS = 5_000;
const CUST_BILL_SUGGESTIONS = ["Payment Received", "NOT YET RECEIVED"];

type FilterKey = keyof AccountWorkloadFilters;
type CellKind = "readonly" | "date" | "text" | "longtext" | "amount" | "days" | "choice" | "files";
type Col = { field: string; label: string; kind: CellKind; width: number; account?: boolean; sort?: string };

/** The Google Sheet's columns, in its order (Email Address and Customer
 *  Contact Person deliberately left out). `account` = filled in by Accounts. */
const COLS: Col[] = [
  { field: "submitted_at", label: "Timestamp", kind: "date", width: 150, sort: "timestamp" },
  { field: "company_name", label: "COMPANY NAME", kind: "readonly", width: 170 },
  { field: "supplier_name", label: "SUPPLIER NAME", kind: "text", width: 200, sort: "supplier" },
  { field: "requested_amount", label: "AMOUNT", kind: "amount", width: 130, sort: "amount" },
  { field: "material_description", label: "MATERIAL DESCRIPTION", kind: "longtext", width: 260 },
  { field: "delivery_days", label: "DELIVERY TIME (DAYS ONLY)", kind: "days", width: 120 },
  { field: "hariom_person", label: "HARIOM PERSON", kind: "readonly", width: 150 },
  { field: "customer_contact_person", label: "CUSTOMER CONTACT PERSON", kind: "text", width: 170 },
  { field: "customer_name", label: "CUSTOMER NAME", kind: "text", width: 180, sort: "customer" },
  { field: "customer_po_no", label: "CUSTOMER PO NUMBER", kind: "text", width: 150 },
  { field: "sale_bill_no", label: "SALE BILL NUMBER", kind: "text", width: 140 },
  { field: "cust_bill_status", label: "CUST BILL STATUS", kind: "text", width: 170, account: true },
  { field: "gst_status", label: "GST STATUS", kind: "choice", width: 140, account: true },
  { field: "gst_remarks", label: "GST Remark", kind: "longtext", width: 210, account: true },
  { field: "sunil_status", label: "ACCOUNT STATUS", kind: "choice", width: 150, account: true },
  { field: "sunil_remarks", label: "ACCOUNT Remark", kind: "longtext", width: 210, account: true },
  { field: "payment_status", label: "PAYMENT STATUS", kind: "choice", width: 130, account: true },
  { field: "attachments", label: "PO / PI Attachment", kind: "files", width: 200 },
];
const GRID_WIDTH = 150 + COLS.reduce((n, c) => n + c.width, 0);

const PAY_CARDS: { key: "total" | "awaiting" | "done" | "not_done" | "double"; label: string; filter?: string; tone?: string }[] = [
  { key: "total", label: "Total Requests" },
  { key: "awaiting", label: "Awaiting Payment", filter: "BLANK", tone: "text-amber-600" },
  { key: "done", label: "Payment DONE", filter: "DONE", tone: "text-emerald-600" },
  { key: "not_done", label: "Payment NOT Done", filter: "NOT_DONE", tone: "text-signal-red" },
  { key: "double", label: "DOUBLE", filter: "DOUBLE", tone: "text-violet-600" },
];

const TEXTS: { key: FilterKey; label: string }[] = [
  { key: "request_no", label: "Request ID" },
  { key: "requested_by", label: "HARIOM PERSON" },
  { key: "company", label: "COMPANY NAME" },
  { key: "supplier", label: "SUPPLIER NAME" },
  { key: "customer", label: "CUSTOMER NAME" },
  { key: "po", label: "CUSTOMER PO / Supplier PO" },
  { key: "sale_bill", label: "SALE BILL NUMBER" },
];
const CHOICE_FILTERS: { key: SheetChoiceField; label: string }[] = [
  { key: "gst_status", label: "GST STATUS" },
  { key: "sunil_status", label: "ACCOUNT STATUS" },
  { key: "payment_status", label: "PAYMENT STATUS" },
];

export default function AccountWorkload() {
  const { t } = useT();
  const [filters, setFilters] = useState<AccountWorkloadFilters>({});
  const [draft, setDraft] = useState<AccountWorkloadFilters>({}); // typed text, applied on debounce
  const [summary, setSummary] = useState<AccountWorkloadSummary | null>(null);
  const [rows, setRows] = useState<PaymentRequestRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("-timestamp");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Sheet size: normal (scrolls inside the card), large (every row on the page,
  // no inner height limit) or full screen (the sheet alone, over the page).
  const [sheetSize, setSheetSize] = useState<SheetSize>("normal");
  useEffect(() => {
    const saved = window.localStorage.getItem(SHEET_SIZE_KEY);
    if (saved === "large") setSheetSize("large");
  }, []);
  const changeSheetSize = (size: SheetSize) => {
    setSheetSize(size);
    if (size !== "full") window.localStorage.setItem(SHEET_SIZE_KEY, size);
  };
  useEffect(() => {
    if (sheetSize !== "full") return;
    const onKey = (e: KeyboardEvent) => {
      // Esc in a cell editor cancels the edit; only an Esc outside one leaves full screen.
      const el = e.target as HTMLElement | null;
      if (e.key === "Escape" && !el?.closest("input, textarea, select")) setSheetSize("normal");
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
    };
  }, [sheetSize]);

  // Request ids repeat across companies, so a row is its id + its company.
  const [openId, setOpenId] = useState<{ id: number; company: string | null } | null>(null);
  const multiCompany = useMemo(() => new Set(rows.map((r) => r.company_key ?? "")).size > 1, [rows]);
  const [showFilters, setShowFilters] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [exporting, setExporting] = useState<"filtered" | "all" | null>(null);
  const token = useRef<string>("");
  const summaryTimer = useRef<ReturnType<typeof setTimeout>>();

  const loadSummary = useCallback(async () => {
    const s = await accountWorkloadApi.summary(filters);
    setSummary(s);
    token.current = s.change_token;
  }, [filters]);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const [, list] = await Promise.all([
        loadSummary(),
        accountWorkloadApi.list(filters, { page, size: PAGE_SIZE, sort }),
      ]);
      setRows(list.items);
      setTotal(list.total);
      setUpdatedAt(new Date());
      if (!quiet) setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, [filters, page, sort, loadSummary]);

  useEffect(() => {
    void load();
  }, [load]);

  // Debounce typed filters into the applied set.
  useEffect(() => {
    const id = setTimeout(() => {
      setFilters((f) => {
        const next = { ...f };
        (["q", ...TEXTS.map((x) => x.key)] as FilterKey[]).forEach((k) => {
          const v = (draft[k] ?? "").trim();
          if (v) next[k] = v;
          else delete next[k];
        });
        return JSON.stringify(next) === JSON.stringify(f) ? f : next;
      });
      setPage(1);
    }, 350);
    return () => clearTimeout(id);
  }, [draft]);

  // Live updates: poll the change token while the tab is visible; reload on change.
  useEffect(() => {
    const check = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const { token: next } = await accountWorkloadApi.changes();
        if (next !== token.current) void load(true);
      } catch {
        /* transient — next tick retries */
      }
    };
    const id = setInterval(check, POLL_MS);
    document.addEventListener("visibilitychange", check);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", check);
    };
  }, [load]);

  // Notification links land here with ?request=<id>.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const id = Number(params.get("request"));
    if (id) setOpenId({ id, company: params.get("company") });
  }, []);

  /** Save one cell. `expected` is what the user saw before editing it. */
  const saveCell = useCallback(async (row: PaymentRequestRow, field: string, value: unknown, expected: unknown) => {
    try {
      const updated = await accountWorkloadApi.editCell(row.id, field, value, expected, row.company_key);
      setRows((rs) => rs.map((r) => (r.id === updated.id && r.company_key === row.company_key ? { ...updated, company_key: row.company_key, company_label: row.company_label } : r)));
      setError(null);
      // Cards / charts follow shortly; batch quick successive edits.
      clearTimeout(summaryTimer.current);
      summaryTimer.current = setTimeout(() => void loadSummary().catch(() => undefined), 600);
    } catch (e) {
      setError(`${row.request_no} · ${errMsg(e)}`);
      if (isConflict(e)) void load(true);
      throw e;
    }
  }, [load, loadSummary]);

  const upload = useCallback(async (row: PaymentRequestRow, file: File) => {
    await accountWorkloadApi.upload(row.id, "PO", file, row.company_key);
    await load(true);
  }, [load]);

  const setFilter = (key: FilterKey, value: string | undefined) => {
    setFilters((f) => {
      const next = { ...f };
      if (value) next[key] = value;
      else delete next[key];
      return next;
    });
    setPage(1);
  };

  const clearAll = () => {
    setFilters({});
    setDraft({});
    setPage(1);
  };

  const activeCount = Object.keys(filters).length;
  const employeeName = useMemo(() => {
    if (!filters.edited_by) return null;
    return summary?.employees?.find((e) => String(e.user_id) === filters.edited_by)?.name ?? null;
  }, [filters.edited_by, summary]);

  const doExport = async (which: "filtered" | "all") => {
    setExporting(which);
    try {
      await downloadXlsx(
        accountWorkloadApi.exportUrl(which === "all" ? {} : filters),
        `advance-payment-sheet-${which}-${new Date().toISOString().slice(0, 10)}.xlsx`,
      );
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setExporting(null);
    }
  };

  const toggleSort = (key: string) => setSort((s) => (s === `-${key}` ? key : `-${key}`));
  const sortMark = (key: string) => (sort === `-${key}` ? " ↓" : sort === key ? " ↑" : "");
  const enabled = summary?.attachments_enabled ?? false;

  return (
    <div className="page-stack">
      <PageHeader
        title={t("Account Workload Report")}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            {t("The advance payment sheet. Click a cell to edit it; every change is saved and logged.")}
            <span className="inline-flex items-center gap-1 text-xs text-brand-muted">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              {t("Live")}{updatedAt ? ` · ${t("updated")} ${updatedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}
            </span>
          </span>
        }
        icon={ClipboardCheck}
        tone="emerald"
        actions={
          <>
            <button className="btn-outline h-9" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
              <span className="hidden sm:inline">{t("Refresh")}</span>
            </button>
            <button className="btn-outline h-9" onClick={() => void doExport("filtered")} disabled={exporting !== null}
                    title={t("Export the rows matching the current filters")}>
              {exporting === "filtered" ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              <span className="hidden sm:inline">{activeCount ? t("Export filtered") : t("Export Excel")}</span>
            </button>
            {activeCount > 0 && (
              <button className="btn-outline h-9" onClick={() => void doExport("all")} disabled={exporting !== null}>
                {exporting === "all" ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                <span className="hidden sm:inline">{t("Export all")}</span>
              </button>
            )}
          </>
        }
      />

      {error && (
        <div className="flex items-start justify-between gap-2 rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red dark:bg-red-500/15">
          <span>{error}</span>
          <button className="shrink-0 opacity-70 hover:opacity-100" onClick={() => setError(null)} aria-label="Dismiss"><X size={14} /></button>
        </div>
      )}

      {/* ── Summary cards (PAYMENT STATUS) ── */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {PAY_CARDS.map((c) => {
          const value = summary?.cards?.[c.key] ?? 0;
          const amount = summary?.amounts?.[c.key];
          const active = c.filter ? filters.payment_status === c.filter : false;
          return (
            <button
              key={c.key}
              onClick={() => setFilter("payment_status", c.filter && !active ? c.filter : undefined)}
              className={cn("card px-3.5 py-3 text-left transition hover:ring-1 hover:ring-brand-border", active && "ring-2 ring-signal-red/50")}
            >
              <div className="text-[10px] font-semibold uppercase leading-tight tracking-wider text-brand-muted">{t(c.label)}</div>
              <div className={cn("mt-1 text-2xl font-semibold tabular-nums", value > 0 && c.tone ? c.tone : "text-brand-dark")}>
                {summary ? value.toLocaleString() : <span className="skeleton inline-block h-6 w-8 rounded" />}
              </div>
              <div className="mt-0.5 text-xs tabular-nums text-brand-muted">{summary ? money(amount ?? 0) : " "}</div>
            </button>
          );
        })}
      </div>

      {/* ── GST / ACCOUNT STATUS breakdown (click to filter) ── */}
      {summary && (
        <div className="grid gap-3 lg:grid-cols-2">
          {(["gst_status", "sunil_status"] as const).map((field) => (
            <div key={field} className="card px-4 py-3">
              <div className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-brand-muted">
                {t(field === "gst_status" ? "GST STATUS" : "ACCOUNT STATUS")}
              </div>
              <div className="flex flex-wrap gap-2">
                {(summary[field] ?? []).map((b) => {
                  const active = filters[field] === b.value;
                  const tone = sheetOption(field, b.value)?.tone ?? "grey";
                  return (
                    <button
                      key={b.value}
                      onClick={() => setFilter(field, active ? undefined : b.value)}
                      title={money(b.amount)}
                      className={cn("badge gap-1.5 whitespace-nowrap px-2.5 py-1 transition", TONE[tone],
                        active ? "ring-2 ring-signal-red/50" : "hover:ring-1 hover:ring-brand-border",
                        b.count === 0 && !active && "opacity-50")}
                    >
                      {b.value === "BLANK" ? t("Blank") : t(b.label)}
                      <span className="font-semibold tabular-nums">{b.count}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* ── Employee-wise workload (from the change log) ── */}
      {summary && (
        <div className="table-shell">
          <div className="border-b border-brand-border px-4 py-2.5 text-sm font-semibold text-brand-dark">
            {t("Employee-wise Account Workload")}
            <span className="ml-2 text-xs font-normal text-brand-muted">{t("Counted from the cells each person changed, for the rows in this view.")}</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-subtle/60">
                <tr className="table-header text-left">
                  <th className="px-3 py-2">{t("Account Employee")}</th>
                  {["Requests Handled", "GST STATUS updates", "ACCOUNT STATUS updates", "PAYMENT STATUS updates", "Marked DONE", "Total edits"].map((h) => (
                    <th key={h} className="px-3 py-2 text-right">{t(h)}</th>
                  ))}
                  <th className="px-3 py-2">{t("Last Activity")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-brand-border">
                {(summary.employees ?? []).length === 0 ? (
                  <tr><td colSpan={8} className="px-3 py-6 text-center text-brand-muted">
                    {t("No Account Department logins yet. An admin can create them on the Users page with the “account” role.")}
                  </td></tr>
                ) : (summary.employees ?? []).map((e) => {
                  const active = filters.edited_by === String(e.user_id);
                  return (
                    <tr key={e.user_id} className={cn("cursor-pointer hover:bg-subtle", active && "bg-subtle")}
                        onClick={() => setFilter("edited_by", active ? undefined : String(e.user_id))}>
                      <td className="px-3 py-2 font-medium text-brand-dark">
                        {e.name}
                        {!e.is_active && <span className="ml-1 text-xs font-normal text-brand-muted">({t("inactive")})</span>}
                      </td>
                      {[e.requests_handled, e.gst_updates, e.sunil_updates, e.payment_updates, e.payments_done, e.edits].map((v, i) => (
                        <td key={i} className={cn("px-3 py-2 text-right tabular-nums", v === 0 && "text-brand-muted")}>{v}</td>
                      ))}
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-brand-muted">{e.last_activity ? fmtDateTime(e.last_activity) : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ── Filters ── */}
      <div className="card space-y-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1">
            <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
            <input className="input pl-8" placeholder={t("Search supplier, customer, PO, sale bill, remarks…")}
                   value={draft.q ?? ""} onChange={(e) => setDraft((d) => ({ ...d, q: e.target.value }))} />
          </div>
          <select className="input w-auto" value={filters.edited_by ?? ""} onChange={(e) => setFilter("edited_by", e.target.value || undefined)}
                  title={t("Rows this account employee has edited")}>
            <option value="">{t("All account employees")}</option>
            {(summary?.employees ?? []).map((e) => (
              <option key={e.user_id} value={String(e.user_id)}>{e.name}{e.is_active ? "" : ` (${t("inactive")})`}</option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 text-xs text-brand-muted">
            {t("From")}
            <input type="date" className="input w-auto py-1.5" value={filters.date_from ?? ""} max={filters.date_to}
                   onChange={(e) => setFilter("date_from", e.target.value || undefined)} />
          </label>
          <label className="flex items-center gap-1.5 text-xs text-brand-muted">
            {t("To")}
            <input type="date" className="input w-auto py-1.5" value={filters.date_to ?? ""} min={filters.date_from}
                   onChange={(e) => setFilter("date_to", e.target.value || undefined)} />
          </label>
          <button className={cn("btn-outline h-9", showFilters && "!border-signal-red")} onClick={() => setShowFilters((s) => !s)}>
            <ListFilter size={14} /> {t("More filters")}
          </button>
          <div className="flex items-center gap-1.5 text-xs text-brand-muted">
            {t("Sheet size")}
            <div className="inline-flex overflow-hidden rounded-md border border-brand-border">
              {SHEET_SIZES.map((o) => (
                <button key={o.value} title={t(o.title)} onClick={() => changeSheetSize(o.value)}
                        className={cn("flex h-9 items-center gap-1 px-2.5 text-xs font-medium",
                          sheetSize === o.value ? "bg-signal-red text-white" : "text-brand-dark hover:bg-subtle")}>
                  {o.value === "full" && <Maximize2 size={12} />} {t(o.label)}
                </button>
              ))}
            </div>
          </div>
          {activeCount > 0 && (
            <button className="btn-ghost h-9 text-xs" onClick={clearAll}><X size={12} /> {t("Clear ({n})", { n: activeCount })}</button>
          )}
        </div>
        {showFilters && (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
            {TEXTS.map((f) => (
              <input key={f.key} className="input" placeholder={t(f.label)} value={draft[f.key] ?? ""}
                     onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))} />
            ))}
            {CHOICE_FILTERS.map((s) => (
              <select key={s.key} className="input" value={filters[s.key] ?? ""} onChange={(e) => setFilter(s.key, e.target.value || undefined)}>
                <option value="">{t(s.label)}: {t("All")}</option>
                {SHEET_OPTIONS[s.key].map((o) => <option key={o.value} value={o.value}>{t(o.label)}</option>)}
                <option value="BLANK">{t("Blank")}</option>
              </select>
            ))}
          </div>
        )}
        {employeeName && (
          <div className="text-xs text-brand-muted">{t("Showing rows edited by")} <span className="font-semibold text-brand-dark">{employeeName}</span></div>
        )}
      </div>

      {/* ── The sheet ── */}
      <div className={cn("table-shell", sheetSize === "full" && "fixed inset-0 z-[45] !m-0 flex flex-col !rounded-none")}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-brand-border px-4 py-2.5">
          <div className="text-sm font-semibold text-brand-dark">
            {t("Advance Payment Sheet")}
            <span className="ml-2 text-xs font-normal text-brand-muted">
              {t("Shaded columns are filled in by Accounts. Enter saves, Esc cancels.")}
            </span>
          </div>
          <div className="flex items-center gap-2">
            {loading && <Loader2 size={14} className="animate-spin text-brand-muted" />}
            {sheetSize === "full" ? (
              <button className="btn-outline h-8 text-xs" onClick={() => changeSheetSize("normal")}>
                <Minimize2 size={12} /> {t("Exit full screen")}
              </button>
            ) : (
              <button className="btn-ghost h-8 px-2 text-xs" title={t("Full screen")} onClick={() => changeSheetSize("full")}>
                <Maximize2 size={14} />
              </button>
            )}
          </div>
        </div>
        <datalist id="cust-bill-status-options">
          {CUST_BILL_SUGGESTIONS.map((s) => <option key={s} value={s} />)}
        </datalist>
        {/* Scrolls both ways inside the card: the header row stays pinned on
            vertical scroll, Request ID stays pinned on horizontal. */}
        <div className={cn("report-scroll hub-scroll isolate",
          sheetSize === "large" && "!max-h-none",
          sheetSize === "full" && "!max-h-none min-h-0 flex-1")}>
          <table className="table-fixed border-separate border-spacing-0 text-sm" style={{ width: GRID_WIDTH }}>
            <colgroup>
              <col style={{ width: 150 }} />
              {COLS.map((c) => <col key={c.field} style={{ width: c.width }} />)}
            </colgroup>
            <thead>
              <tr className="table-header text-left">
                <th className="sticky left-0 top-0 !z-30 border-b border-r border-brand-border bg-subtle px-3 py-2.5">
                  <button onClick={() => toggleSort("request_no")}>{t("Request ID")}{sortMark("request_no")}</button>
                </th>
                {COLS.map((c) => (
                  <th key={c.field}
                      className={cn("sticky top-0 z-20 border-b border-r border-brand-border px-3 py-2.5 leading-tight",
                        c.account ? "bg-emerald-50 dark:bg-[#14302a]" : "bg-subtle",
                        (c.kind === "amount" || c.kind === "days") && "text-right")}>
                    {c.sort ? <button onClick={() => toggleSort(c.sort!)}>{t(c.label)}{sortMark(c.sort)}</button> : t(c.label)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading && rows.length === 0 ? (
                <tr><td colSpan={COLS.length + 1} className="px-3 py-10 text-center text-brand-muted"><Loader2 size={16} className="mx-auto animate-spin" /></td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={COLS.length + 1} className="px-3 py-10 text-center text-brand-muted">
                  {activeCount ? t("No payment requests match these filters.") : t("No payment requests have been submitted yet.")}
                </td></tr>
              ) : rows.map((r) => (
                <tr key={`${r.company_key ?? ""}-${r.id}`}
                    className={cn("group align-top", openId?.id === r.id && openId.company === (r.company_key ?? null) && "[&>td]:bg-subtle")}>
                  <td className="sticky left-0 z-10 border-b border-r border-brand-border bg-card px-3 py-2 group-hover:bg-subtle">
                    <button className="flex items-center gap-1 font-semibold text-brand-dark hover:text-signal-red"
                            onClick={() => setOpenId({ id: r.id, company: r.company_key ?? null })} title={t("Details and change history")}>
                      {r.request_no} <HistoryIcon size={12} className="text-brand-muted" />
                    </button>
                    {multiCompany && r.company_label && (
                      <div className="mt-0.5 inline-block rounded bg-subtle px-1.5 py-px text-[10px] font-medium text-brand-muted">{r.company_label}</div>
                    )}
                    {r.resubmission_count > 0 && <div className="mt-0.5 text-[10px] text-violet-600">{t("Resubmitted")}</div>}
                    {r.last_edited_by && (
                      <div className="mt-0.5 truncate text-[10px] text-brand-muted" title={r.last_edited_at ? fmtDateTime(r.last_edited_at) : ""}>
                        {r.last_edited_by}
                      </div>
                    )}
                  </td>
                  {COLS.map((c) => (
                    <td key={c.field}
                        className={cn("border-b border-r border-brand-border bg-card p-0 group-hover:bg-subtle/60",
                          c.account && "bg-emerald-50/40 dark:bg-emerald-500/[0.04]")}>
                      <SheetCell row={r} col={c} onSave={saveCell} onUpload={upload} enabled={enabled} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="border-t border-brand-border px-3">
          <Pager page={page} size={PAGE_SIZE} total={total} onPage={setPage} unit={t("requests")} />
        </div>
      </div>

      {/* ── Charts ── */}
      {summary && <AccountCharts s={summary} />}

      {openId !== null && (
        <RowDetail key={`${openId.company ?? ""}-${openId.id}`} id={openId.id} company={openId.company} onClose={() => setOpenId(null)} />
      )}
    </div>
  );
}

// ── One grid cell ─────────────────────────────────────────────────────────────
function cellText(row: PaymentRequestRow, field: string): string {
  const v = (row as unknown as Record<string, unknown>)[field];
  return v === null || v === undefined ? "" : String(v);
}

function SheetCell({ row, col, onSave, onUpload, enabled }: {
  row: PaymentRequestRow;
  col: Col;
  onSave: (row: PaymentRequestRow, field: string, value: unknown, expected: unknown) => Promise<void>;
  onUpload: (row: PaymentRequestRow, file: File) => Promise<void>;
  enabled: boolean;
}) {
  const { t } = useT();
  const pad = "px-3 py-2";
  switch (col.kind) {
    case "date":
      return <div className={cn(pad, "whitespace-nowrap text-xs")}>{row.submitted_at ? fmtDateTime(row.submitted_at) : "—"}</div>;
    case "readonly":
      return (
        <div className={pad}>
          <div className="truncate" title={cellText(row, col.field)}>{cellText(row, col.field) || "—"}</div>
          {col.field === "hariom_person" && row.requested_by_kind === "employee" && (
            <div className="text-[10px] text-brand-muted">{t("Employee portal")}</div>
          )}
        </div>
      );
    case "choice":
      return <ChoiceCell row={row} field={col.field as SheetChoiceField} onSave={onSave} />;
    case "files":
      return (
        <div className={pad}>
          {row.supplier_po_no && (
            <div className="mb-1 text-[11px] text-brand-muted">{t("Supplier PO")} {row.supplier_po_no}{row.po_no && row.po_no !== row.supplier_po_no ? ` · ${row.po_no}` : ""}</div>
          )}
          <PoPiFiles
            compact
            files={row.attachments}
            enabled={enabled}
            canUpload
            downloadUrl={(attId) => accountWorkloadApi.downloadUrl(row.id, attId, row.company_key)}
            onUpload={(f) => onUpload(row, f)}
          />
        </div>
      );
    default:
      return <TextCell row={row} col={col} onSave={onSave} />;
  }
}

function ChoiceCell({ row, field, onSave }: {
  row: PaymentRequestRow;
  field: SheetChoiceField;
  onSave: (row: PaymentRequestRow, field: string, value: unknown, expected: unknown) => Promise<void>;
}) {
  const { t } = useT();
  const current = row[field] as string | null;
  const [saving, setSaving] = useState(false);
  const tone = sheetOption(field, current)?.tone;
  return (
    <div className="relative px-2 py-1.5">
      <select
        aria-label={field}
        value={current ?? ""}
        disabled={saving}
        onChange={(e) => {
          setSaving(true);
          onSave(row, field, e.target.value || null, current).catch(() => undefined).finally(() => setSaving(false));
        }}
        className={cn(
          "w-full cursor-pointer appearance-none rounded-md border border-transparent px-2 py-1 pr-6 text-xs font-semibold outline-none",
          "hover:border-brand-border focus:border-signal-red/60",
          tone ? TONE[tone] : "bg-transparent text-brand-muted",
        )}
      >
        <option value="">—</option>
        {SHEET_OPTIONS[field].map((o) => <option key={o.value} value={o.value}>{t(o.label)}</option>)}
      </select>
      <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[9px] opacity-60">
        {saving ? <Loader2 size={11} className="animate-spin" /> : "▼"}
      </span>
    </div>
  );
}

function TextCell({ row, col, onSave }: {
  row: PaymentRequestRow;
  col: Col;
  onSave: (row: PaymentRequestRow, field: string, value: unknown, expected: unknown) => Promise<void>;
}) {
  const value = cellText(row, col.field);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const original = useRef(""); // what the user saw when they started editing
  const cancelled = useRef(false);
  const numeric = col.kind === "amount" || col.kind === "days";
  const multiline = col.kind === "longtext";

  const start = () => {
    original.current = value;
    cancelled.current = false;
    setDraft(value);
    setEditing(true);
  };

  const commit = () => {
    setEditing(false);
    if (cancelled.current) return;
    const next = numeric ? draft.replace(/[,₹\s]/g, "") : draft;
    if (next.trim() === original.current.trim()) return;
    setSaving(true);
    onSave(row, col.field, next.trim() === "" ? null : next, original.current || null)
      .catch(() => undefined)
      .finally(() => setSaving(false));
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      cancelled.current = true;
      (e.target as HTMLElement).blur();
    } else if (e.key === "Enter" && !(multiline && e.shiftKey)) {
      e.preventDefault();
      (e.target as HTMLElement).blur();
    }
  };

  if (editing) {
    const cls = cn("input h-full min-h-[38px] w-full rounded-none border-0 px-3 py-2 text-sm shadow-[inset_0_0_0_2px] shadow-signal-red/60",
      numeric && "text-right tabular-nums");
    return multiline ? (
      <textarea autoFocus className={cn(cls, "min-h-[84px] resize-y")} value={draft}
                onChange={(e) => setDraft(e.target.value)} onBlur={commit} onKeyDown={onKey} />
    ) : (
      <input autoFocus className={cls} value={draft} inputMode={numeric ? "decimal" : undefined}
             list={col.field === "cust_bill_status" ? "cust-bill-status-options" : undefined}
             onChange={(e) => setDraft(e.target.value)} onBlur={commit} onKeyDown={onKey} />
    );
  }

  const shown = col.kind === "amount" ? money(row.requested_amount) : value;
  return (
    <button
      type="button"
      onClick={start}
      onFocus={start}
      title={value || undefined}
      className={cn("block h-full min-h-[38px] w-full cursor-text px-3 py-2 text-left outline-none hover:shadow-[inset_0_0_0_1px] hover:shadow-brand-border",
        numeric && "text-right tabular-nums", col.kind === "amount" && "font-medium", saving && "opacity-50")}
    >
      {saving ? <Loader2 size={12} className="ml-auto animate-spin" /> : shown ? (
        <span className={cn(multiline ? "line-clamp-3 whitespace-pre-wrap" : "block truncate")}>{shown}</span>
      ) : <span className="text-brand-muted/50">—</span>}
    </button>
  );
}

// ── Details + change history drawer ───────────────────────────────────────────
function RowDetail({ id, company, onClose }: { id: number; company: string | null; onClose: () => void }) {
  const { t } = useT();
  const [d, setD] = useState<PaymentRequestDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(() => accountWorkloadApi.get(id, company).then(setD).catch((e) => setErr(errMsg(e))), [id, company]);
  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Drawer
      open
      onClose={onClose}
      title={d ? d.request_no : t("Loading…")}
      subtitle={d ? `${d.supplier_name ?? ""} · ${money(d.requested_amount)}` : null}
    >
      {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{err}</div>}
      {!d ? (
        !err && <div className="py-10 text-center"><Loader2 size={18} className="mx-auto animate-spin text-brand-muted" /></div>
      ) : (
        <>
          <Section title="Account columns"><AccountColumns d={d} /></Section>
          <Section title="Request"><RequestInfo d={d} /></Section>
          <Section title="PO / PI Attachment">
            <PoPiFiles
              files={d.attachments}
              enabled={d.attachments_enabled}
              canUpload
              downloadUrl={(attId) => accountWorkloadApi.downloadUrl(d.id, attId, company)}
              onUpload={async (f) => {
                await accountWorkloadApi.upload(d.id, "PO", f, company);
                await load();
              }}
            />
          </Section>
          <Section title="Change history"><History items={d.history} /></Section>
        </>
      )}
    </Drawer>
  );
}
