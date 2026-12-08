"use client";
import { useStore } from "@/lib/store";
import { fmtDate } from "@/lib/format";
import { Panel, PanelLink } from "./viz";

export default function RecentReplies() {
  const list = useStore((s) => s.list);
  const items = (list?.items ?? [])
    .filter((r) => r.last_supplier_reply)
    .slice(0, 3);
  return (
    <Panel title="Recent supplier replies" action={<PanelLink href="/mail-history">View all</PanelLink>}>
      <div className="flex flex-col">
        {items.length === 0 && <div className="text-sm text-brand-muted">No supplier replies recorded yet.</div>}
        {items.map((r, i) => (
          <div key={r.id} className={`flex gap-3 py-2.5 ${i ? "border-t border-brand-border" : "pt-0"}`}>
            <span aria-hidden="true" className="mt-1.5 h-2.5 w-[13px] shrink-0 rounded-[3px_3px_3px_0] bg-signal-green" />
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline justify-between gap-2">
                <span className="truncate text-sm font-semibold text-brand-dark">{r.supplier_name}</span>
                <span className="shrink-0 text-xs text-brand-muted">{fmtDate(r.last_followup_date)}</span>
              </div>
              <div className="mt-0.5 line-clamp-2 text-[13px] text-brand-muted">{r.last_supplier_reply}</div>
            </div>
          </div>
        ))}
      </div>
    </Panel>
  );
}
