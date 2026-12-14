"use client";

// PO release gate: a PO arriving from the CRM (already CRM-approved) waits here
// until its owner (or an admin) releases it. Until then the supplier does not
// see it in the portal, gets no follow-up mail about it, and it is not in the
// Communication Hub. Shared by the staff app and the employee portal.
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Check, ChevronRight, Loader2, Pause, RefreshCcw, Search } from "@/components/icons";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { PoReleaseGroup, PoReleaseStatus } from "@/lib/types";

type Scope = "staff" | "employee";
const TABS: { key: PoReleaseStatus; label: string }[] = [
  { key: "PENDING", label: "Waiting" },
  { key: "ON_HOLD", label: "On hold" },
  { key: "RELEASED", label: "Released" },
];

const fmt = (s?: string | null) => {
  if (!s) return "–";
  const d = new Date(s.length === 10 ? `${s}T00:00:00` : s);
  return Number.isNaN(+d) ? s : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
};
const money = (n?: number | null) =>
  n == null ? "–" : `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const qty = (n?: number | null, uom?: string | null) =>
  n == null ? "–" : `${Number(n).toLocaleString("en-IN")}${uom ? ` ${uom}` : ""}`;

const SIGNAL_DOT: Record<string, string> = {
  BLACK: "bg-signal-black",
  RED: "bg-signal-red",
  YELLOW: "bg-signal-yellow",
  GREEN: "bg-signal-green",
};

function daysUntil(s?: string | null): number | null {
  if (!s) return null;
  const d = new Date(`${s.slice(0, 10)}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((+d - +today) / 86400000);
}

function NeedCell({ date }: { date?: string | null }) {
  const n = daysUntil(date);
  return (
    <div className="whitespace-nowrap">
      <div className="text-brand-dark">{fmt(date)}</div>
      {n != null && (
        <div className={`text-xs ${n < 0 ? "font-semibold text-signal-red" : n <= 7 ? "text-amber-700" : "text-brand-muted"}`}>
          {n < 0 ? `${-n} day${n === -1 ? "" : "s"} overdue` : n === 0 ? "Due today" : `in ${n} day${n === 1 ? "" : "s"}`}
        </div>
      )}
    </div>
  );
}

