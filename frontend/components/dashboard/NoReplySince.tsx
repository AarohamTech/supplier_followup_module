"use client";
import { useStore } from "@/lib/store";
import { Panel } from "./viz";

export default function NoReplySince() {
  const list = useStore((s) => s.list);
  const urgent = (list?.items ?? []).filter((r) => r.signal === "RED" || r.signal === "BLACK");
  const noReply = urgent.filter((r) => !r.last_supplier_reply).length;
  const share = urgent.length ? Math.round((noReply / urgent.length) * 100) : 0;
  return (
    <Panel title="Black / red without reply">
      <div className="flex items-baseline gap-2">
        <span className="font-display text-[30px] font-semibold leading-none text-brand-dark">{noReply}</span>
        <span className="text-[13px] text-brand-muted">of {urgent.length} on this page</span>
      </div>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-subtle" title={`${share}% have no supplier reply`}>
        <span className="ck-growx block h-full rounded-full bg-signal-red" style={{ width: `${share}%`, minWidth: noReply ? 4 : 0 }} />
      </div>
      <p className="mt-2 text-xs leading-relaxed text-brand-muted">Black or red records awaiting a supplier response</p>
    </Panel>
  );
}
