"use client";

// Commitment-date approvals: every date a supplier enters in the portal waits
// here until the PO owner (or an admin) approves or rejects it. Approval writes
// the official commitment date and freezes the line; a later change comes back
// here as the next iteration. Shared by the staff app and the employee portal.
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Check, Loader2, RefreshCcw, Search, X } from "@/components/icons";

import { api } from "@/lib/api";
import type { CommitmentRequest } from "@/lib/types";

type Scope = "staff" | "employee";
type Tab = "PENDING" | "APPROVED" | "REJECTED" | "ALL";
const TABS: { key: Tab; label: string }[] = [
  { key: "PENDING", label: "Pending" },
  { key: "APPROVED", label: "Approved" },
  { key: "REJECTED", label: "Rejected" },
  { key: "ALL", label: "All" },
];

const fmt = (s?: string | null) => {
  if (!s) return "–";
  const d = new Date(s.length === 10 ? `${s}T00:00:00` : s);
  return Number.isNaN(+d) ? s : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
};
const days = (n: number) => `${Math.abs(n)} day${Math.abs(n) === 1 ? "" : "s"}`;

function Moved({ r }: { r: CommitmentRequest }) {
  if (r.moved_days == null) return <span className="text-brand-muted">First date</span>;
  if (r.moved_days === 0) return <span className="text-brand-muted">No change</span>;
  const later = r.moved_days > 0;
  return (
    <span className={`inline-flex items-center gap-1 font-semibold ${later ? "text-signal-red" : "text-signal-green"}`}>
      {later ? "+" : "−"}
      {days(r.moved_days)}
      <span className="font-normal text-brand-muted">{later ? "later" : "earlier"}</span>
    </span>
  );
}

