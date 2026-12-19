"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import PageHeader from "@/components/layout/PageHeader";
import Pager from "@/components/ui/Pager";
import { ClipboardCheck, Download, ListFilter, Loader2, RefreshCw, Search, X } from "@/components/icons";
import { downloadXlsx } from "@/components/reports/WorkloadShared";
import { accountWorkloadApi } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type {
  AccountWorkloadFilters,
  AccountWorkloadSummary,
  PaymentRequestRow,
} from "@/lib/types";
import AccountCharts from "./AccountCharts";
import AccountRequestPanel from "./AccountRequestPanel";
import { StageBadge, StatusBadge, errMsg, money } from "./shared";

const PAGE_SIZE = 50;
// The page polls a cheap change token, and only reloads the report when it moves.
const POLL_MS = 20_000;

type FilterKey = keyof AccountWorkloadFilters;

/** Card → the filter it applies when clicked. */
const CARDS: { key: keyof AccountWorkloadSummary["cards"]; label: string; filter: AccountWorkloadFilters; tone?: string; hint?: string }[] = [
  { key: "total", label: "Total Payment Requests", filter: {} },
  { key: "new", label: "New Requests", filter: { stage: "NEW" }, tone: "text-blue-600" },
  { key: "pending_verification", label: "Pending Verification", filter: { stage: "NEW,IN_VERIFICATION" }, tone: "text-amber-600", hint: "New + in verification" },
  { key: "gst_pending", label: "GST Verification Pending", filter: { gst_status: "PENDING", stage: "NEW,IN_VERIFICATION,CORRECTION_REQUIRED" }, tone: "text-amber-600" },
  { key: "approval_pending", label: "Approval Pending", filter: { stage: "APPROVAL_PENDING" }, tone: "text-amber-600" },
  { key: "approved", label: "Approved Requests", filter: { approval_status: "APPROVED" }, tone: "text-emerald-600" },
  { key: "rejected", label: "Rejected Requests", filter: { stage: "REJECTED" }, tone: "text-signal-red" },
  { key: "payment_processing", label: "Payment Processing", filter: { stage: "PAYMENT_PROCESSING" }, tone: "text-cyan-600" },
  { key: "completed", label: "Completed Payments", filter: { stage: "COMPLETED" } },
];

const SELECTS: { key: FilterKey; label: string; options: [string, string][] }[] = [
  { key: "gst_status", label: "GST Status", options: [["PENDING", "Pending"], ["VERIFIED", "Verified"], ["REJECTED", "Rejected"]] },
  {
    key: "verification_status", label: "Verification Status",
    options: [["PENDING", "Pending"], ["IN_REVIEW", "In Review"], ["VERIFIED", "Verified"], ["CORRECTION_REQUIRED", "Correction Required"], ["REJECTED", "Rejected"]],
  },
  { key: "approval_status", label: "Approval Status", options: [["PENDING", "Pending"], ["APPROVED", "Approved"], ["REJECTED", "Rejected"]] },
  {
    key: "payment_status", label: "Payment Status",
    options: [["PENDING", "Pending"], ["APPROVED", "Approved"], ["PAYMENT_INITIATED", "Payment Initiated"], ["PARTIALLY_PAID", "Partially Paid"], ["PAID", "Paid"], ["FAILED", "Failed"]],
  },
  {
    key: "stage", label: "Stage",
    options: [["NEW", "New"], ["IN_VERIFICATION", "In Verification"], ["CORRECTION_REQUIRED", "Correction Required"], ["APPROVAL_PENDING", "Approval Pending"], ["APPROVED", "Approved"], ["PAYMENT_PROCESSING", "Payment Processing"], ["COMPLETED", "Completed"], ["REJECTED", "Rejected"]],
  },
];

const TEXTS: { key: FilterKey; label: string }[] = [
  { key: "request_no", label: "Request ID" },
  { key: "requested_by", label: "Requested By" },
  { key: "company", label: "Company" },
  { key: "supplier", label: "Supplier" },
  { key: "po", label: "PO Number" },
];

function nextStep(r: PaymentRequestRow): string {
  switch (r.stage) {
    case "NEW":
    case "IN_VERIFICATION":
      return "Verify";
    case "APPROVAL_PENDING":
      return "Approve / Reject";
    case "APPROVED":
    case "PAYMENT_PROCESSING":
      return "Update Payment";
    case "CORRECTION_REQUIRED":
      return "Awaiting requester";
    default:
      return "View";
  }
}

