"use client";

// Committed dispatch dates on the public PO acknowledgement page (no login).
// The signed token in the URL limits it to that supplier's own PO. Same rules
// as the supplier portal: each date goes to the buyer for approval, an approved
// date is fixed, and changing it needs a reason.

import { useEffect, useState } from "react";
import { CalendarCheck, Clock, Loader2, Lock, Save } from "@/components/icons";

import { publicPoAckCommit, publicPoAckMaterials } from "@/lib/api";
import { fmtDate, fmtNum } from "@/lib/format";
import { useErrorText, useT } from "@/lib/i18n";
import type { PortalPoMaterial } from "@/lib/types";

type Draft = { date: string; remark: string };

const isoDay = (s?: string | null) => (s ? s.slice(0, 10) : "");

export default function PublicCommitDates({ token }: { token: string }) {
  const { t, lang } = useT();
  const errorText = useErrorText();
  const [materials, setMaterials] = useState<PortalPoMaterial[] | null>(null);
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [changing, setChanging] = useState<Record<number, boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    publicPoAckMaterials(token)
      .then(setMaterials)
      .catch((e: Error) => setError(e.message));
  }, [token]);

  // Seed the inputs whenever the lines (re)load.
  useEffect(() => {
    const d: Record<number, Draft> = {};
    for (const m of materials ?? []) {
      d[m.procurement_record_id] = {
        date: isoDay(m.pending_date || m.commitment_date),
        remark: m.frozen ? "" : m.commitment_remark || "",
      };
    }
    setDrafts(d);
    setChanging({});
  }, [materials]);

  const editable = (m: PortalPoMaterial) =>
    m.approval_state !== "PENDING" && (!m.frozen || !!changing[m.procurement_record_id]);
  const setDraft = (id: number, patch: Partial<Draft>) =>
    setDrafts((prev) => ({ ...prev, [id]: { ...prev[id], ...patch } }));

  const send = async () => {
    if (!materials) return;
    setError(null);
    setSaved(null);
    const missingReason = materials.find(
      (m) => m.frozen && changing[m.procurement_record_id] && !drafts[m.procurement_record_id]?.remark?.trim(),
    );
    if (missingReason) {
      setError(t("Give a reason for changing the approved date of {m}.", { m: missingReason.material_name }));
      return;
    }
    const items = materials
      .filter((m) => editable(m) && drafts[m.procurement_record_id]?.date)
      .map((m) => {
        const d = drafts[m.procurement_record_id];
        return {
          procurement_record_id: m.procurement_record_id,
          commitment_date: d.date,
          supplier_status: "CONFIRMED",
          supplier_remark: d.remark.trim() || null,
        };
      });
    if (items.length === 0) {
      setError(t("Enter a committed dispatch date for at least one material."));
      return;
    }
    setSaving(true);
    try {
      setMaterials(await publicPoAckCommit(token, items));
      setSaved(t("Sent for approval. Your buyer will confirm the dates; approved dates are then fixed."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const anyEditable = (materials ?? []).some(editable);

  return (
    <section id="dates" className="mt-6 border-t border-brand-border pt-5">
      <div className="flex items-center gap-2">
        <CalendarCheck size={18} className="text-brand-red" />
        <h2 className="text-sm font-semibold text-brand-dark">{t("Committed dispatch dates")}</h2>
      </div>
      <p className="mt-1 text-xs text-brand-muted">
        {t("Enter the date you will dispatch each material. Your buyer approves each date; an approved date is then fixed.")}
      </p>

      {materials === null && !error && (
        <div className="mt-4 flex items-center gap-2 text-sm text-brand-muted" role="status">
          <Loader2 size={16} className="animate-spin" /> {t("Loading…")}
        </div>
      )}
      {materials && materials.length === 0 && (
        <p className="mt-4 text-sm text-brand-muted">{t("No open materials on this order.")}</p>
      )}

      <div className="mt-3 space-y-3">
        {(materials ?? []).map((m) => {
          const id = m.procurement_record_id;
          const d = drafts[id] || { date: "", remark: "" };
          const isChanging = !!m.frozen && !!changing[id];
          return (
            <div key={id} className="rounded-xl border border-brand-border p-3">
              <div className="text-sm font-medium text-brand-dark">{m.material_name}</div>
              <div className="mt-0.5 text-xs text-brand-muted">
                {t("Pending qty")}: {fmtNum(m.pending_qty ?? m.ordered_qty ?? m.qty)} {m.uom || ""}
                {m.shipment_date ? ` · ${t("Due")}: ${fmtDate(m.shipment_date, lang)}` : ""}
              </div>

              <div className="mt-2">
                {m.approval_state === "PENDING" ? (
                  <div className="text-sm">
                    <div className="flex items-center gap-1.5 font-semibold text-brand-dark">
                      <Clock size={13} className="text-amber-600" /> {fmtDate(m.pending_date, lang)}
                    </div>
                    <div className="text-xs text-amber-700">{t("Waiting for approval")}</div>
                  </div>
                ) : m.frozen && !isChanging ? (
                  <div className="flex flex-wrap items-center gap-3 text-sm">
                    <span className="flex items-center gap-1.5 font-semibold text-brand-dark">
                      <Lock size={13} className="text-signal-green" /> {fmtDate(m.commitment_date, lang)}
                    </span>
                    <span className="text-xs text-signal-green">{t("Approved")}</span>
                    <button
                      type="button"
                      onClick={() => setChanging((c) => ({ ...c, [id]: true }))}
                      className="text-xs font-semibold text-signal-red hover:underline"
                    >
                      {t("Request change")}
                    </button>
                  </div>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-[10rem_1fr]">
                    <input
                      type="date"
                      aria-label={t("Committed dispatch date")}
                      className="input py-1.5"
                      value={d.date}
                      onChange={(e) => setDraft(id, { date: e.target.value })}
                    />
                    <input
                      type="text"
                      className={`input py-1.5 ${isChanging && !d.remark.trim() ? "border-signal-red/60" : ""}`}
                      placeholder={isChanging ? t("Reason for change (required)") : t("Optional note")}
                      value={d.remark}
                      onChange={(e) => setDraft(id, { remark: e.target.value })}
                    />
                    {isChanging && (
                      <button
                        type="button"
                        onClick={() => {
                          setChanging((c) => ({ ...c, [id]: false }));
                          setDraft(id, { date: isoDay(m.commitment_date), remark: "" });
                        }}
                        className="w-fit text-xs font-medium text-brand-muted hover:text-brand-dark"
                      >
                        {t("Keep approved date")}
                      </button>
                    )}
                    {m.approval_state === "REJECTED" && m.last_rejection_reason && (
                      <div className="text-xs text-signal-red sm:col-span-2">
                        {t("Rejected")}: {m.last_rejection_reason}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {error && (
        <p className="mt-3 text-sm text-signal-red" role="alert">{errorText(error)}</p>
      )}
      {saved && (
        <p className="mt-3 text-sm text-emerald-700" role="status">{saved}</p>
      )}

      {materials && materials.length > 0 && (
        <button
          type="button"
          onClick={send}
          disabled={saving || !anyEditable}
          className="btn-primary mt-4"
        >
          {saving ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />}
          {saving ? t("Sending…") : t("Send for approval")}
        </button>
      )}
    </section>
  );
}
