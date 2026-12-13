"use client";

import { useState } from "react";
import { Ban, Loader2 } from "@/components/icons";

import type { CancelRequestResult, OrderLine } from "@/lib/types";
import { useT } from "@/lib/i18n";

/**
 * Material-line cancellation for the Orders pages: the status cell, the
 * "N selected" bar and the dialog that sends ONE ERP request for any set of
 * lines across POs. The ERP later approves (line → Cancelled) or rejects
 * (line → Cancel rejected, with its reason) each line.
 */

export type CancelStatus = "" | "PENDING" | "CANCELLED" | "REJECTED";

/** Lines that may go in a cancel request (mirrors the backend check). */
export function canCancel(r: OrderLine, status: string): boolean {
  if (r.closed) return false;
  if ((r.po_status || "").trim().toUpperCase() === "NOT GENERATED") return false;
  return status !== "PENDING" && status !== "CANCELLED";
}

const BADGE = "inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ring-1 ring-inset";

export function CancelStatusCell({
  line,
  status,
  onCancel,
}: {
  line: OrderLine;
  status: string;
  onCancel: () => void;
}) {
  const { t } = useT();
  if (status === "CANCELLED") {
    return <span className={`${BADGE} bg-red-50 text-signal-red ring-red-100`}>{t("Cancelled")}</span>;
  }
  if (status === "PENDING") {
    return (
      <span className={`${BADGE} bg-amber-50 text-amber-700 ring-amber-100`} title={line.cancel_request_id || undefined}>
        {t("Pending cancellation")}
      </span>
    );
  }
  if (!canCancel(line, status)) return <span className="text-brand-muted">—</span>;
  return (
    <div className="flex items-center justify-end gap-1.5">
      {status === "REJECTED" && (
        <span
          className={`${BADGE} bg-subtle text-brand-muted ring-gray-200`}
          title={line.cancel_decision_remark ? `${t("ERP rejected")}: ${line.cancel_decision_remark}` : undefined}
        >
          {t("Cancel rejected")}
        </span>
      )}
      <button
        type="button"
        onClick={onCancel}
        className="inline-flex items-center gap-1 rounded-md border border-brand-border px-2 py-1 text-[11px] font-medium text-signal-red hover:bg-red-50"
      >
        <Ban size={12} /> {t("Cancel")}
      </button>
    </div>
  );
}

export function CancelSelectionBar({
  lines,
  onClear,
  onCancel,
}: {
  lines: OrderLine[];
  onClear: () => void;
  onCancel: () => void;
}) {
  const { t } = useT();
  if (lines.length === 0) return null;
  const pos = new Set(lines.map((l) => `${l.supplier_po_no}|${(l.supplier_name || "").toUpperCase()}`)).size;
  return (
    <div className="card sticky top-2 z-30 flex flex-wrap items-center gap-3 border-signal-red/30 bg-red-50/60 p-3 text-sm">
      <span className="font-semibold text-brand-dark">
        {t("{n} line(s) selected across {p} PO(s)", { n: lines.length, p: pos })}
      </span>
      <button type="button" onClick={onClear} className="btn-outline text-xs">{t("Clear")}</button>
      <button
        type="button"
        onClick={onCancel}
        className="ml-auto inline-flex items-center gap-1 rounded-md bg-signal-red px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
      >
        <Ban size={13} /> {t("Request cancellation")}
      </button>
    </div>
  );
}

export function CancelRequestDialog({
  lines,
  submit,
  onClose,
  onDone,
}: {
  lines: OrderLine[];
  submit: (lineIds: number[], remark: string) => Promise<CancelRequestResult>;
  onClose: () => void;
  onDone: (result: CancelRequestResult) => void;
}) {
  const { t } = useT();
  const [remark, setRemark] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CancelRequestResult | null>(null);

  async function send() {
    if (!remark.trim()) {
      setError(t("Enter the reason for cancellation."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await submit(lines.map((l) => l.procurement_record_id), remark.trim());
      setResult(res);
      onDone(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const close = () => !busy && onClose();

  return (
    <div className="modal-overlay fixed inset-0 z-50 bg-black/40 grid place-items-center p-4" onClick={close}>
      <div className="modal-panel bg-card rounded-lg shadow-xl w-full max-w-lg" onClick={(e) => e.stopPropagation()} role="dialog" aria-modal="true">
        <div className="border-b border-brand-border px-5 py-3 font-semibold text-sm">
          {result ? t("Cancellation requested") : t("Request cancellation")}
        </div>

        {result ? (
          <div className="px-5 py-4 space-y-2 text-sm">
            <p>
              {t("Request")} <span className="font-mono font-semibold">{result.request_id}</span>:{" "}
              {t("{n} line(s) marked Pending cancellation.", { n: result.records_updated })}
            </p>
            {result.external.raised ? (
              <p className="text-xs text-emerald-700">
                {t("Sent to the ERP")}
                {result.external.erp_request_no ? ` (${result.external.erp_request_no})` : ""}.{" "}
                {t("The lines are cancelled only when the ERP approves.")}
              </p>
            ) : (
              <p className="text-xs text-amber-700">
                {t("Not delivered to the ERP")}: {result.external.reason || t("unknown error")}.{" "}
                {t("The lines stay pending; an admin can resend it from Cancel Requests.")}
              </p>
            )}
          </div>
        ) : (
          <div className="px-5 py-4 space-y-3 text-sm">
            <div className="max-h-48 overflow-y-auto rounded-md border border-brand-border">
              <table className="w-full text-xs">
                <tbody className="divide-y divide-brand-border">
                  {lines.map((l) => (
                    <tr key={l.procurement_record_id}>
                      <td className="px-2 py-1.5 whitespace-nowrap font-medium">{l.po_short_ref || l.supplier_po_no}</td>
                      <td className="px-2 py-1.5 max-w-[140px] truncate" title={l.supplier_name || undefined}>{l.supplier_name || "—"}</td>
                      <td className="px-2 py-1.5 max-w-[200px] truncate" title={l.material_name}>{l.material_name}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-brand-muted">
              {t("These lines are sent to the ERP in one request and stay Pending cancellation until the ERP approves or rejects them.")}
            </p>
            <label className="block text-sm">
              <span className="text-xs text-brand-muted">{t("Remark (reason — sent to the ERP)")}</span>
              <textarea
                className="mt-1 w-full rounded-md border border-brand-border px-3 py-2 text-sm outline-none focus:border-signal-red"
                rows={3}
                maxLength={500}
                value={remark}
                onChange={(e) => setRemark(e.target.value)}
                placeholder={t("e.g. Material no longer required / duplicate order")}
              />
            </label>
            {error && <p className="text-xs text-signal-red">{error}</p>}
          </div>
        )}

        <div className="border-t border-brand-border px-5 py-3 flex items-center justify-end gap-2">
          {result ? (
            <button type="button" onClick={onClose} className="btn-outline text-xs">{t("Close")}</button>
          ) : (
            <>
              <button type="button" disabled={busy} onClick={close} className="btn-outline text-xs">{t("Back")}</button>
              <button
                type="button"
                disabled={busy}
                onClick={send}
                className="inline-flex items-center gap-1 rounded-md bg-signal-red px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-60"
              >
                {busy ? <Loader2 size={13} className="animate-spin" /> : <Ban size={13} />}
                {busy ? t("Requesting…") : t("Send cancel request ({n})", { n: lines.length })}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
