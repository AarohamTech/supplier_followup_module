"use client";
import { useStore } from "@/lib/store";
import { useT } from "@/lib/i18n";
import { Meter, Panel } from "./viz";

// Workload: each bucket against the whole open book (not side by side with it).
export default function OverdueDonut() {
  const { t } = useT();
  const k = useStore((s) => s.kpis);
  const total = k?.total_records ?? 0;
  const share = (v: number) => (total ? `${Math.round((v / total) * 100)}%` : "0%");
  const rows = [
    { label: t("Overdue"), value: k?.overdue_count ?? 0, fill: "rgb(var(--signal-red))" },
    { label: t("Due Today"), value: k?.due_today_count ?? 0, fill: "rgb(var(--brand-dark))" },
    { label: t("HI Req."), value: k?.ai_required_count ?? 0, fill: "rgb(var(--brand-muted))" },
  ];
  return (
    <Panel title={t("Workload Overview")}>
      <div className="flex items-baseline gap-2">
        <span className="font-display text-[30px] font-semibold leading-none text-brand-dark">{total.toLocaleString("en-IN")}</span>
        <span className="text-[13px] text-brand-muted">{t("Total")}</span>
      </div>
      <div className="mt-4 flex flex-col gap-1">
        {rows.map((r, i) => (
          <Meter key={r.label} label={r.label} value={r.value} max={total} fill={r.fill} delay={i * 60} figure={<>{r.value.toLocaleString("en-IN")} <span className="font-normal text-brand-muted">{share(r.value)}</span></>} />
        ))}
      </div>
    </Panel>
  );
}
