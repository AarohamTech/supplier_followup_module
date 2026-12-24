"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Ban, Loader2 } from "@/components/icons";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { PoCancelRequestRow } from "@/lib/types";
import PageHeader from "@/components/layout/PageHeader";
import { ExportButton } from "@/components/reports/WorkloadShared";

const STATUS_TABS = ["", "PENDING", "CANCELLED", "REJECTED"];
const TAB_LABEL: Record<string, string> = { "": "All", PENDING: "Pending", CANCELLED: "Cancelled", REJECTED: "Rejected" };

function fmtDateTime(d?: string | null) {
  if (!d) return "—";
  const dt = new Date(d);
  return isNaN(dt.getTime()) ? "—" : dt.toLocaleString();
}

/** Admin-only register of every PO cancellation request, with reason + export. */
export default function CancelRequestsPage() {
  const { hasRole } = useAuth();
  const isAdmin = hasRole("admin");
  const [rows, setRows] = useState<PoCancelRequestRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [resending, setResending] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!isAdmin) {
      setLoading(false);
      return;
    }
    api
      .poViewCancelRequests()
      .then((r) => setRows(r.items))
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [isAdmin]);

  useEffect(load, [load]);

  async function resendAll() {
    setResending("ALL");
    setNotice(null);
    setError(null);
    try {
      const r = await api.poViewResendUnsentCancelRequests();
      const firstError = r.results.find((x) => !x.raised)?.reason;
      setNotice(
        r.requests === 0
          ? "Nothing to send: every open request has already been received by the ERP."
          : `${r.sent} of ${r.requests} request(s) sent to the ERP.` +
              (r.failed ? ` ${r.failed} not delivered${firstError ? ` (${firstError})` : ""}.` : ""),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setResending(null);
    }
  }

  async function resend(requestId: string) {
    setResending(requestId);
    setNotice(null);
    setError(null);
    try {
      const r = await api.poViewResendCancelRequest(requestId);
      setNotice(
        r.external.raised
          ? `${requestId} sent to the ERP${r.external.erp_request_no ? ` (${r.external.erp_request_no})` : ""}.`
          : `${requestId} not delivered: ${r.external.reason || "unknown error"}.`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setResending(null);
    }
  }

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return rows.filter((r) => {
      if (status && (r.cancellation_status || "").toUpperCase() !== status) return false;
      if (!q) return true;
      return `${r.supplier_po_no ?? ""} ${r.po_short_ref ?? ""} ${r.supplier_name ?? ""} ${r.material_name} ${r.customer_name ?? ""} ${r.cancel_requested_by ?? ""} ${r.cancel_requested_by_name ?? ""} ${r.cancel_request_id ?? ""}`
        .toLowerCase()
        .includes(q);
    });
  }, [rows, status, search]);

  if (!isAdmin) {
    return (
      <div className="page-stack">
        <PageHeader title="Cancel Requests" description="PO cancellation requests." icon={Ban} />
        <div className="card p-4 text-sm text-brand-muted">This page is available to administrators only.</div>
      </div>
    );
  }

  return (
    <div className="page-stack">
      <PageHeader
        title="Cancel Requests"
        description="Every PO cancellation request — who raised it, why, and whether the ERP approved or rejected it."
        icon={Ban}
        tone="red"
        actions={
          <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={resendAll}
            disabled={resending !== null}
            className="btn-outline text-xs inline-flex items-center gap-1 disabled:opacity-50"
            title="Send every pending request the ERP has not received yet"
          >
            {resending === "ALL" ? <Loader2 size={13} className="animate-spin" /> : null}
            Resend all unsent to ERP
          </button>
          <ExportButton
            url={api.poViewCancelRequestsExportUrl()}
            filename={`po-cancel-requests-${new Date().toISOString().slice(0, 10)}.xlsx`}
          />
          </div>
        }
      />

      {error && <div className="card p-3 text-xs text-signal-red">{error}</div>}
      {notice && <div className="card p-3 text-xs text-brand-dark">{notice}</div>}

      <div className="card flex flex-wrap items-center gap-2 p-3">
        <input
          className="border border-brand-border rounded px-3 py-2 text-sm w-full max-w-xs"
          placeholder="Search PO / supplier / material / requester / request ID…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <div className="flex items-center gap-1.5">
          {STATUS_TABS.map((s) => (
            <button
              key={s || "ALL"}
              onClick={() => setStatus(s)}
              className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                status === s
                  ? "border-signal-red bg-red-50 text-signal-red"
                  : "border-brand-border text-brand-muted hover:bg-subtle"
              }`}
            >
              {TAB_LABEL[s]}
            </button>
          ))}
        </div>
        <span className="ml-auto text-xs text-brand-muted">
          {filtered.length} request{filtered.length === 1 ? "" : "s"}
        </span>
      </div>

      {loading ? (
        <div className="card p-6 text-center text-sm text-brand-muted">
          <Loader2 className="inline animate-spin" size={16} /> Loading…
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[1200px] text-xs">
            <thead className="bg-subtle text-left text-[10px] uppercase tracking-wider text-brand-muted">
              <tr>
                <th className="px-3 py-2">PO No</th>
                <th className="px-3 py-2">Supplier</th>
                <th className="px-3 py-2">Material</th>
                <th className="px-3 py-2 text-right">Qty</th>
                <th className="px-3 py-2">Customer</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Requested by</th>
                <th className="px-3 py-2">Requested at</th>
                <th className="px-3 py-2">Reason</th>
                <th className="px-3 py-2">Request ID</th>
                <th className="px-3 py-2">ERP decision</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={11} className="px-4 py-8 text-center text-brand-muted">
                    No cancellation requests{status ? ` with status ${status}` : ""}.
                  </td>
                </tr>
              )}
              {filtered.map((r) => (
                <tr key={r.procurement_record_id} className={`hover:bg-subtle/50 ${r.closed ? "opacity-60" : ""}`}>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <span className="font-medium text-brand-dark">{r.po_short_ref || r.supplier_po_no || "—"}</span>
                    {r.po_short_ref && <div className="text-[10px] text-brand-muted">#{r.supplier_po_no}</div>}
                  </td>
                  <td className="max-w-[170px] px-3 py-2">
                    <div className="truncate" title={r.supplier_name || undefined}>{r.supplier_name || "—"}</div>
                  </td>
                  <td className="max-w-[220px] px-3 py-2">
                    <div className="truncate text-brand-dark" title={r.material_name}>{r.material_name}</div>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {r.qty != null ? `${r.qty.toLocaleString()}${r.uom ? ` ${r.uom}` : ""}` : "—"}
                  </td>
                  <td className="max-w-[170px] px-3 py-2">
                    <div className="truncate" title={r.customer_name || undefined}>{r.customer_name || "—"}</div>
                  </td>
                  <td className="px-3 py-2">
                    {(r.cancellation_status || "").toUpperCase() === "CANCELLED" ? (
                      <span className="inline-flex rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-signal-red ring-1 ring-inset ring-red-100">Cancelled</span>
                    ) : (r.cancellation_status || "").toUpperCase() === "REJECTED" ? (
                      <span className="inline-flex rounded-full bg-subtle px-2 py-0.5 text-[10px] font-semibold uppercase text-brand-muted ring-1 ring-inset ring-gray-200">Rejected</span>
                    ) : (
                      <span className="inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-amber-700 ring-1 ring-inset ring-amber-100">Pending</span>
                    )}
                  </td>
                  <td className="max-w-[180px] px-3 py-2">
                    <div className="truncate font-medium text-brand-dark" title={r.cancel_requested_by_name || undefined}>
                      {r.cancel_requested_by_name || r.cancel_requested_by || "—"}
                    </div>
                    {r.cancel_requested_by_name && r.cancel_requested_by && (
                      <div className="text-[10px] text-brand-muted">{r.cancel_requested_by}</div>
                    )}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">{fmtDateTime(r.cancel_requested_at)}</td>
                  <td className="max-w-[240px] px-3 py-2">
                    <div className="truncate" title={r.cancel_remark || undefined}>{r.cancel_remark || "—"}</div>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <div className="font-mono">{r.cancel_request_id || "—"}</div>
                    {r.cancel_request_id && (r.cancellation_status || "").toUpperCase() === "PENDING" && (
                      <button
                        type="button"
                        disabled={resending === r.cancel_request_id}
                        onClick={() => resend(r.cancel_request_id as string)}
                        className="mt-0.5 text-[11px] font-medium text-signal-red hover:underline disabled:opacity-50"
                        title="Send this request to the ERP again"
                      >
                        {resending === r.cancel_request_id ? "Resending…" : "Resend to ERP"}
                      </button>
                    )}
                  </td>
                  <td className="max-w-[220px] px-3 py-2">
                    {r.cancel_decided_at ? (
                      <>
                        <div className="truncate" title={r.cancel_decision_remark || undefined}>{r.cancel_decision_remark || "—"}</div>
                        <div className="text-[10px] text-brand-muted">
                          {r.cancel_decided_by || "ERP"} · {fmtDateTime(r.cancel_decided_at)}
                        </div>
                      </>
                    ) : (
                      <span className="text-brand-muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
