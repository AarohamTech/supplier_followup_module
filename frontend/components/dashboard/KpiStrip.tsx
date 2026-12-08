"use client";
import { useStore } from "@/lib/store";
import { useT } from "@/lib/i18n";
import { SignalShape } from "./viz";

// Headline numbers. Each risk figure carries a thin meter: its share of all open lines.
export default function KpiStrip() {
  const { t } = useT();
  const k = useStore((s) => s.kpis);
  const total = k?.total_records ?? 0;
  const items: { label: string; value: number; signal?: string; fill?: string; strong?: boolean; meter?: boolean }[] = [
    { label: "Total records", value: total },
    { label: "Due today", value: k?.due_today_count ?? 0, fill: "rgb(var(--brand-dark))", meter: true },
    { label: "Overdue", value: k?.overdue_count ?? 0, fill: "rgb(var(--signal-red))", strong: true, meter: true },
    { label: "Black", value: k?.black_count ?? 0, signal: "BLACK", fill: "rgb(var(--signal-black))", strong: true, meter: true },
    { label: "Red signal", value: k?.red_count ?? 0, signal: "RED", fill: "rgb(var(--signal-red))", meter: true },
    { label: "HI required", value: k?.ai_required_count ?? 0, fill: "rgb(var(--brand-muted))", meter: true },
  ];
  return (
    <section
      aria-label={t("Procurement overview")}
      className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-brand-border bg-brand-border md:grid-cols-3 lg:grid-cols-6"
    >
      {items.map((it, i) => {
        const share = total ? Math.round((it.value / total) * 100) : 0;
        return (
          <div key={it.label} className="flex min-w-0 flex-col bg-card px-4 pb-3.5 pt-3 lg:px-5">
            <div className="flex items-center gap-2 text-[13px] text-brand-muted">
              {it.signal && <SignalShape signal={it.signal} />}
              <span className="truncate" title={t(it.label)}>{t(it.label)}</span>
            </div>
            <div className={`mt-0.5 font-display text-[30px] font-semibold leading-[1.1] tracking-[-0.01em] ${it.strong && it.value > 0 ? "text-signal-red" : "text-brand-dark"}`}>
              {it.value.toLocaleString("en-IN")}
            </div>
            {it.meter ? (
              <div className="mt-2 flex items-center gap-2" title={`${share}% of all open lines`}>
                <span className="h-1 flex-1 overflow-hidden rounded-full bg-subtle">
                  <span
                    className="ck-growx block h-full rounded-full"
                    style={{ width: `${share}%`, minWidth: it.value > 0 ? 3 : 0, background: it.fill, animationDelay: `${i * 50}ms` }}
                  />
                </span>
                <span className="tabular w-9 text-right text-xs text-brand-muted">{share}%</span>
              </div>
            ) : (
              <div className="mt-2 text-xs text-brand-muted">{t("Open lines")}</div>
            )}
          </div>
        );
      })}
    </section>
  );
}
