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
import type { AccountWorkloadSummary, SheetBreakdown } from "@/lib/types";
import { SHEET_OPTIONS, type SheetChoiceField, type Tone, money, moneyShort } from "./shared";

// Chart hue for each badge tone, so a value reads the same in the grid and the charts.
const HEX: Record<Tone, string> = {
  green: "#10B981",
  red: "#EF4444",
  amber: "#F59E0B",
  violet: "#8B5CF6",
  blue: "#3B82F6",
  cyan: "#06B6D4",
  grey: "#9CA3AF",
};

function useInk() {
  const isDark = useTheme((s) => s.isDark);
  return {
    ink: isDark ? "#9AA3B2" : "#6B7280",
    cursor: isDark ? "#ffffff14" : "#00000008",
    blank: isDark ? "#6B7280" : "#CBD5E1",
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
  const none = !s.cards?.total;

  // `?? []`: never crash on a partial summary (e.g. a reply from an older server mid-deploy).
  const colored = (field: SheetChoiceField, rows?: SheetBreakdown[]) =>
    (rows ?? []).map((b) => {
      const tone = SHEET_OPTIONS[field].find((o) => o.value === b.value)?.tone;
      return { ...b, name: b.value === "BLANK" ? t("Blank") : t(b.label), fill: tone ? HEX[tone] : c.blank };
    });
  const pay = colored("payment_status", s.payment_status);
  const gst = colored("gst_status", s.gst_status);
  const sunil = colored("sunil_status", s.sunil_status);
  const daily = (s.daily ?? []).map((d) => ({ ...d, label: d.day.slice(5) }));
  const hasDaily = daily.some((d) => d.requests > 0);
  const emp = (s.employees ?? [])
    .filter((e) => e.edits > 0)
    .map((e) => ({
      name: e.name.length > 14 ? `${e.name.slice(0, 13)}…` : e.name,
      [t("GST STATUS")]: e.gst_updates,
      [t("ACCOUNT STATUS")]: e.sunil_updates,
      [t("PAYMENT STATUS")]: e.payment_updates,
      [t("Other cells")]: e.edits - e.gst_updates - e.sunil_updates - e.payment_updates,
    }));

  const axis = { tick: { fontSize: 10, fill: c.ink }, tickLine: false, axisLine: false } as const;
  const countBars = (data: typeof pay, vertical = false) => (
    <ResponsiveContainer>
      <BarChart data={data} layout={vertical ? "vertical" : "horizontal"} margin={vertical ? { left: 8 } : undefined}>
        {vertical ? (
          <>
            <XAxis type="number" allowDecimals={false} {...axis} />
            <YAxis type="category" dataKey="name" width={92} {...axis} />
          </>
        ) : (
          <>
            <XAxis dataKey="name" {...axis} />
            <YAxis allowDecimals={false} width={28} {...axis} />
          </>
        )}
        <Tooltip cursor={{ fill: c.cursor }} />
        <Bar dataKey="count" name={t("Requests")} radius={vertical ? [0, 4, 4, 0] : [4, 4, 0, 0]} maxBarSize={vertical ? 18 : 48}>
          {data.map((x) => <Cell key={x.value} fill={x.fill} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );

  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      <ChartCard title="Requests by PAYMENT STATUS" empty={none}>
        <ResponsiveContainer>
          <PieChart>
            <Pie data={pay.filter((x) => x.count > 0)} dataKey="count" nameKey="name" innerRadius={45} outerRadius={75} paddingAngle={2}>
              {pay.filter((x) => x.count > 0).map((x) => <Cell key={x.value} fill={x.fill} />)}
            </Pie>
            <Tooltip />
            <Legend wrapperStyle={{ fontSize: 11 }} />
          </PieChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="GST STATUS" empty={none}>{countBars(gst)}</ChartCard>

      <ChartCard title="ACCOUNT STATUS" empty={none}>{countBars(sunil, true)}</ChartCard>

      <ChartCard title="Daily Payment Requests" empty={!hasDaily}>
        <ResponsiveContainer>
          <BarChart data={daily}>
            <XAxis dataKey="label" {...axis} interval="preserveStartEnd" />
            <YAxis allowDecimals={false} width={24} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} />
            <Bar dataKey="requests" name={t("Requests")} fill={HEX.blue} radius={[3, 3, 0, 0]} maxBarSize={14} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Amount by PAYMENT STATUS" empty={none}>
        <ResponsiveContainer>
          <BarChart data={pay}>
            <XAxis dataKey="name" {...axis} />
            <YAxis width={56} tickFormatter={(v) => moneyShort(v)} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} formatter={(v) => money(Number(v))} />
            <Bar dataKey="amount" name={t("Amount")} radius={[4, 4, 0, 0]} maxBarSize={56}>
              {pay.map((x) => <Cell key={x.value} fill={x.fill} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <ChartCard title="Employee-wise Activity" empty={emp.length === 0}>
        <ResponsiveContainer>
          <BarChart data={emp} layout="vertical" margin={{ left: 8 }}>
            <XAxis type="number" allowDecimals={false} {...axis} />
            <YAxis type="category" dataKey="name" width={96} {...axis} />
            <Tooltip cursor={{ fill: c.cursor }} />
            <Legend wrapperStyle={{ fontSize: 10 }} />
            <Bar dataKey={t("GST STATUS")} stackId="a" fill={HEX.amber} />
            <Bar dataKey={t("ACCOUNT STATUS")} stackId="a" fill={HEX.violet} />
            <Bar dataKey={t("PAYMENT STATUS")} stackId="a" fill={HEX.green} />
            <Bar dataKey={t("Other cells")} stackId="a" fill={HEX.blue} radius={[0, 3, 3, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}
