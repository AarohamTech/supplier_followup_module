"use client";
import { Panel, RankedBars } from "./viz";

export interface SupplierSlice {
  name: string;
  value: number;
}

/** Supplier split as ranked bars, largest first ({name,value} slices: top-N +
 * "Others", computed server-side). Optional onSliceClick lets a caller drill the
 * PO table into that supplier. The name is kept for existing imports. */
export default function SupplierDonut({
  data,
  title = "Supplier Distribution",
  onSliceClick,
}: {
  data: SupplierSlice[];
  title?: string;
  onSliceClick?: (name: string) => void;
}) {
  const total = data.reduce((a, b) => a + b.value, 0);
  const rows = [...data]
    .sort((a, b) => (a.name === "Others" ? 1 : b.name === "Others" ? -1 : b.value - a.value))
    .map((d) => ({ name: d.name, value: d.value, muted: d.name === "Others" }));

  return (
    <Panel title={title} action={total ? <span className="tabular text-[13px] text-brand-muted">{total.toLocaleString("en-IN")}</span> : undefined}>
      {total === 0 ? (
        <div className="py-8 text-center text-sm text-brand-muted">No supplier data for the current view.</div>
      ) : (
        <div className="max-h-56 overflow-y-auto pr-1">
          <RankedBars rows={rows} onPick={onSliceClick} />
        </div>
      )}
    </Panel>
  );
}
