"use client";

import { useMemo, useState } from "react";
import { Search } from "@/components/icons";

import type { WorkloadSignalQty, WorkloadSignalQtyLine } from "@/lib/types";
import { signalChip } from "@/components/reports/WorkloadShared";

/**
 * Workload → By customer → click a signal count: every line behind that count
 * with buyer, supplier, PO and PO / GRN / invoiced / leftover quantities,
 * grouped buyer-wise (with subtotals) and ordered supplier → PO inside each
 * buyer. The server returns rows already sorted customer → buyer → supplier → PO.
 */
const fmt = (v?: number | null) =>
  v == null ? "—" : v.toLocaleString(undefined, { maximumFractionDigits: 3 });

type Group = {
  key: string;
  buyer: string;
  code?: string | null;
  rows: WorkloadSignalQtyLine[];
  po: number;
  grn: number;
  inv: number;
  left: number;
};

function groupByBuyer(rows: WorkloadSignalQtyLine[]): Group[] {
  const out: Group[] = [];
  for (const r of rows) {
    const key = (r.buyer_name || r.buyer_emp_code || "").toUpperCase() || "~";
    let g = out[out.length - 1];
    if (!g || g.key !== key) {
      g = {
        key,
        buyer: r.buyer_name || (r.buyer_emp_code ? `Code ${r.buyer_emp_code}` : "No buyer assigned"),
        code: r.buyer_name ? r.buyer_emp_code : null,
        rows: [], po: 0, grn: 0, inv: 0, left: 0,
      };
      out.push(g);
    }
    g.rows.push(r);
    g.po += r.po_qty ?? 0;
    g.grn += r.grn_qty ?? 0;
    g.inv += r.invoiced_qty ?? 0;
    g.left += r.leftover_qty ?? 0;
  }
  return out;
}