function StatusPill({ r }: { r: CommitmentRequest }) {
  const map: Record<string, string> = {
    PENDING: "bg-amber-50 text-amber-700",
    APPROVED: "bg-emerald-50 text-emerald-700",
    REJECTED: "bg-red-50 text-signal-red",
  };
  const label: Record<string, string> = { PENDING: "Pending", APPROVED: "Approved", REJECTED: "Rejected" };
  return <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${map[r.status] ?? "bg-subtle text-brand-muted"}`}>{label[r.status] ?? r.status}</span>;
}

export default function CommitmentApprovals({ scope }: { scope: Scope }) {
  const [tab, setTab] = useState<Tab>("PENDING");
  const [mine, setMine] = useState(false);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [items, setItems] = useState<CommitmentRequest[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [busy, setBusy] = useState<number | "bulk" | null>(null);
  const [rejecting, setRejecting] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [askedDate, setAskedDate] = useState("");
  const [toast, setToast] = useState<{ text: string; bad?: boolean } | null>(null);

  // Debounce the search box.
  useEffect(() => {
    const id = setTimeout(() => setQ(search.trim()), 250);
    return () => clearTimeout(id);
  }, [search]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.commitmentApprovals({ status: tab, mine, search: q || undefined }, scope);
      setItems(res.items);
      setCounts(res.counts);
      setSelected((s) => s.filter((id) => res.items.some((r) => r.id === id && r.status === "PENDING")));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load approvals");
    } finally {
      setLoading(false);
    }
  }, [tab, mine, q, scope]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(id);
  }, [toast]);

  const pending = useMemo(() => items.filter((r) => r.status === "PENDING"), [items]);
  const allPicked = pending.length > 0 && pending.every((r) => selected.includes(r.id));

  const approve = async (ids: number[], key: number | "bulk") => {
    if (!ids.length) return;
    setBusy(key);
    try {
      const res = await api.approveCommitments(ids, scope);
      if (res.errors.length) setToast({ text: res.errors.join("; "), bad: true });
      else setToast({ text: `${res.done.length} date${res.done.length === 1 ? "" : "s"} approved and frozen` });
      setSelected([]);
      await load();
    } catch (e) {
      setToast({ text: e instanceof Error ? e.message : "Approval failed", bad: true });
    } finally {
      setBusy(null);
    }
  };

  const reject = async (id: number) => {
    if (!reason.trim()) return;
    setBusy(id);
    try {
      const res = await api.rejectCommitment(id, reason.trim(), scope, askedDate || null);
      if (res.errors.length) setToast({ text: res.errors.join("; "), bad: true });
      else
        setToast({
          text: askedDate
            ? "Date rejected. The supplier was asked to answer Yes or No to your date"
            : "Date rejected. The supplier can send a new one",
        });
      setRejecting(null);
      setReason("");
      setAskedDate("");
      await load();
    } catch (e) {
      setToast({ text: e instanceof Error ? e.message : "Reject failed", bad: true });
    } finally {
      setBusy(null);
    }
  };

  const showPick = tab === "PENDING" || tab === "ALL";
  const cols = showPick ? 9 : 8;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[28px] font-semibold leading-tight text-brand-dark">Commitment approvals</h1>
          <p className="mt-1 text-sm text-brand-muted">
            Supplier dates wait here until you approve them. An approved date is frozen; a change comes back as the next iteration.
          </p>
        </div>
        <button
          onClick={() => void load()}
          disabled={loading}
          aria-label="Refresh"
          title="Refresh"
          className="grid h-10 w-10 place-items-center rounded-full text-brand-muted transition-colors hover:bg-subtle hover:text-brand-dark active:scale-[0.97] disabled:opacity-50"
        >
          {loading ? <Loader2 size={17} className="animate-spin" /> : <RefreshCcw size={17} />}
        </button>
      </div>

      {/* Tabs, filters, bulk action */}
      <div className="flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Status" className="inline-flex rounded-xl bg-subtle p-1">
          {TABS.map((t) => {
            const on = tab === t.key;
            const n = t.key === "ALL" ? undefined : counts[t.key];
            return (
              <button
                key={t.key}
                role="tab"
                aria-selected={on}
                onClick={() => {
                  setTab(t.key);
                  setSelected([]);
                  setRejecting(null);
                }}
                className={`inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-sm font-semibold transition-[background-color,color,box-shadow] duration-200 active:scale-[0.97] ${
                  on ? "bg-card text-brand-dark shadow-card" : "text-brand-muted hover:text-brand-dark"
                }`}
              >
                {t.label}
                {n != null && (
                  <span className={`tabular rounded-full px-1.5 text-xs ${on && t.key === "PENDING" && n > 0 ? "bg-signal-red text-white" : "text-brand-muted"}`}>{n}</span>
                )}
              </button>
            );
          })}
        </div>
        {scope === "staff" && (
          <label className="inline-flex h-9 cursor-pointer select-none items-center gap-2 rounded-lg px-2 text-sm text-brand-dark">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} className="h-4 w-4 accent-[rgb(var(--signal-red))]" />
            My POs only
          </label>
        )}
        <label className="relative ml-auto block w-full max-w-xs">
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Supplier, PO or material"
            aria-label="Search supplier, PO or material"
            className="input h-10 pl-9"
          />
        </label>
      </div>

      {selected.length > 0 && (
        <div className="ck-rise flex flex-wrap items-center gap-3 rounded-xl border border-brand-border bg-card px-4 py-2.5 shadow-card">
          <span className="text-sm text-brand-dark">
            <span className="font-semibold">{selected.length}</span> selected
          </span>
          <button onClick={() => void approve(selected, "bulk")} disabled={busy != null} className="btn-primary">
            {busy === "bulk" ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
            Approve {selected.length}
          </button>
          <button onClick={() => setSelected([])} className="text-sm font-medium text-brand-muted hover:text-brand-dark">
            Clear
          </button>
        </div>
      )}

      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</div>}

      <div className="table-shell overflow-x-auto">
        <table className="w-full min-w-[1080px] text-sm">
          <thead>
            <tr className="table-header text-left">
              {showPick && (
                <th className="w-10 px-3 py-2.5">
                  <input
                    type="checkbox"
                    aria-label="Select all pending"
                    checked={allPicked}
                    disabled={!pending.length}
                    onChange={(e) => setSelected(e.target.checked ? pending.map((r) => r.id) : [])}
                    className="h-4 w-4 accent-[rgb(var(--signal-red))]"
                  />
                </th>
              )}
              <th className="px-3 py-2.5">Supplier and material</th>
              <th className="px-3 py-2.5">Needed</th>
              <th className="px-3 py-2.5">Approved date</th>
              <th className="px-3 py-2.5">Proposed date</th>
              <th className="px-3 py-2.5">Change</th>
              <th className="px-3 py-2.5">Supplier remark</th>
              <th className="px-3 py-2.5">Requested</th>
              <th className="px-3 py-2.5 text-right">{tab === "PENDING" ? "Decision" : "Status"}</th>
            </tr>
          </thead>
          <tbody>
            {loading && items.length === 0 ? (
              <tr>
                <td colSpan={cols} className="px-3 py-10 text-center text-brand-muted">
                  <Loader2 size={18} className="mx-auto animate-spin" />
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={cols} className="px-3 py-12 text-center text-brand-muted">
                  {tab === "PENDING" ? "Nothing waiting for approval." : "No requests here yet."}
                </td>
              </tr>
            ) : (
              items.map((r) => {
                const isPending = r.status === "PENDING";
                const late = r.late_days != null && r.late_days > 0;
                return (
                  <Fragment key={r.id}>
                    <tr className={`border-t border-brand-border align-top transition-colors ${selected.includes(r.id) ? "bg-subtle/70" : "hover:bg-subtle/40"}`}>
                      {showPick && (
                        <td className="px-3 py-3">
                          {isPending && (
                            <input
                              type="checkbox"
                              aria-label={`Select ${r.material_name}`}
                              checked={selected.includes(r.id)}
                              onChange={(e) => setSelected((s) => (e.target.checked ? [...s, r.id] : s.filter((x) => x !== r.id)))}
                              className="h-4 w-4 accent-[rgb(var(--signal-red))]"
                            />
                          )}
                        </td>
                      )}
                      <td className="max-w-[280px] px-3 py-3">
                        <div className="truncate font-semibold text-brand-dark" title={r.supplier_name ?? ""}>{r.supplier_name}</div>
                        <div className="truncate text-brand-muted" title={r.material_name}>
                          {r.material_name}, PO {r.po_short_ref || r.supplier_po_no}
                        </div>
                        <div className="mt-1 text-xs text-brand-muted">
                          {r.kind === "CHANGE" ? `Change ${r.iteration}` : "First date"}
                          {r.proposed_qty != null && `, ${Number(r.proposed_qty).toLocaleString("en-IN")}${r.uom ? ` ${r.uom}` : ""}`}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-brand-dark">{fmt(r.need_date)}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-brand-muted">{r.previous_date ? fmt(r.previous_date) : "–"}</td>
                      <td className="whitespace-nowrap px-3 py-3">
                        <div className="font-semibold text-brand-dark">{fmt(r.proposed_date)}</div>
                        {r.late_days != null && (
                          <div className={`text-xs ${late ? "text-signal-red" : "text-brand-muted"}`}>
                            {r.late_days === 0 ? "On the need date" : late ? `${days(r.late_days)} after need` : `${days(r.late_days)} before need`}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3">
                        <Moved r={r} />
                      </td>
                      <td className="max-w-[240px] px-3 py-3 text-brand-dark">
                        <span className="line-clamp-2" title={r.supplier_remark ?? ""}>{r.supplier_remark || <span className="text-brand-muted">–</span>}</span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-brand-muted">
                        <div>{fmt(r.requested_at)}</div>
                        <div className="text-xs">{r.requested_by}</div>
                      </td>
                      <td className="px-3 py-3 text-right">
                        {isPending ? (
                          <div className="flex justify-end gap-1.5">
                            <button
                              onClick={() => void approve([r.id], r.id)}
                              disabled={busy != null}
                              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-signal-green px-3 text-sm font-semibold text-white transition-[transform,opacity] hover:opacity-90 active:scale-[0.97] disabled:opacity-50"
                            >
                              {busy === r.id ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                              Approve
                            </button>
                            <button
                              onClick={() => {
                                setRejecting((x) => (x === r.id ? null : r.id));
                                setReason("");
                              }}
                              aria-expanded={rejecting === r.id}
                              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-brand-border px-3 text-sm font-semibold text-brand-dark transition-[transform,background-color] hover:bg-subtle active:scale-[0.97]"
                            >
                              <X size={14} />
                              Reject
                            </button>
                          </div>
                        ) : (
                          <div className="flex flex-col items-end gap-1">
                            <StatusPill r={r} />
                            <span className="text-xs text-brand-muted">
                              {r.decided_by}
                              {r.decided_at ? `, ${fmt(r.decided_at)}` : ""}
                            </span>
                            {r.decision_reason && (
                              <span className="max-w-[220px] text-right text-xs text-brand-dark" title={r.decision_reason}>
                                “{r.decision_reason}”
                              </span>
                            )}
                            {r.asked_date && (
                              <span className="text-xs font-semibold text-brand-dark">Asked for {fmt(r.asked_date)}</span>
                            )}
                          </div>
                        )}
                      </td>
                    </tr>
                    {rejecting === r.id && (
                      <tr className="bg-subtle/50">
                        <td colSpan={cols} className="px-3 pb-3 pt-1">
                          <div className="ck-rise flex flex-wrap items-start gap-2 md:pl-10">
                            <textarea
                              autoFocus
                              rows={2}
                              value={reason}
                              onChange={(e) => setReason(e.target.value)}
                              placeholder="Reason, shown to the supplier (for example: our line needs it by 14 Dec)"
                              aria-label="Reason for rejecting"
                              className="input min-h-[64px] flex-1 resize-y py-2"
                            />
                            {/* Optional: the date we need. The supplier then only answers Yes / No. */}
                            <label className="flex flex-col text-xs font-medium text-brand-muted">
                              Date we need (optional)
                              <input
                                type="date"
                                value={askedDate}
                                min={new Date().toISOString().slice(0, 10)}
                                onChange={(e) => setAskedDate(e.target.value)}
                                aria-label="Date we need"
                                className="input mt-1 h-10 py-1.5"
                              />
                            </label>
                            <button
                              onClick={() => void reject(r.id)}
                              disabled={!reason.trim() || busy != null}
                              className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-ink px-4 text-sm font-semibold text-white transition-[transform,opacity] hover:opacity-90 active:scale-[0.97] disabled:opacity-40"
                            >
                              {busy === r.id && <Loader2 size={14} className="animate-spin" />}
                              Reject date
                            </button>
                            <button onClick={() => setRejecting(null)} className="h-10 px-2 text-sm font-medium text-brand-muted hover:text-brand-dark">
                              Cancel
                            </button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div
        role="status"
        aria-live="polite"
        className="ck-toast fixed bottom-6 left-1/2 z-50 max-w-[calc(100%-40px)]"
        style={{
          transform: `translateX(-50%) translateY(${toast ? 0 : 16}px)`,
          opacity: toast ? 1 : 0,
          visibility: toast ? "visible" : "hidden",
        }}
      >
        <div className={`rounded-full px-5 py-2.5 text-sm font-medium text-white shadow-float ${toast?.bad ? "bg-signal-red" : "bg-ink"}`}>{toast?.text}</div>
      </div>
    </div>
  );
}
