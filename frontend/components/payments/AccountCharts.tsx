"use client";

import {
  Bar,
  BarChart,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { useT } from "@/lib/i18n";
import { useTheme } from "@/lib/theme";
import type { AccountWorkloadSummary } from "@/lib/types";
import { STAGE_META, money, moneyShort, valueLabel } from "./shared";

// One fixed hue per stage so a stage reads the same in every chart.
const STAGE_COLOR: Record<string, string> = {
  NEW: "#3B82F6",
  IN_VERIFICATION: "#F59E0B",
  CORRECTION_REQUIRED: "#8B5CF6",
  APPROVAL_PENDING: "#EAB308",
  APPROVED: "#10B981",
  PAYMENT_PROCESSING: "#06B6D4",
  COMPLETED: "#374151",
  REJECTED: "#EF4444",
};
const PAY_COLOR: Record<string, string> = {
  APPROVED: "#10B981",
  PAYMENT_INITIATED: "#3B82F6",
  PARTIALLY_PAID: "#F59E0B",
  PAID: "#374151",
  FAILED: "#EF4444",
};

function useInk() {
  const isDark = useTheme((s) => s.isDark);
  return {
    ink: isDark ? "#9AA3B2" : "#6B7280",
    cursor: isDark ? "#ffffff14" : "#00000008",
    blue: isDark ? "#60A5FA" : "#3B82F6",
    green: isDark ? "#34D399" : "#10B981",
    amber: isDark ? "#FBBF24" : "#F59E0B",
    completed: isDark ? "#D1D5DB" : "#374151",
  };
}

function ChartCard({ title, children, empty }: { title: string; children: React.ReactNode; empty?: boolean }) {
  const { t } = useT();
  return (
    <div className="card p-4">
      <div className="mb-3 text-sm font-semibold text-brand-dark">{t(title)}</div>
      {empty ? (
        <div className="flex h-52 items-center justify-center text-xs text-brand-muted">{t("No requests in this view.")}</div>
      ) : (
        <div className="h-52">{children}</div>
      )}
    </div>
  );
}

export default function AccountCharts({ s }: { s: AccountWorkloadSummary }) {
  const { t } = useT();
  const c = useInk();
  const none = s.cards.total === 0;

  const stageData = s.by_stage
    .filter((x) => x.count > 0)
    .map((x) => ({ name: t(STAGE_META[x.stage]?.label ?? x.stage), value: x.count, stage: x.stage }));
  const pva = [
    { name: t("Pending"), value: s.pending_vs_approved.pending, fill: c.amber },
    { name: t("Approved"), value: s.pending_vs_approved.approved, fill: c.green },
    { name: t("Rejected"), value: s.pending_vs_approved.rejected, fill: "#EF4444" },
  ];
  const emp = s.employees.map((e) => ({
    name: e.name.length > 14 ? `${e.name.slice(0, 13)}…` : e.name,
    [t("Pending verification")]: e.pending_verification,
    [t("Approval pending")]: e.approval_pending + e.correction_required,
    [t("In payment")]: e.approved - e.completed,
    [t("Completed")]: e.completed,
  }));
  const daily = s.daily.map((d) => ({ ...d, label: d.day.slice(5) }));
  const hasDaily = daily.some((d) => d.requests > 0);
  const amounts = [
    { name: t("Requested"), value: s.amounts.requested, fill: c.blue },
    { name: t("Approved"), value: s.amounts.approved, fill: c.green },
    { name: t("Paid"), value: s.amounts.paid, fill: c.completed },
  ];
  const pay = s.payment_completion.by_status.map((x) => ({
    name: t(valueLabel(x.status)), value: x.count, fill: PAY_COLOR[x.status] ?? c.ink,
  }));

  const axis = { tick: { fontSize: 10, fill: c.ink }, tickLine: false, axisLine: false } as const;

  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      <ChartCard title="Payment Requests by Status" empty={none}>
        <ResponsiveContainer>
          <PieChart>
            <Pie data={stageData} dataKey="value" nameKey="name" innerRadius={45} outerRadius={75} paddingAngle={2}>
              {stageData.map((x) => <Cell key={x.stage} fill={STAGE_COLOR[x.stage] ?? c.ink} />)}
            </Pie>
            <Tooltip />
            <Legend wrapperStyle={{ fontSize: 11 }} />
          </PieChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Pending vs Approved Requests" empty={none}>
        <ResponsiveContainer>
          <BarChart data={pva}>
            <XAxis dataKey="name" {...axis} />
            <YAxis allowDecimals={false} width={28} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} />
            <Bar dataKey="value" name={t("Requests")} radius={[4, 4, 0, 0]} maxBarSize={48}>
              {pva.map((x) => <Cell key={x.name} fill={x.fill} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Employee-wise Workload" empty={emp.length === 0 || none}>
        <ResponsiveContainer>
          <BarChart data={emp} layout="vertical" margin={{ left: 8 }}>
            <XAxis type="number" allowDecimals={false} {...axis} />
            <YAxis type="category" dataKey="name" width={96} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} />
            <Legend wrapperStyle={{ fontSize: 10 }} />
            <Bar dataKey={t("Pending verification")} stackId="a" fill={c.blue} />
            <Bar dataKey={t("Approval pending")} stackId="a" fill={c.amber} />
            <Bar dataKey={t("In payment")} stackId="a" fill={c.green} />
            <Bar dataKey={t("Completed")} stackId="a" fill={c.completed} radius={[0, 3, 3, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Daily Payment Requests" empty={!hasDaily}>
        <ResponsiveContainer>
          <BarChart data={daily}>
            <XAxis dataKey="label" {...axis} interval="preserveStartEnd" />
            <YAxis allowDecimals={false} width={24} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} />
            <Bar dataKey="requests" name={t("Requests")} fill={c.blue} radius={[3, 3, 0, 0]} maxBarSize={14} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Requested Amount vs Approved Amount" empty={none}>
        <ResponsiveContainer>
          <BarChart data={amounts}>
            <XAxis dataKey="name" {...axis} />
            <YAxis width={56} tickFormatter={(v) => moneyShort(v)} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} formatter={(v) => money(Number(v))} />
            <Bar dataKey="value" name={t("Amount")} radius={[4, 4, 0, 0]} maxBarSize={56}>
              {amounts.map((x) => <Cell key={x.name} fill={x.fill} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Payment Completion Summary" empty={pay.length === 0}>
        <div className="flex h-full flex-col">
          <div className="grid grid-cols-2 gap-2 text-center">
            <div className="rounded-md bg-subtle px-2 py-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-brand-muted">{t("Paid")}</div>
              <div className="text-sm font-semibold tabular-nums">{money(s.payment_completion.paid_amount)}</div>
            </div>
            <div className="rounded-md bg-subtle px-2 py-1.5">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-brand-muted">{t("Outstanding")}</div>
              <div className="text-sm font-semibold tabular-nums">{money(s.payment_completion.outstanding_amount)}</div>
            </div>
          </div>
          <div className="min-h-0 flex-1">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={pay} dataKey="value" nameKey="name" innerRadius={30} outerRadius={55} paddingAngle={2}>
                  {pay.map((x) => <Cell key={x.name} fill={x.fill} />)}
                </Pie>
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} layout="vertical" align="right" verticalAlign="middle" />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
      </ChartCard>
    </div>
  );
}
