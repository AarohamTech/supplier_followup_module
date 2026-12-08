"use client";
import { useState } from "react";
import { Loader2, RefreshCw } from "@/components/icons";
import api from "@/lib/api";
import { useStore } from "@/lib/store";
import { useAuth } from "@/lib/auth";
import { Panel } from "./viz";

type CrmResult = { ok?: boolean; status?: string; result?: Record<string, unknown> } | null;

function summaryText(r: CrmResult): string {
  if (!r) return "Idle — POs sync automatically from the CRM";
  const res = (r.result || r) as Record<string, unknown>;
  if (r.status === "DISABLED" || res?.status === "DISABLED") {
    return "CRM ingestion is disabled (set CRM_INGEST_ENABLED)";
  }
  const num = (k: string) => Number(res?.[k] ?? 0);
  return `${num("created")} created, ${num("updated")} updated, ${num("skipped")} skipped, ${num("errors")} errors`;
}

export default function SyncCard() {
  const { hasRole } = useAuth();
  const refresh = useStore((s) => s.refresh);
  const loadSuppliers = useStore((s) => s.loadSuppliers);
  const kpis = useStore((s) => s.kpis);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CrmResult>(null);
  const [error, setError] = useState<string | null>(null);

  // CRM intake is an admin-only control.
  if (!hasRole("admin")) return null;

  const sync = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.crmSyncNow();
      setResult(r);
      await refresh();
      await loadSuppliers();
    } catch (e: any) {
      setError(e.message ?? "Sync failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel
      title="Live CRM Intake"
      action={
        <span className="inline-flex items-center gap-1.5 text-[13px] text-brand-muted">
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${error ? "bg-signal-red" : "bg-signal-green"}`} />
          {error ? "Error" : "Auto-synced"}
        </span>
      }
    >
      <div className="flex items-baseline gap-2">
        <span className="font-display text-[30px] font-semibold leading-none text-brand-dark">{kpis?.total_records ?? "-"}</span>
        <span className="text-[13px] text-brand-muted">Records in DB</span>
      </div>
      <div className="mt-3 text-xs text-brand-muted">Last sync</div>
      <div className={`mt-0.5 text-sm ${error ? "text-signal-red" : "text-brand-dark"}`}>{error ?? summaryText(result)}</div>
      <button onClick={sync} disabled={busy} className="btn-outline mt-4 w-full justify-center">
        {busy ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
        Sync from CRM now
      </button>
    </Panel>
  );
}
