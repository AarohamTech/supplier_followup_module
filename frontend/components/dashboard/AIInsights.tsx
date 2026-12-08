"use client";
import { useStore } from "@/lib/store";
import { useT } from "@/lib/i18n";
import { Sparkles } from "@/components/icons";
import { Panel, SignalShape } from "./viz";

export default function AIInsights() {
  const { t } = useT();
  const list = useStore((s) => s.list);
  const k = useStore((s) => s.kpis);

  // Each insight keeps its severity, shown as the signal shape beside it.
  const items: { text: string; signal?: string }[] = [];
  if (k) {
    if (k.black_count) items.push({ signal: "BLACK", text: t("{n} BLACK record(s) flagged for escalation.", { n: k.black_count }) });
    if (k.red_count) items.push({ signal: "RED", text: t("{n} RED record(s) overdue — urgent follow-up due today.", { n: k.red_count }) });
    if (k.ai_required_count) items.push({ text: t("{n} record(s) need AI-generated follow-up mails.", { n: k.ai_required_count }) });
    if (k.due_today_count) items.push({ signal: "YELLOW", text: t("{n} shipment(s) are due today — confirm dispatch.", { n: k.due_today_count }) });
  }
  // top supplier with most overdue / RED+BLACK rows
  const supplierCounts = new Map<string, number>();
  (list?.items ?? []).forEach((r) => {
    if (r.signal === "RED" || r.signal === "BLACK") {
      const s = r.supplier_name ?? "Unknown";
      supplierCounts.set(s, (supplierCounts.get(s) ?? 0) + 1);
    }
  });
  const topSupplier = [...supplierCounts.entries()].sort((a, b) => b[1] - a[1])[0];
  if (topSupplier)
    items.push({ signal: "RED", text: t("{supplier} has {n} BLACK / RED PO line(s).", { supplier: topSupplier[0], n: topSupplier[1] }) });

  if (!items.length) items.push({ signal: "GREEN", text: t("All records are on track. No immediate action required.") });

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          <Sparkles size={15} className="text-signal-red" />
          Harmony Intelligent
        </span>
      }
    >
      <ul className="flex flex-col gap-2.5">
        {items.map((it, i) => (
          <li key={i} className="ck-fade flex gap-3 text-sm leading-snug text-brand-dark" style={{ animationDelay: `${i * 60}ms` }}>
            <span className="mt-[5px] grid w-3 shrink-0 place-items-center">
              {it.signal ? <SignalShape signal={it.signal} /> : <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-brand-muted" />}
            </span>
            <span>{it.text}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
