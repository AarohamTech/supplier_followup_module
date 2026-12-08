"use client";

import { useEffect, useState } from "react";
import { RefreshCcw } from "@/components/icons";
import { api } from "@/lib/api";
import type { MailEngineHealth } from "@/lib/types";
import { Panel } from "./viz";

export default function MailEngineStatusCard() {
  const [health, setHealth] = useState<MailEngineHealth | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    try {
      setHealth(await api.getEngineHealth());
    } catch {
      /* ignore */
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    const id = setInterval(load, 30000);
    return () => clearInterval(id);
  }, []);

  const q = health?.queue;
  const running = health?.scheduler_running;

  const stats = [
    { label: "Pending Queue", value: q?.pending_outbox },
    { label: "Failed Mails", value: q?.failed_outbox, bad: true },
    { label: "Sent Today", value: q?.sent_today },
  ];
  const link = (name: string, s?: { ok?: boolean; enabled?: boolean }) => {
    const state = s?.ok ? "OK" : s?.enabled === false ? "Off" : "Down";
    return (
      <span className="inline-flex items-center gap-1.5">
        <span aria-hidden="true" className={`h-2 w-2 rounded-full ${s?.ok ? "bg-signal-green" : s?.enabled === false ? "bg-brand-muted/50" : "bg-signal-red"}`} />
        {name} {state}
      </span>
    );
  };

  return (
    <Panel
      title={
        <span className="flex items-center gap-2.5">
          Mail Engine
          <span className={`inline-flex items-center gap-1.5 text-[13px] font-normal ${running ? "text-brand-muted" : "text-signal-red"}`}>
            <span aria-hidden="true" className={`h-2 w-2 rounded-full ${running ? "bg-signal-green" : "bg-signal-red"}`} />
            {running ? "Running" : "Stopped"}
          </span>
        </span>
      }
      action={
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="grid h-8 w-8 place-items-center rounded-full text-brand-muted transition-colors hover:bg-subtle hover:text-brand-dark active:scale-[0.97]"
          aria-label="Refresh engine status"
        >
          <RefreshCcw size={14} className={loading ? "animate-spin" : ""} />
        </button>
      }
    >
      <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] md:items-center">
        <div className="grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-brand-border bg-brand-border">
          {stats.map((s) => (
            <div key={s.label} className="bg-card px-3 py-2.5">
              <div className={`font-display text-2xl font-semibold leading-none ${s.bad && (s.value ?? 0) > 0 ? "text-signal-red" : "text-brand-dark"}`}>
                {s.value ?? "—"}
              </div>
              <div className="mt-1 text-xs text-brand-muted">{s.label}</div>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-[13px] text-brand-muted">
          {link("SMTP", health?.smtp)}
          {link("IMAP", health?.imap)}
          {health?.last_error?.message ? (
            <span className="min-w-0 max-w-full truncate text-signal-red" title={health.last_error.message}>
              {health.last_error.job_name}: {health.last_error.message}
            </span>
          ) : (
            <span>No recent errors</span>
          )}
        </div>
      </div>
    </Panel>
  );
}
