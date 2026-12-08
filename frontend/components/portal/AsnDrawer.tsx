"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, RefreshCw, Send, X } from "@/components/icons";

import { api } from "@/lib/api";
import { ADVANCE_STAGES, stageMeta } from "@/lib/asn";
import { fmtDate } from "@/lib/format";
import { useErrorText, useT } from "@/lib/i18n";
import type { Asn } from "@/lib/types";
import ShipmentMap from "./ShipmentMap";

export default function AsnDrawer({
  asn,
  onClose,
  onUpdated,
  staff = false,
  mode,
  poLabel,
}: {
  asn: Asn;
  onClose: () => void;
  onUpdated: (asn: Asn) => void;
  /** Maps the PO counter to the number shown (supplier portal: the vendor ref). */
  poLabel?: (supplierPoNo: string) => string;
  // staff=true → drive the internal /api/asns endpoints instead of the portal ones.
  staff?: boolean;
  // "eportal" → employee read-only view (own-PO scope): live tracking refresh
  // works, but no add-event / submit actions.
  mode?: "staff" | "portal" | "eportal";
}) {
  const { t, lang } = useT();
  const errorText = useErrorText();
  const m = mode ?? (staff ? "staff" : "portal");
  const readOnly = m === "eportal";
  const addEvent = m === "staff" ? api.addAsnEvent : api.addPortalAsnEvent;
  const updateAsn = m === "staff" ? api.updateAsn : api.updatePortalAsn;
  const refreshTracking =
    m === "staff"
      ? api.refreshAsnTracking
      : m === "eportal"
        ? api.eportalRefreshAsnTracking
        : api.refreshPortalAsnTracking;
  const meta = stageMeta(asn.status);
  const [stage, setStage] = useState<string>("");
  const [location, setLocation] = useState("");
  const [note, setNote] = useState("");
  const [alert, setAlert] = useState(false);
  const [alertReason, setAlertReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isClosed = asn.status === "DELIVERED" || asn.status === "CANCELLED";
  // A shipment auto-tracks only when it carries a real courier + tracking number.
  const trackable = Boolean(asn.courier_code && asn.tracking_no) && !isClosed && asn.status !== "DRAFT";

  // On open, pull fresh courier checkpoints for trackable shipments. The backend
  // is fail-safe (no courier API / unreachable → ASN returned unchanged).
  useEffect(() => {
    if (!trackable) return;
    let cancelled = false;
    setRefreshing(true);
    refreshTracking(asn.id)
      .then((updated) => {
        if (!cancelled) onUpdated(updated);
      })
      .catch(() => {
        /* live tracking is best-effort; keep showing existing timeline */
      })
      .finally(() => {
        if (!cancelled) setRefreshing(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asn.id]);

  const advance = async () => {
    if (!stage) {
      setError(t("Choose a stage."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await addEvent(asn.id, {
        stage,
        location: location || null,
        note: note || null,
        alert,
        alert_reason: alert ? alertReason || "Delayed" : null,
      });
      onUpdated(updated);
      setStage("");
      setLocation("");
      setNote("");
      setAlert(false);
      setAlertReason("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const submitDraft = async () => {
    setBusy(true);
    setError(null);
    try {
      const updated = await updateAsn(asn.id, { submit: true });
      onUpdated(updated);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-overlay fixed inset-0 z-50 grid place-items-center bg-black/40 p-4" onClick={onClose}>
      <div
        className="modal-panel flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl bg-card shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-brand-border bg-card px-5 py-3">
          <div>
            <div className="font-semibold text-brand-dark">{asn.asn_no}</div>
            <div className="text-xs text-brand-muted">PO {poLabel ? poLabel(asn.supplier_po_no) : asn.supplier_po_no}</div>
          </div>
          <div className="flex items-center gap-2">
            <span className={"badge " + meta.badge}>{t(asn.status_label || meta.label)}</span>
            <button className="rounded p-1 hover:bg-subtle" onClick={onClose} aria-label={t("Close ASN details")}><X size={18} /></button>
          </div>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5">
          {error && <div className="rounded-md bg-red-50 px-3 py-2 text-xs text-signal-red">{errorText(error)}</div>}

          {asn.alert && (
            <div className="flex items-start gap-2 rounded-md bg-red-50 px-3 py-2 text-xs text-signal-red">
              <AlertTriangle size={14} className="mt-0.5 shrink-0" />
              <span>{asn.alert_reason || t("Shipment flagged as delayed / needs attention.")}</span>
            </div>
          )}

          {/* Progress */}
          <div>
            <div className="mb-1 flex items-center justify-between text-xs">
              <span className="font-medium text-brand-dark">{t(meta.label)}</span>
              <span className="text-brand-muted">{asn.progress_percent}%</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-subtle">
              <div className={"h-full rounded-full " + meta.bar} style={{ width: `${asn.progress_percent}%` }} />
            </div>
          </div>

          {/* Details */}
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <Detail label={t("Carrier")} value={asn.carrier_name} />
            <Detail label={t("Tracking")} value={asn.tracking_no} />
            <Detail label={t("Mode")} value={asn.transport_mode} />
            <Detail label={t("Route")} value={asn.origin || asn.destination ? `${asn.origin || "—"} → ${asn.destination || "—"}` : null} />
            <Detail label={t("Dispatch")} value={fmtDate(asn.dispatch_date, lang)} />
            <Detail label="ETA" value={fmtDate(asn.eta, lang)} />
          </dl>

          {/* Items */}
          {asn.items.length > 0 && (
            <div>
              <div className="mb-1 text-[10px] uppercase tracking-wider text-brand-muted font-semibold">{t("Shipped Items")}</div>
              <div className="rounded-md border border-brand-border divide-y divide-brand-border">
                {asn.items.map((it) => (
                  <div key={it.id} className="px-3 py-2 text-sm">
                    <div className="truncate font-medium text-brand-dark">{it.material_name}</div>
                    <div className="mt-0.5 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-brand-muted">
                      <span>PO: {it.po_qty ?? "—"} {it.uom || ""}</span>
                      <span>{t("Shipped:")} <span className="font-medium text-brand-dark">{it.qty_shipped ?? "—"} {it.uom || ""}</span></span>
                      {it.invoice_no && <span>{t("Invoice: {no}", { no: it.invoice_no })}</span>}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Shipment map (geocoded checkpoints) */}
          <div>
            <div className="mb-2 text-[10px] uppercase tracking-wider text-brand-muted font-semibold">{t("Shipment Map")}</div>
            <ShipmentMap events={asn.events} />
          </div>

          {/* Timeline */}
          <div>
            <div className="mb-2 flex items-center justify-between">
              <span className="text-[10px] uppercase tracking-wider text-brand-muted font-semibold">{t("Tracking Timeline")}</span>
              {trackable && (
                <span className="flex items-center gap-1 text-[10px] text-brand-muted">
                  <RefreshCw size={11} className={refreshing ? "animate-spin" : ""} />
                  {refreshing ? t("Checking carrier…") : t("Live courier tracking")}
                </span>
              )}
            </div>
            {asn.events.length === 0 ? (
              <div className="text-xs text-brand-muted">{t("No tracking updates yet.")}</div>
            ) : (
              <ol className="relative ml-2 border-l border-brand-border">
                {[...asn.events].reverse().map((ev) => (
                  <li key={ev.id} className="mb-4 ml-4">
                    <span className="absolute -left-1.5 mt-1 h-3 w-3 rounded-full bg-signal-red" />
                    <div className="text-sm font-medium text-brand-dark">{t(ev.status_label || ev.stage)}</div>
                    <div className="text-xs text-brand-muted">
                      {fmtDate(ev.occurred_at, lang)}{ev.location ? ` · ${ev.location}` : ""}
                    </div>
                    {ev.note && <div className="text-xs text-brand-dark/80">{ev.note}</div>}
                  </li>
                ))}
              </ol>
            )}
          </div>

          {/* Actions */}
          {!readOnly && asn.status === "DRAFT" && (
            <button className="btn-primary w-full" disabled={busy} onClick={submitDraft}>
              <Send size={14} /> {t("Submit ASN")}
            </button>
          )}

          {!readOnly && !isClosed && asn.status !== "DRAFT" && (
            <div className="rounded-lg border border-brand-border p-3 space-y-3">
              <div className="text-[10px] uppercase tracking-wider text-brand-muted font-semibold">{t("Add tracking update")}</div>
              <select className="input" value={stage} onChange={(e) => setStage(e.target.value)}>
                <option value="">{t("Select stage…")}</option>
                {ADVANCE_STAGES.map((s) => (
                  <option key={s} value={s}>{t(stageMeta(s).label)}</option>
                ))}
              </select>
              <input className="input" placeholder={t("Location (optional)")} value={location} onChange={(e) => setLocation(e.target.value)} />
              <input className="input" placeholder={t("Note (optional)")} value={note} onChange={(e) => setNote(e.target.value)} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={alert} onChange={(e) => setAlert(e.target.checked)} />
                {t("Flag as delayed / needs attention")}
              </label>
              {alert && (
                <input className="input" placeholder={t("Reason (e.g. Documentation Missing)")} value={alertReason} onChange={(e) => setAlertReason(e.target.value)} />
              )}
              <button className="btn-primary w-full" disabled={busy} onClick={advance}>
                {busy ? t("Saving…") : t("Add update")}
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Detail({ label, value }: { label: string; value?: string | null }) {
  return (
    <div>
      <dt className="text-[10px] uppercase tracking-wider text-brand-muted font-semibold">{label}</dt>
      <dd className="text-sm text-brand-dark">{value || "—"}</dd>
    </div>
  );
}
