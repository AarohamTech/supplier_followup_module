"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Loader2, PieChart, ShieldCheck } from "@/components/icons";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { WorkloadSignalDetail, WorkloadSignalQty } from "@/lib/types";
import PageHeader from "@/components/layout/PageHeader";
import { ExportButton, PendingPoTable, Tile, signalChip } from "@/components/reports/WorkloadShared";
import SignalQuantityTable from "@/components/reports/SignalQuantityTable";

const SIGNALS = ["GREEN", "YELLOW", "RED", "BLACK"] as const;
const title = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

/**
 * Workload Report → Overview → "Overall PO signal mix" → click a count
 * (e.g. Black 420): the follow-up report for exactly those lines across every
 * customer and supplier. `?signal=BLACK` deep-links here; the chips switch
 * signal in place. Managers/admins see the company, a user their own lines
 * (the API scopes it). Query params are read client-side (no Suspense needed).
 */
export default function WorkloadSignalPage() {
  const router = useRouter();
  const { hasRole } = useAuth();
  const canView = hasRole("user"); // staff user, manager or admin

  const [signal, setSignal] = useState<string | null>(null);
  const [data, setData] = useState<WorkloadSignalDetail | null>(null);
  const [qty, setQty] = useState<WorkloadSignalQty | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const s = (new URLSearchParams(window.location.search).get("signal") || "BLACK").toUpperCase();
    setSignal((SIGNALS as readonly string[]).includes(s) ? s : "BLACK");
  }, []);

  const load = useCallback(async (sig: string) => {
    setLoading(true);
    try {
      const [detail, lines] = await Promise.all([api.workloadSignalDetail(sig), api.workloadSignalLines(sig)]);
      setData(detail);
      setQty(lines);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (canView && signal) void load(signal);
  }, [canView, signal, load]);

  const pick = (s: string) => {
    setSignal(s);
    // Keep the URL shareable / back-button friendly.
    window.history.replaceState(null, "", `/reports/workload/signal?signal=${s}`);
  };

  if (!canView) {
    return (
      <div className="empty-state">
        <ShieldCheck className="mx-auto mb-2 h-6 w-6 text-brand-muted" />
        You need a <strong>user</strong>, <strong>manager</strong> or <strong>admin</strong> role to view this report.
      </div>
    );
  }

  const shown = data && data.signal === signal ? data : null;

  return (
    <div className="space-y-4">
      <button onClick={() => router.push("/reports/workload")} className="btn-ghost w-fit px-0 hover:bg-transparent">
        <ArrowLeft size={15} /> Back to workload report
      </button>

      {signal && (
        <PageHeader
          title={`${title(signal)} POs — follow-up report`}
          description="Every pending PO line with this signal, across all customers and suppliers — who owns it, how late it is and how often it was followed up."
          icon={PieChart}
          tone="red"
          actions={
            <ExportButton
              url={api.workloadSignalExportUrl(signal)}
              filename={`workload-${signal.toLowerCase()}-pos-${new Date().toISOString().slice(0, 10)}.xlsx`}
              label="Export this report"
            />
          }
        />
      )}

      {/* Signal switch with the overview counts, so the numbers match what was clicked. */}
      <div className="flex flex-wrap items-center gap-1.5">
        {SIGNALS.map((s) => (
          <button
            key={s}
            onClick={() => pick(s)}
            className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition ${
              signal === s ? "border-signal-red bg-red-50" : "border-brand-border hover:bg-subtle"
            }`}
          >
            <span className={`badge ${signalChip(s)}`}>{s}</span>
            {data && <span className="tabular-nums text-brand-dark">{data.pos[s.toLowerCase() as "green"].toLocaleString()}</span>}
          </button>
        ))}
        {loading && <Loader2 size={14} className="ml-1 animate-spin text-brand-muted" />}
      </div>

      {error && (
        <div role="alert" className="rounded-md border border-red-100 bg-red-50 px-3 py-2 text-xs text-signal-red">
          {error}
        </div>
      )}

      {loading && !shown && (
        <div className="empty-state">
          <Loader2 className="mx-auto mb-2 h-5 w-5 animate-spin text-brand-muted" /> Loading report…
        </div>
      )}

      {shown && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
            <Tile label={`${title(shown.signal)} PO lines`} value={shown.count} />
            <Tile label="Overdue (ship date passed)" value={shown.overdue} accent />
            <Tile label="Never followed up" value={shown.never_followed_up} accent />
            <Tile label="Follow-ups made" value={shown.followups} />
            <Tile label="Suppliers" value={shown.suppliers} />
            <Tile label="Buyers" value={shown.buyers} />
          </div>

          {qty && qty.signal === shown.signal && <SignalQuantityTable data={qty} />}

          <PendingPoTable rows={shown.pending_pos} showSupplier />
        </>
      )}
    </div>
  );
}
