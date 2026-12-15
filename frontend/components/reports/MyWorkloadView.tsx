"use client";

import { useEffect, useState } from "react";
import { Loader2, PieChart } from "@/components/icons";

import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/format";
import type { WorkloadUserDetail } from "@/lib/types";
import SignalDonut from "@/components/dashboard/SignalDonut";
import PageHeader from "@/components/layout/PageHeader";
import {
  BreakdownChips,
  ExportButton,
  OpenTaskTable,
  PendingPoTable,
  ThroughputChart,
  Tile,
} from "@/components/reports/WorkloadShared";
import { useT } from "@/lib/i18n";

/** "My Workload" — the admin per-user workload report, always scoped to the
 *  logged-in user on the server. Used by the employee portal and the staff app. */
export default function MyWorkloadView({
  load,
  exportUrl,
}: {
  load: () => Promise<WorkloadUserDetail>;
  exportUrl: string;
}) {
  const { t } = useT();
  const { user } = useAuth();
  const [data, setData] = useState<WorkloadUserDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    load()
      .then((d) => !cancelled && setData(d))
      .catch((e) => !cancelled && setError((e as Error).message));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const name = user?.full_name || user?.username || t("My workload");

  return (
    <div className="space-y-4">
      {error && (
        <div role="alert" className="rounded-md border border-red-100 bg-red-50 px-3 py-2 text-xs text-signal-red">
          {error}
        </div>
      )}

      {!data && !error && (
        <div className="empty-state">
          <Loader2 className="mx-auto mb-2 h-5 w-5 animate-spin text-brand-muted" /> {t("Building your report…")}
        </div>
      )}

      {data && (
        <>
          <PageHeader
            title={t("Workload — {name}", { name })}
            description={[
              data.user.emp_code ? `desk ${data.user.emp_code}` : null,
              data.user.last_login_at ? `last login ${fmtDate(data.user.last_login_at)}` : null,
            ]
              .filter(Boolean)
              .join(" · ") || t("Your POs, tasks and throughput.")}
            icon={PieChart}
            tone="red"
            actions={
              <ExportButton
                url={exportUrl}
                filename={`my-workload-${new Date().toISOString().slice(0, 10)}.xlsx`}
                label={t("Export my report")}
              />
            }
          />

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
            <Tile label={t("Pending POs")} value={data.pos.pending} />
            <Tile label={t("Overdue POs")} value={data.pos.overdue} accent />
            <Tile label={t("Red / Black POs")} value={data.pos.red + data.pos.black} accent />
            <Tile label={t("Open tasks")} value={data.tasks.open} />
            <Tile label={t("Overdue tasks")} value={data.tasks.overdue} accent />
            <Tile label={t("Due today")} value={data.tasks.due_today} />
            <Tile label={t("Done (all time)")} value={data.tasks.done} />
            <Tile label={t("Avg cycle (h)")} value={data.avg_cycle_hours ?? "—"} />
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            <SignalDonut
              title={t("My PO signal mix")}
              green={data.pos.green}
              yellow={data.pos.yellow}
              red={data.pos.red}
              black={data.pos.black}
            />
            <ThroughputChart data={data.throughput} />
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            <BreakdownChips title={t("Tasks by status")} data={data.by_status} />
            <BreakdownChips title={t("Tasks by priority")} data={data.by_priority} />
          </div>

          <PendingPoTable rows={data.pending_pos} showSupplier />
          <OpenTaskTable rows={data.open_tasks} />
        </>
      )}
    </div>
  );
}