export default function AccountWorkload() {
  const { t } = useT();
  const [filters, setFilters] = useState<AccountWorkloadFilters>({});
  const [draft, setDraft] = useState<AccountWorkloadFilters>({}); // typed text, applied on debounce
  const [summary, setSummary] = useState<AccountWorkloadSummary | null>(null);
  const [rows, setRows] = useState<PaymentRequestRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("-updated");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [exporting, setExporting] = useState<"filtered" | "all" | null>(null);
  const token = useRef<string>("");
  const [tokenState, setTokenState] = useState("");

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const [s, list] = await Promise.all([
        accountWorkloadApi.summary(filters),
        accountWorkloadApi.list(filters, { page, size: PAGE_SIZE, sort }),
      ]);
      setSummary(s);
      setRows(list.items);
      setTotal(list.total);
      token.current = s.change_token;
      setTokenState(s.change_token);
      setUpdatedAt(new Date());
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, [filters, page, sort]);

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
    const id = Number(new URLSearchParams(window.location.search).get("request"));
    if (id) setOpenId(id);
  }, []);

  const setFilter = (key: FilterKey, value: string | undefined) => {
    setFilters((f) => {
      const next = { ...f };
      if (value) next[key] = value;
      else delete next[key];
      return next;
    });
    setPage(1);
  };

  const applyCard = (f: AccountWorkloadFilters) => {
    setFilters((cur) => {
      const keep: AccountWorkloadFilters = {};
      // Keep search / dates / employee / text filters; swap status-type filters.
      (["q", "date_from", "date_to", "assigned_to", ...TEXTS.map((x) => x.key)] as FilterKey[]).forEach((k) => {
        if (cur[k]) keep[k] = cur[k];
      });
      return { ...keep, ...f };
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
    if (!filters.assigned_to) return null;
    if (filters.assigned_to === "unassigned") return t("Unassigned");
    return summary?.employees.find((e) => String(e.user_id) === filters.assigned_to)?.name ?? null;
  }, [filters.assigned_to, summary, t]);

  const doExport = async (which: "filtered" | "all") => {
    setExporting(which);
    try {
      await downloadXlsx(
        accountWorkloadApi.exportUrl(which === "all" ? {} : filters),
        `account-workload-${which}-${new Date().toISOString().slice(0, 10)}.xlsx`,
      );
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setExporting(null);
    }
  };

  const toggleSort = (key: string) => setSort((s) => (s === `-${key}` ? key : `-${key}`));
  const sortMark = (key: string) => (sort === `-${key}` ? " ↓" : sort === key ? " ↑" : "");

  return (
    <div className="page-stack">
      <PageHeader
        title={t("Account Workload Report")}
        description={
          <span className="inline-flex flex-wrap items-center gap-2">
            {t("Verify, approve and pay submitted payment requests.")}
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
                    title={t("Export the requests matching the current filters")}>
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

      {error && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</div>}

      {/* ── Summary cards ── */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-9">
        {CARDS.map((c) => {
          const value = summary?.cards[c.key] ?? 0;
          const active = c.key !== "total" && Object.entries(c.filter).every(([k, v]) => filters[k as FilterKey] === v);
          return (
            <button
              key={c.key}
              onClick={() => (active ? applyCard({}) : applyCard(c.filter))}
              title={c.hint ? t(c.hint) : undefined}
              className={cn("card px-3.5 py-3 text-left transition hover:ring-1 hover:ring-brand-border", active && "ring-2 ring-signal-red/50")}
            >
              <div className="text-[10px] font-semibold uppercase leading-tight tracking-wider text-brand-muted">{t(c.label)}</div>
              <div className={cn("mt-1 text-2xl font-semibold tabular-nums", value > 0 && c.tone ? c.tone : "text-brand-dark")}>
                {summary ? value.toLocaleString() : <span className="skeleton inline-block h-6 w-8 rounded" />}
              </div>
            </button>
          );
        })}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {([
          ["Total Requested Amount", summary?.amounts.requested],
          ["Total Approved Amount", summary?.amounts.approved],
          ["Total Paid Amount", summary?.amounts.paid],
        ] as const).map(([label, v]) => (
          <div key={label} className="card px-4 py-3">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-brand-muted">{t(label)}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums text-brand-dark">{summary ? money(v ?? 0) : "—"}</div>
          </div>
        ))}
      </div>

      {/* ── Filters ── */}
      <div className="card space-y-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1">
            <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
            <input className="input pl-8" placeholder={t("Search request ID, PO, supplier, requester, GSTIN…")}
                   value={draft.q ?? ""} onChange={(e) => setDraft((d) => ({ ...d, q: e.target.value }))} />
          </div>
          <select className="input w-auto" value={filters.assigned_to ?? ""} onChange={(e) => setFilter("assigned_to", e.target.value || undefined)}>
            <option value="">{t("All account employees")}</option>
            {(summary?.employees ?? []).filter((e) => e.user_id != null).map((e) => (
              <option key={e.user_id} value={String(e.user_id)}>{e.name}{e.is_active ? "" : ` (${t("inactive")})`}</option>
            ))}
            <option value="unassigned">{t("Unassigned")}</option>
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
            {SELECTS.map((s) => (
              <select key={s.key} className="input" value={filters[s.key] ?? ""} onChange={(e) => setFilter(s.key, e.target.value || undefined)}>
                <option value="">{t(s.label)}: {t("All")}</option>
                {s.options.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}
              </select>
            ))}
          </div>
        )}
        {employeeName && (
          <div className="text-xs text-brand-muted">{t("Showing work for")} <span className="font-semibold text-brand-dark">{employeeName}</span></div>
        )}
      </div>

      {/* ── Employee-wise workload ── */}
      {summary && (
        <div className="table-shell">
          <div className="border-b border-brand-border px-4 py-2.5 text-sm font-semibold text-brand-dark">{t("Employee-wise Account Workload")}</div>
          <table className="w-full text-sm">
            <thead className="bg-subtle/60">
              <tr className="table-header text-left">
                <th className="px-3 py-2">{t("Account Employee")}</th>
                {["Assigned", "In Progress", "Pending Verification", "Approval Pending", "Approved", "Rejected", "Completed Payments"].map((h) => (
                  <th key={h} className="px-3 py-2 text-right">{t(h)}</th>
                ))}
                <th className="px-3 py-2 text-right">{t("Paid Amount")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {summary.employees.length === 0 ? (
                <tr><td colSpan={9} className="px-3 py-6 text-center text-brand-muted">
                  {t("No Account Department logins yet. An admin can create them on the Users page with the “account” role.")}
                </td></tr>
              ) : summary.employees.map((e) => {
                const key = e.user_id == null ? "unassigned" : String(e.user_id);
                const active = filters.assigned_to === key;
                return (
                  <tr key={key} className={cn("cursor-pointer hover:bg-subtle", active && "bg-subtle")}
                      onClick={() => setFilter("assigned_to", active ? undefined : key)}>
                    <td className="px-3 py-2 font-medium text-brand-dark">
                      {e.user_id == null ? t("Unassigned") : e.name}
                      {!e.is_active && <span className="ml-1 text-xs font-normal text-brand-muted">({t("inactive")})</span>}
                    </td>
                    {[e.assigned, e.in_progress, e.pending_verification, e.approval_pending, e.approved, e.rejected, e.completed].map((v, i) => (
                      <td key={i} className={cn("px-3 py-2 text-right tabular-nums", v === 0 && "text-brand-muted")}>{v}</td>
                    ))}
                    <td className="px-3 py-2 text-right tabular-nums">{money(e.paid_amount)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* ── Charts ── */}
      {summary && <AccountCharts s={summary} />}

      {/* ── Requests table ── */}
      <div className="table-shell">
        <div className="flex items-center justify-between border-b border-brand-border px-4 py-2.5">
          <div className="text-sm font-semibold text-brand-dark">{t("Payment Requests")}</div>
          {loading && <Loader2 size={14} className="animate-spin text-brand-muted" />}
        </div>
        {/* Scrolls both ways inside the card: the header row stays pinned on
            vertical scroll, Request ID and Action stay pinned on horizontal. */}
        <div className="report-scroll hub-scroll">
          <table className="w-full min-w-[1900px] text-sm">
            <thead className="bg-subtle/60">
              <tr className="table-header text-left">
                <th className="sticky left-0 !z-20 bg-subtle px-3 py-2.5">
                  <button onClick={() => toggleSort("request_no")}>{t("Request ID")}{sortMark("request_no")}</button>
                </th>
                <th className="px-3 py-2.5"><button onClick={() => toggleSort("request_date")}>{t("Request Date")}{sortMark("request_date")}</button></th>
                <th className="px-3 py-2.5">{t("Requested By")}</th>
                <th className="px-3 py-2.5">{t("Company Name")}</th>
                <th className="px-3 py-2.5"><button onClick={() => toggleSort("supplier")}>{t("Supplier Name")}{sortMark("supplier")}</button></th>
                <th className="px-3 py-2.5">{t("Supplier GST Number")}</th>
                <th className="px-3 py-2.5">{t("PO Number")}</th>
                <th className="px-3 py-2.5">{t("Customer Name")}</th>
                <th className="px-3 py-2.5">{t("Material Description")}</th>
                <th className="px-3 py-2.5 text-right"><button onClick={() => toggleSort("amount")}>{t("Requested Amount")}{sortMark("amount")}</button></th>
                <th className="px-3 py-2.5">{t("GST Status")}</th>
                <th className="px-3 py-2.5">{t("Account Verification")}</th>
                <th className="px-3 py-2.5">{t("Approval Status")}</th>
                <th className="px-3 py-2.5">{t("Payment Status")}</th>
                <th className="px-3 py-2.5">{t("Assigned Account Employee")}</th>
                <th className="px-3 py-2.5"><button onClick={() => toggleSort("updated")}>{t("Last Updated")}{sortMark("updated")}</button></th>
                <th className="sticky right-0 !z-20 bg-subtle px-3 py-2.5">{t("Action")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {loading && rows.length === 0 ? (
                <tr><td colSpan={17} className="px-3 py-10 text-center text-brand-muted"><Loader2 size={16} className="mx-auto animate-spin" /></td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={17} className="px-3 py-10 text-center text-brand-muted">
                  {activeCount ? t("No payment requests match these filters.") : t("No payment requests have been submitted yet.")}
                </td></tr>
              ) : rows.map((r) => (
                <tr key={r.id} className={cn("group hover:bg-subtle", openId === r.id && "bg-subtle")}>
                  <td className="sticky left-0 z-10 bg-card px-3 py-2.5 group-hover:bg-subtle">
                    <button className="font-semibold text-brand-dark hover:text-signal-red" onClick={() => setOpenId(r.id)}>{r.request_no}</button>
                    <div className="mt-0.5"><StageBadge stage={r.stage} /></div>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5">{fmtDate(r.submitted_at)}</td>
                  <td className="px-3 py-2.5">
                    {r.requested_by_name}
                    {r.requested_by_kind === "employee" && <div className="text-[11px] text-brand-muted">{t("Employee portal")}</div>}
                  </td>
                  <td className="px-3 py-2.5">{r.company_name ?? "—"}</td>
                  <td className="max-w-[200px] px-3 py-2.5"><div className="truncate" title={r.supplier_name ?? ""}>{r.supplier_name ?? "—"}</div></td>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs">{r.supplier_gst_number ?? "—"}</td>
                  <td className="whitespace-nowrap px-3 py-2.5">{r.supplier_po_no}{r.po_no ? <div className="text-[11px] text-brand-muted">{r.po_no}</div> : null}</td>
                  <td className="max-w-[160px] px-3 py-2.5"><div className="truncate" title={r.customer_name ?? ""}>{r.customer_name ?? "—"}</div></td>
                  <td className="max-w-[240px] px-3 py-2.5"><div className="line-clamp-2" title={r.material_description ?? ""}>{r.material_description ?? "—"}</div></td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right font-medium tabular-nums">
                    {money(r.requested_amount)}
                    {r.approved_amount != null && r.approved_amount !== r.requested_amount && (
                      <div className="text-[11px] font-normal text-emerald-700">{t("Approved")} {money(r.approved_amount)}</div>
                    )}
                  </td>
                  <td className="px-3 py-2.5"><StatusBadge value={r.gst_status} /></td>
                  <td className="px-3 py-2.5"><StatusBadge value={r.verification_status} /></td>
                  <td className="px-3 py-2.5"><StatusBadge value={r.approval_status} /></td>
                  <td className="px-3 py-2.5">
                    <StatusBadge value={r.payment_status} />
                    {r.paid_amount > 0 && <div className="mt-0.5 text-[11px] tabular-nums text-brand-muted">{money(r.paid_amount)}</div>}
                  </td>
                  <td className="px-3 py-2.5">{r.assigned_to_name ?? <span className="text-brand-muted">{t("Unassigned")}</span>}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-xs text-brand-muted">{fmtDateTime(r.updated_at)}</td>
                  <td className="sticky right-0 z-10 bg-card px-3 py-2.5 group-hover:bg-subtle">
                    <button
                      className={cn("whitespace-nowrap text-xs", nextStep(r) === "View" || nextStep(r) === "Awaiting requester" ? "btn-outline h-8" : "btn-dark h-8")}
                      onClick={() => setOpenId(r.id)}
                    >
                      {t(nextStep(r))}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="border-t border-brand-border px-3">
          <Pager page={page} size={PAGE_SIZE} total={total} onPage={setPage} unit={t("requests")} />
        </div>
      </div>

      {openId !== null && (
        <AccountRequestPanel
          key={openId}
          id={openId}
          accountUsers={summary?.account_users ?? []}
          refreshKey={tokenState}
          onClose={() => setOpenId(null)}
          onChanged={() => void load(true)}
        />
      )}
    </div>
  );
}
