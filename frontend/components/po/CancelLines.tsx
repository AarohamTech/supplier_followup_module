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

/** Lines that may go in a cancel request (mirrors the backend check). A line
 *  whose PO is NOT GENERATED is cancelled too: the ERP finds it as an INDENT
 *  line (backend po_line_keys.py). */
export function canCancel(r: OrderLine, status: string): boolean {
  if (r.closed) return false;
  return status !== "PENDING" && status !== "CANCELLED";
}

/**
 * Unsent cancel reasons, kept for this browser tab so a popup closed by mistake
 * (a click outside it, or Back) loses nothing: reopening Cancel on the same
 * line(s) or PO brings the typed reason back. Cleared once the request is sent.
 */
const DRAFT_PREFIX = "hc.cancelDraft:";

export function loadCancelDraft(key: string): string {
  try {
    return sessionStorage.getItem(DRAFT_PREFIX + key) || "";
  } catch {
    return "";
  }
}

export function saveCancelDraft(key: string, remark: string): void {
  try {
    if (remark.trim()) sessionStorage.setItem(DRAFT_PREFIX + key, remark);
    else sessionStorage.removeItem(DRAFT_PREFIX + key);
  } catch {
    /* storage unavailable: nothing to keep */
  }
}

/** Shown inside a cancel popup after a click outside it: stay, or keep the
 *  typed reason as a draft and go back. Nothing is sent either way. */
export function LeaveCancelPrompt({ onStay, onLeave }: { onStay: () => void; onLeave: () => void }) {
  const { t } = useT();
  return (
    <div role="alertdialog" className="mx-5 mb-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
      <p className="font-semibold">{t("This cancel request is not sent yet.")}</p>
      <p className="mt-0.5">{t("Save what you typed and go back? It comes back when you click Cancel on this line again.")}</p>
      <div className="mt-2 flex justify-end gap-2">
        <button type="button" onClick={onStay} className="btn-outline text-xs">{t("Stay here")}</button>
        <button type="button" onClick={onLeave} className="rounded-md bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90">
          {t("Save & go back")}
        </button>
      </div>
    </div>
  );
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
  const draftKey = "lines:" + lines.map((l) => l.procurement_record_id).sort((a, b) => a - b).join(",");
  const [remark, setRemark] = useState(() => loadCancelDraft(draftKey));
  const [confirmLeave, setConfirmLeave] = useState(false);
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
      saveCancelDraft(draftKey, "");
      setResult(res);
      onDone(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // Back keeps the typed reason as a draft. A click outside the popup never
  // closes it straight away: it asks first (nothing is sent either way).
  const back = () => {
    if (busy) return;
    if (!result) saveCancelDraft(draftKey, remark);
    onClose();
  };
  const outsideClick = () => {
    if (busy) return;
    if (result) onClose();
    else setConfirmLeave(true);
  };

  return (
    <div className="modal-overlay fixed inset-0 z-50 bg-black/40 grid place-items-center p-4" onClick={outsideClick}>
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

        {confirmLeave && !result && (
          <LeaveCancelPrompt onStay={() => setConfirmLeave(false)} onLeave={back} />
        )}

        <div className="border-t border-brand-border px-5 py-3 flex items-center justify-end gap-2">
          {result ? (
            <button type="button" onClick={onClose} className="btn-outline text-xs">{t("Close")}</button>
          ) : (
            <>
              <button type="button" disabled={busy} onClick={back} className="btn-outline text-xs">{t("Back")}</button>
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
