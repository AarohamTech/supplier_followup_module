"use client";
import { useStore } from "@/lib/store";
import { Meter, Panel, PanelLink } from "./viz";

export default function SupplierMasterCard() {
  const suppliers = useStore((s) => s.supplierMasters);
  const total = suppliers.length;
  const mappedSuppliers = suppliers.filter((supplier) => supplier.email_mapped).length;

  return (
    <Panel title="Supplier Master" action={<PanelLink href="/suppliers">View suppliers</PanelLink>} className="min-h-40">
      <div className="font-display text-[30px] font-semibold leading-none text-brand-dark">{total.toLocaleString("en-IN")}</div>
      <div className="mt-1 text-[13px] text-brand-muted">Suppliers</div>
      <div className="mt-auto pt-3">
        <Meter label="Email Mapped" value={mappedSuppliers} max={total} figure={`${mappedSuppliers} of ${total}`} fill="rgb(var(--signal-green))" />
      </div>
    </Panel>
  );
}