export default function PoApprovals({ scope }: { scope: Scope }) {
  const { hasRole } = useAuth();
  // Non-admin staff only ever get their own POs from the API, so the toggle is admin-only.
  const isAdmin = scope === "staff" && hasRole("admin");
  const [tab, setTab] = useState<PoReleaseStatus>("PENDING");
  const [mine, setMine] = useState(false);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [items, setItems] = useState<PoReleaseGroup[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState<string[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [holding, setHolding] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [toast, setToast] = useState<{ text: string; bad?: boolean } | null>(null);

  useEffect(() => {
    const id = setTimeout(() => setQ(search.trim()), 250);
    return () => clearTimeout(id);
  }, [search]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.poApprovals({ status: tab, mine, search: q || undefined }, scope);
      setItems(res.items);
      setCounts(res.counts);
      setSelected((s) => s.filter((k) => res.items.some((g) => g.key === k)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load POs");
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

  const decidable = tab !== "RELEASED";
  const allPicked = decidable && items.length > 0 && items.every((g) => selected.includes(g.key));
  const pickedValue = useMemo(
    () => items.filter((g) => selected.includes(g.key)).reduce((sum, g) => sum + (g.value ?? 0), 0),
    [items, selected],
  );

  const release = async (keys: string[], busyKey: string) => {
    if (!keys.length) return;
    setBusy(busyKey);
    try {
      const res = await api.releasePos(keys, scope);
      if (res.errors.length) setToast({ text: res.errors.join("; "), bad: true });
      else setToast({ text: `${res.done.length} PO${res.done.length === 1 ? "" : "s"} released to the supplier` });
      setSelected([]);
      await load();
    } catch (e) {
      setToast({ text: e instanceof Error ? e.message : "Release failed", bad: true });
    } finally {
      setBusy(null);
    }
  };

  const hold = async (key: string) => {
    if (!reason.trim()) return;
    setBusy(key);
    try {
      const res = await api.holdPo(key, reason.trim(), scope);
      if (res.errors.length) setToast({ text: res.errors.join("; "), bad: true });
      else setToast({ text: "PO on hold. The supplier still can't see it" });
      setHolding(null);
      setReason("");
      await load();
    } catch (e) {
      setToast({ text: e instanceof Error ? e.message : "Hold failed", bad: true });
    } finally {
      setBusy(null);
    }
  };

  const toggleOpen = (key: string) => setOpen((o) => (o.includes(key) ? o.filter((k) => k !== key) : [...o, key]));
  const cols = decidable ? 11 : 10;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[28px] font-semibold leading-tight text-brand-dark">PO approvals</h1>
          <p className="mt-1 max-w-2xl text-sm text-brand-muted">
            New CRM-approved POs wait here. The supplier sees a PO, and gets follow-ups about it, only after you release it.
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

      <div className="flex flex-wrap items-center gap-3">
        <div role="tablist" aria-label="Status" className="inline-flex rounded-xl bg-subtle p-1">
          {TABS.map((t) => {
            const on = tab === t.key;
            const n = counts[t.key];
            return (
              <button
                key={t.key}
                role="tab"
                aria-selected={on}
                onClick={() => {
                  setTab(t.key);
                  setSelected([]);
                  setHolding(null);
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
        {isAdmin && (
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
            placeholder="Supplier, PO, customer or material"
            aria-label="Search supplier, PO, customer or material"
            className="input h-10 pl-9"
          />
        </label>
      </div>

      {selected.length > 0 && (
        <div className="ck-rise flex flex-wrap items-center gap-3 rounded-xl border border-brand-border bg-card px-4 py-2.5 shadow-card">
          <span className="text-sm text-brand-dark">
            <span className="font-semibold">{selected.length}</span> PO{selected.length === 1 ? "" : "s"} selected
            {pickedValue > 0 && <span className="text-brand-muted">, {money(pickedValue)}</span>}
          </span>
          <button onClick={() => void release(selected, "bulk")} disabled={busy != null} className="btn-primary">
            {busy === "bulk" ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
            Release {selected.length}
          </button>
          <button onClick={() => setSelected([])} className="text-sm font-medium text-brand-muted hover:text-brand-dark">
            Clear
          </button>
        </div>
      )}

      {error && <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</div>}

      <div className="table-shell overflow-x-auto">
        <table className="w-full min-w-[1240px] text-sm">
          <thead>
            <tr className="table-header text-left">
              {decidable && (
                <th className="w-10 px-3 py-2.5">
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allPicked}
                    disabled={!items.length}
                    onChange={(e) => setSelected(e.target.checked ? items.map((g) => g.key) : [])}
                    className="h-4 w-4 accent-[rgb(var(--signal-red))]"
                  />
                </th>
              )}
              <th className="px-3 py-2.5">PO and supplier</th>
              <th className="px-3 py-2.5">Customer</th>
              <th className="px-3 py-2.5">PO created by</th>
              <th className="whitespace-nowrap px-3 py-2.5">Email Mapped</th>
              <th className="whitespace-nowrap px-3 py-2.5">Supplier Email ID</th>
              <th className="px-3 py-2.5 text-right">Lines</th>
              <th className="px-3 py-2.5 text-right">Value</th>
              <th className="px-3 py-2.5">First need date</th>
              <th className="px-3 py-2.5">{tab === "PENDING" ? "Waiting since" : "PO date"}</th>
              <th className="px-3 py-2.5 text-right">{tab === "RELEASED" ? "Released" : "Decision"}</th>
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
                  {tab === "PENDING"
                    ? "No POs waiting. New CRM-approved POs appear here after each sync."
                    : tab === "ON_HOLD"
                      ? "No POs on hold."
                      : "No POs released through this page yet."}
                </td>
              </tr>
            ) : (
              items.map((g) => {
                const isOpen = open.includes(g.key);
                const picked = selected.includes(g.key);
                return (
                  <Fragment key={g.key}>
                    <tr className={`border-t border-brand-border align-top transition-colors ${picked ? "bg-subtle/70" : "hover:bg-subtle/40"}`}>
                      {decidable && (
                        <td className="px-3 py-3">
                          <input
                            type="checkbox"
                            aria-label={`Select PO ${g.po_ref}`}
                            checked={picked}
                            onChange={(e) => setSelected((s) => (e.target.checked ? [...s, g.key] : s.filter((x) => x !== g.key)))}
                            className="h-4 w-4 accent-[rgb(var(--signal-red))]"
                          />
                        </td>
                      )}
                      <td className="max-w-[300px] px-3 py-3">
                        <button
                          onClick={() => toggleOpen(g.key)}
                          aria-expanded={isOpen}
                          className="group flex max-w-full items-start gap-1.5 text-left"
                        >
                          <ChevronRight
                            size={16}
                            className={`mt-0.5 shrink-0 text-brand-muted transition-transform duration-200 ${isOpen ? "rotate-90" : ""}`}
                          />
                          <span className="min-w-0">
                            <span className="flex items-center gap-2 font-semibold text-brand-dark">
                              {g.signal && <span aria-hidden className={`h-2 w-2 shrink-0 rounded-full ${SIGNAL_DOT[g.signal] ?? "bg-brand-muted"}`} />}
                              <span className="truncate group-hover:underline">PO {g.po_ref}</span>
                            </span>
                            <span className="block truncate text-brand-muted" title={g.supplier_name ?? ""}>{g.supplier_name}</span>
                          </span>
                        </button>
                      </td>
                      <td className="max-w-[200px] px-3 py-3">
                        <span className="line-clamp-2 text-brand-dark" title={g.customer_name ?? ""}>
                          {g.customer_name || <span className="text-brand-muted">–</span>}
                        </span>
                      </td>
                      <td className="max-w-[180px] px-3 py-3">
                        {g.created_by ? (
                          <>
                            <span className="block truncate text-brand-dark" title={g.created_by}>{g.created_by}</span>
                            {g.owner_emp_code && g.owner_emp_code !== g.created_by && (
                              <span className="block text-xs text-brand-muted">{g.owner_emp_code}</span>
                            )}
                          </>
                        ) : (
                          <span className="text-brand-muted">–</span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${
                            g.email_mapped ? "bg-green-50 text-signal-green" : "bg-red-50 text-signal-red"
                          }`}
                        >
                          {g.email_mapped ? "YES" : "NO"}
                        </span>
                      </td>
                      <td className="max-w-[240px] px-3 py-3">
                        {!g.email_mapped ? (
                          <span className="text-brand-muted">Not Mapped</span>
                        ) : g.supplier_emails?.length ? (
                          g.supplier_emails.map((e) => (
                            <span key={e} className="block truncate text-brand-dark" title={e}>{e}</span>
                          ))
                        ) : (
                          <span className="text-brand-muted">–</span>
                        )}
                      </td>
                      <td className="tabular px-3 py-3 text-right text-brand-dark">{g.lines.length}</td>
                      <td className="tabular whitespace-nowrap px-3 py-3 text-right font-semibold text-brand-dark">{money(g.value)}</td>
                      <td className="px-3 py-3">
                        <NeedCell date={g.earliest_need} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-3 text-brand-muted">
                        {fmt(tab === "PENDING" ? g.requested_at : g.po_date)}
                      </td>
                      <td className="px-3 py-3 text-right">
                        {decidable ? (
                          <div className="flex flex-col items-end gap-1.5">
                            <div className="flex justify-end gap-1.5">
                              <button
                                onClick={() => void release([g.key], g.key)}
                                disabled={busy != null}
                                className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-signal-green px-3 text-sm font-semibold text-white transition-[transform,opacity] hover:opacity-90 active:scale-[0.97] disabled:opacity-50"
                              >
                                {busy === g.key && holding !== g.key ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
                                Release
                              </button>
                              {tab === "PENDING" && (
                                <button
                                  onClick={() => {
                                    setHolding((x) => (x === g.key ? null : g.key));
                                    setReason("");
                                  }}
                                  aria-expanded={holding === g.key}
                                  className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-brand-border px-3 text-sm font-semibold text-brand-dark transition-[transform,background-color] hover:bg-subtle active:scale-[0.97]"
                                >
                                  <Pause size={14} />
                                  Hold
                                </button>
                              )}
                            </div>
                            {tab === "ON_HOLD" && (
                              <span className="max-w-[240px] text-right text-xs text-brand-muted">
                                {g.reason && <span className="text-brand-dark">“{g.reason}”</span>}
                                <span className="block">
                                  {g.decided_by}
                                  {g.decided_at ? `, ${fmt(g.decided_at)}` : ""}
                                </span>
                              </span>
                            )}
                          </div>
                        ) : (
                          <div className="text-xs text-brand-muted">
                            <div className="font-medium text-brand-dark">{fmt(g.decided_at)}</div>
                            {g.decided_by}
                          </div>
                        )}
                      </td>
                    </tr>
                    {holding === g.key && (
                      <tr className="bg-subtle/50">
                        <td colSpan={cols} className="px-3 pb-3 pt-1">
                          <div className="ck-rise flex flex-wrap items-start gap-2 md:pl-10">
                            <textarea
                              autoFocus
                              rows={2}
                              value={reason}
                              onChange={(e) => setReason(e.target.value)}
                              placeholder="Why hold it? (for example: rate not final, waiting for customer confirmation)"
                              aria-label="Reason for holding the PO"
                              className="input min-h-[64px] flex-1 resize-y py-2"
                            />
                            <button
                              onClick={() => void hold(g.key)}
                              disabled={!reason.trim() || busy != null}
                              className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-ink px-4 text-sm font-semibold text-white transition-[transform,opacity] hover:opacity-90 active:scale-[0.97] disabled:opacity-40"
                            >
                              {busy === g.key && <Loader2 size={14} className="animate-spin" />}
                              Hold PO
                            </button>
                            <button onClick={() => setHolding(null)} className="h-10 px-2 text-sm font-medium text-brand-muted hover:text-brand-dark">
                              Cancel
                            </button>
                          </div>
                        </td>
                      </tr>
                    )}
                    {isOpen && (
                      <tr className="bg-subtle/30">
                        <td colSpan={cols} className="px-3 pb-3 pt-0">
                          <div className="ck-fade overflow-hidden rounded-lg border border-brand-border bg-card md:ml-10">
                            <table className="w-full text-sm">
                              <thead>
                                <tr className="text-left text-xs text-brand-muted">
                                  <th className="px-3 py-2 font-medium">Material</th>
                                  <th className="px-3 py-2 text-right font-medium">Qty</th>
                                  <th className="px-3 py-2 text-right font-medium">Rate</th>
                                  <th className="px-3 py-2 font-medium">Need date</th>
                                </tr>
                              </thead>
                              <tbody>
                                {g.lines.map((l) => (
                                  <tr key={l.id} className="border-t border-brand-border">
                                    <td className="max-w-[420px] px-3 py-2">
                                      <span className="flex items-center gap-2">
                                        {l.signal && <span aria-hidden className={`h-1.5 w-1.5 shrink-0 rounded-full ${SIGNAL_DOT[l.signal.toUpperCase()] ?? "bg-brand-muted"}`} />}
                                        <span className="truncate text-brand-dark" title={l.material_name}>{l.material_name}</span>
                                      </span>
                                    </td>
                                    <td className="tabular whitespace-nowrap px-3 py-2 text-right text-brand-dark">{qty(l.qty, l.uom)}</td>
                                    <td className="tabular whitespace-nowrap px-3 py-2 text-right text-brand-muted">{money(l.rate)}</td>
                                    <td className="whitespace-nowrap px-3 py-2 text-brand-dark">{fmt(l.need_date)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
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
