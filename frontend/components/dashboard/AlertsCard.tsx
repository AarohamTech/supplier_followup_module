"use client";
import { useStore } from "@/lib/store";
import { Meter, Panel, PanelLink, SignalShape } from "./viz";

// Each alert as a share of all open lines, so the size of the problem is visible.
export default function AlertsCard() {
  const k = useStore((s) => s.kpis);
  const total = k?.total_records ?? 0;
  return (
    <Panel title="System Alerts" action={<PanelLink href="/black-followups">View black follow-ups</PanelLink>} className="min-h-40">
      <div className="flex flex-col gap-1">
        <Meter label="Black" value={k?.black_count ?? 0} max={total} mark={<SignalShape signal="BLACK" />} fill="rgb(var(--signal-black))" />
        <Meter label="Red (Overdue)" value={k?.red_count ?? 0} max={total} mark={<SignalShape signal="RED" />} fill="rgb(var(--signal-red))" delay={60} />
        <Meter label="HI Follow-up Required" value={k?.ai_required_count ?? 0} max={total} fill="rgb(var(--brand-muted))" delay={120} />
      </div>
    </Panel>
  );
}