export default function SignalQuantityTable({ data }: { data: WorkloadSignalQty }) {
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const k = q.trim().toLowerCase();
    if (!k) return data.rows;
    return data.rows.filter((r) =>
      [r.buyer_name, r.buyer_emp_code, r.supplier_name, r.supplier_po_no, r.material_name]
        .some((v) => (v || "").toLowerCase().includes(k)),
    );
  }, [data.rows, q]);
  const groups = useMemo(() => groupByBuyer(rows), [rows]);
  const t = data.totals;

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-brand-border px-4 py-3">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold">
            <span className={`badge ${signalChip(data.signal)}`}>{data.signal}</span>
            {data.count} {data.count === 1 ? "line" : "lines"} — quantity details
          </div>
          <p className="mt-0.5 text-xs text-brand-muted">
            Buyer-wise, then supplier and PO. Leftover = PO qty − GRN qty. Invoiced = qty suppliers
            shipped against an invoice in ASNs.
          </p>
        </div>
        <div className="relative">
          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-brand-muted" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Filter buyer / supplier / PO…"
            className="input h-8 w-56 pl-8 text-xs"
          />
        </div>
      </div>
      <div className="report-scroll">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-brand-border bg-subtle/60 text-left text-[10px] uppercase tracking-wider text-brand-muted">
              <th className="px-4 py-2 font-semibold">Customer</th>
              <th className="px-3 py-2 font-semibold">Buyer</th>
              <th className="px-3 py-2 font-semibold">Supplier</th>
              <th className="px-3 py-2 font-semibold">PO No.</th>
              <th className="px-3 py-2 font-semibold">Material</th>
              <th className="px-3 py-2 text-right font-semibold">PO Qty</th>
              <th className="px-3 py-2 text-right font-semibold">GRN Qty</th>
              <th className="px-3 py-2 text-right font-semibold">Leftover Qty</th>
              <th className="px-4 py-2 text-right font-semibold">Invoiced Qty</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-brand-border">
            {groups.map((g) => (
              <BuyerGroup key={g.key} g={g} />
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-brand-muted">
                  {data.rows.length
                    ? "No lines match the filter."
                    : `No ${data.signal} lines${data.customer_name ? " for this customer" : ""}.`}
                </td>
              </tr>
            )}
          </tbody>
          {data.rows.length > 0 && !q.trim() && (
            <tfoot>
              <tr className="border-t-2 border-brand-border bg-subtle/60 font-semibold text-brand-dark">
                <td className="px-4 py-2" colSpan={5}>Total ({data.count} lines)</td>
                <td className="px-3 py-2 text-right">{fmt(t.po_qty)}</td>
                <td className="px-3 py-2 text-right">{fmt(t.grn_qty)}</td>
                <td className="px-3 py-2 text-right text-signal-red">{fmt(t.leftover_qty)}</td>
                <td className="px-4 py-2 text-right">{fmt(t.invoiced_qty)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </section>
  );
}

function BuyerGroup({ g }: { g: Group }) {
  return (
    <>
      <tr className="bg-subtle/40">
        <td colSpan={5} className="px-4 py-1.5 text-[11px] font-semibold text-brand-dark">
          {g.buyer}
          {g.code && <span className="ml-1 font-normal text-brand-muted">· {g.code}</span>}
          <span className="ml-2 font-normal text-brand-muted">
            {g.rows.length} {g.rows.length === 1 ? "line" : "lines"}
          </span>
        </td>
        <td className="px-3 py-1.5 text-right text-[11px] font-semibold">{fmt(g.po)}</td>
        <td className="px-3 py-1.5 text-right text-[11px] font-semibold">{fmt(g.grn)}</td>
        <td className="px-3 py-1.5 text-right text-[11px] font-semibold">{fmt(g.left)}</td>
        <td className="px-4 py-1.5 text-right text-[11px] font-semibold">{fmt(g.inv)}</td>
      </tr>
      {g.rows.map((r, i) => {
        const prev = g.rows[i - 1];
        const sameSupplier = prev && prev.supplier_name === r.supplier_name;
        const samePo = sameSupplier && prev.supplier_po_no === r.supplier_po_no;
        return (
          <tr key={r.procurement_record_id} className="hover:bg-subtle/50">
            <td className="max-w-[180px] truncate px-4 py-2 text-brand-dark" title={r.customer_name || undefined}>
              {r.customer_name || "—"}
            </td>
            <td className="max-w-[160px] truncate px-3 py-2 text-brand-muted" title={r.buyer_name || r.buyer_emp_code || undefined}>
              {r.buyer_name || r.buyer_emp_code || "—"}
            </td>
            <td className="max-w-[180px] truncate px-3 py-2 text-brand-dark" title={r.supplier_name || undefined}>
              {sameSupplier ? <span className="text-brand-muted">〃</span> : r.supplier_name || "—"}
            </td>
            <td className="whitespace-nowrap px-3 py-2 font-medium text-brand-dark">
              {samePo ? <span className="text-brand-muted">〃</span> : r.supplier_po_no}
            </td>
            <td className="max-w-[220px] truncate px-3 py-2 text-brand-dark" title={r.material_name || undefined}>
              {r.material_name || "—"}
            </td>
            <td className="whitespace-nowrap px-3 py-2 text-right text-brand-dark">
              {fmt(r.po_qty)}{r.uom && r.po_qty != null ? <span className="ml-1 text-brand-muted">{r.uom}</span> : null}
            </td>
            <td className="px-3 py-2 text-right text-brand-dark">{fmt(r.grn_qty)}</td>
            <td className={`px-3 py-2 text-right font-semibold ${(r.leftover_qty ?? 0) > 0 ? "text-signal-red" : "text-brand-dark"}`}>
              {fmt(r.leftover_qty)}
            </td>
            <td className="px-4 py-2 text-right text-brand-dark">{fmt(r.invoiced_qty)}</td>
          </tr>
        );
      })}
    </>
  );
}
