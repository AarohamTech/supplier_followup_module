"use client";
import { useStore } from "@/lib/store";
import { Meter, Panel, PanelLink } from "./viz";

export default function EmailMasterCard() {
  const suppliers = useStore((s) => s.suppliers);
  const total = suppliers.length;
  const active = suppliers.filter((s) => s.is_active).length;
  return (
    <Panel title="Email Master" action={<PanelLink href="/emails">Manage emails</PanelLink>} className="min-h-40">
      <div className="font-display text-[30px] font-semibold leading-none text-brand-dark">{total.toLocaleString("en-IN")}</div>
      <div className="mt-1 text-[13px] text-brand-muted">Total Mappings</div>
      <div className="mt-auto pt-3">
        <Meter label="Active" value={active} max={total} figure={`${active} of ${total}`} fill="rgb(var(--signal-green))" />
      </div>
    </Panel>
  );
}
