"use client";
import { useT } from "@/lib/i18n";
import { Panel, SegmentedBar } from "./viz";

/** Signal split shown as one segmented bar (≤ 4 parts) plus a legend with counts.
 * Used by the staff/employee dashboards (via StatusDonut, from the store) and the
 * supplier dashboard (counts derived from its PO list). The name is kept for
 * existing imports. */
export default function SignalDonut({
  green,
  yellow,
  red,
  black,
  title = "Signal Distribution",
  onSliceClick,
}: {
  green: number;
  yellow: number;
  red: number;
  black: number;
  title?: string;
  // Optional drill-down: called with the uppercase signal ("GREEN"|"YELLOW"|
  // "RED"|"BLACK") when a segment or legend row is clicked.
  onSliceClick?: (signal: string) => void;
}) {
  const { t } = useT();
  const parts = [
    { key: "GREEN", signal: "GREEN", label: t("Green"), value: green },
    { key: "YELLOW", signal: "YELLOW", label: t("Yellow"), value: yellow },
    { key: "RED", signal: "RED", label: t("Red"), value: red },
    { key: "BLACK", signal: "BLACK", label: t("Black"), value: black },
  ];
  const total = green + yellow + red + black;
  return (
    <Panel title={t(title)} action={<span className="tabular text-[13px] text-brand-muted">{total.toLocaleString("en-IN")}</span>}>
      <SegmentedBar parts={parts} onPick={onSliceClick} ariaLabel={t(title)} />
    </Panel>
  );
}
