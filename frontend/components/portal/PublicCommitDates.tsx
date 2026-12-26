"use client";

// Committed dispatch dates on the public PO acknowledgement page (no login).
// The signed token in the URL limits it to that supplier's own PO. Same rules
// as the supplier portal: each date goes to the buyer for approval, an approved
// date is fixed, and changing it needs a reason.

import { useEffect, useState } from "react";
import { CalendarCheck, CheckCircle2, Clock, Loader2, Lock, Save } from "@/components/icons";

import { publicPoAckAcceptDate, publicPoAckCommit, publicPoAckMaterials } from "@/lib/api";
import { fmtDate, fmtNum } from "@/lib/format";
import { useErrorText, useT } from "@/lib/i18n";
import type { PortalPoMaterial } from "@/lib/types";

type Draft = { date: string; remark: string };

const isoDay = (s?: string | null) => (s ? s.slice(0, 10) : "");

export default function PublicCommitDates({ token, acknowledged }: { token: string; acknowledged: boolean }) {
  const { t, lang } = useT();
  const errorText = useErrorText();
  const [materials, setMaterials] = useState<PortalPoMaterial[] | null>(null);
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [changing, setChanging] = useState<Record<number, boolean>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  // Rejected with a "date we need": the supplier answers Yes / No.
  // confirming = the line whose Yes is waiting for one more click (mail link
  // scanners open links too, so opening "?answer=yes" alone must not accept);
  // declining = lines where the supplier said No and now gives their own date.
  const [confirming, setConfirming] = useState<number | null>(null);
  const [declining, setDeclining] = useState<Record<number, boolean>>({});
  const [accepting, setAccepting] = useState(false);

  // From the email buttons: ?answer=yes|no&line=<id>
  useEffect(() => {
    if (typeof window === "undefined") return;
    const q = new URLSearchParams(window.location.search);
    const line = Number(q.get("line"));
    if (!line) return;
    if (q.get("answer") === "yes") setConfirming(line);
    if (q.get("answer") === "no") setDeclining((d) => ({ ...d, [line]: true }));
  }, []);

  const acceptDate = async (id: number) => {
    setAccepting(true);
    setError(null);
    setSaved(null);
    try {
      setMaterials(await publicPoAckAcceptDate(token, id));
      setConfirming(null);
      setSaved(t("Thank you — the date is confirmed and fixed. Your buyer has been told."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setAccepting(false);
    }
  };

  useEffect(() => {
    if (!acknowledged) return; // the table opens once the PO is acknowledged
    publicPoAckMaterials(token)
      .then(setMaterials)
      .catch((e: Error) => setError(e.message));
  }, [token, acknowledged]);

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

  // A line with a date asked by the buyer is only editable after answering No.
  const asked = (m: PortalPoMaterial) => m.approval_state === "REJECTED" && !!m.asked_date;
  const editable = (m: PortalPoMaterial) =>
    m.approval_state !== "PENDING" &&
    (!m.frozen || !!changing[m.procurement_record_id]) &&
    (!asked(m) || !!declining[m.procurement_record_id]);
  const setDraft = (id: number, patch: Partial<Draft>) =>
    setDrafts((prev) => ({ ...prev, [id]: { ...prev[id], ...patch } }));

  const send = async () => {
    if (!materials) return;
    setError(null);
    setSaved(null);
    const missingReason = materials.find(
      (m) =>
        ((m.frozen && changing[m.procurement_record_id]) || (asked(m) && declining[m.procurement_record_id])) &&
        !drafts[m.procurement_record_id]?.remark?.trim(),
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

  if (!acknowledged) {
    return (
      <section id="dates" className="mt-6 border-t border-brand-border pt-5">
        <div className="flex items-center gap-2">
          <CalendarCheck size={18} className="text-brand-muted" />
          <h2 className="text-sm font-semibold text-brand-dark">{t("Committed dispatch dates")}</h2>
        </div>
        <p className="mt-1 text-sm text-brand-muted">
          {t("Acknowledge the PO above first. Then the material list opens here to enter committed dispatch dates.")}
        </p>
      </section>
    );
  }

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

      {materials && materials.length > 0 && (
        <div className="mt-3 overflow-x-auto rounded-xl border border-brand-border">
          <table className="w-full min-w-[980px] text-sm">
            <thead className="bg-subtle">
              <tr>
                {["Sr", "CRM No", "Material", "Ordered", "Pending", "UOM", "Rate", "Due date", "Commitment date", "Note"].map((h) => (
                  <th key={h} className="whitespace-nowrap px-3 py-2.5 text-left table-header">{t(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {materials.map((m, i) => {
                const id = m.procurement_record_id;
                const d = drafts[id] || { date: "", remark: "" };
                const isChanging = !!m.frozen && !!changing[id];
                const canEdit = editable(m);
                return (
                  <tr key={id} className="border-t border-brand-border align-top">
                    <td className="px-3 py-3 tabular-nums text-brand-muted">{i + 1}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs text-brand-muted">{m.crm_no}</td>
                    <td className="min-w-[220px] px-3 py-3 font-medium text-brand-dark">{m.material_name}</td>
                    <td className="px-3 py-3 tabular-nums">{fmtNum(m.ordered_qty ?? m.qty)}</td>
                    <td className="px-3 py-3 tabular-nums">{fmtNum(m.pending_qty)}</td>
                    <td className="px-3 py-3 text-xs text-brand-muted">{m.uom || "—"}</td>
                    <td className="whitespace-nowrap px-3 py-3 tabular-nums">{m.rate != null ? fmtNum(m.rate) : "—"}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs">{fmtDate(m.shipment_date, lang)}</td>
                    <td className="min-w-[11rem] px-3 py-3">
                      {asked(m) && !declining[id] ? (
                        <div className="max-w-[16rem] rounded-lg border border-amber-500/40 bg-amber-500/10 p-2">
                          <div className="text-xs text-signal-red">{t("Not accepted")}: {m.last_rejection_reason}</div>
                          <div className="mt-1 text-sm font-semibold text-brand-dark">
                            {t("Can you dispatch by {date}?", { date: fmtDate(m.asked_date, lang) })}
                          </div>
                          {confirming === id ? (
                            <div className="mt-2 flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                onClick={() => void acceptDate(id)}
                                disabled={accepting}
                                className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
                              >
                                {accepting ? <Loader2 size={13} className="animate-spin" /> : <CheckCircle2 size={13} />}
                                {t("Confirm {date}", { date: fmtDate(m.asked_date, lang) })}
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirming(null)}
                                className="text-xs font-medium text-brand-muted hover:text-brand-dark"
                              >
                                {t("Back")}
                              </button>
                            </div>
                          ) : (
                            <div className="mt-2 flex gap-2">
                              <button
                                type="button"
                                onClick={() => setConfirming(id)}
                                className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                              >
                                {t("Yes")}
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setDeclining((d) => ({ ...d, [id]: true }));
                                  setDraft(id, { date: "", remark: "" });
                                }}
                                className="rounded-md bg-signal-red px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90"
                              >
                                {t("No")}
                              </button>
                            </div>
                          )}
                        </div>
                      ) : m.approval_state === "PENDING" ? (
                        <div>
                          <div className="flex items-center gap-1.5 font-semibold text-brand-dark">
                            <Clock size={13} className="text-amber-600" /> {fmtDate(m.pending_date, lang)}
                          </div>
                          <div className="text-xs text-amber-700">{t("Waiting for approval")}</div>
                        </div>
                      ) : m.frozen && !isChanging ? (
                        <div>
                          <div className="flex items-center gap-1.5 font-semibold text-brand-dark">
                            <Lock size={13} className="text-signal-green" /> {fmtDate(m.commitment_date, lang)}
                          </div>
                          <div className="text-xs text-signal-green">{t("Approved")}</div>
                          <button
                            type="button"
                            onClick={() => setChanging((c) => ({ ...c, [id]: true }))}
                            className="text-xs font-semibold text-signal-red hover:underline"
                          >
                            {t("Request change")}
                          </button>
                        </div>
                      ) : (
                        <div>
                          <input
                            type="date"
                            aria-label={t("Committed dispatch date")}
                            className="input min-w-[9.5rem] py-1.5"
                            value={d.date}
                            onChange={(e) => setDraft(id, { date: e.target.value })}
                          />
                          {isChanging && (
                            <button
                              type="button"
                              onClick={() => {
                                setChanging((c) => ({ ...c, [id]: false }));
                                setDraft(id, { date: isoDay(m.commitment_date), remark: "" });
                              }}
                              className="mt-1 block text-xs font-medium text-brand-muted hover:text-brand-dark"
                            >
                              {t("Keep approved date")}
                            </button>
                          )}
                          {asked(m) && declining[id] && (
                            <div className="mt-1 max-w-[14rem] text-xs text-brand-muted">
                              {t("Give the earliest date you can, and the reason.")}
                            </div>
                          )}
                          {m.approval_state === "REJECTED" && m.last_rejection_reason && !asked(m) && (
                            <div className="mt-1 max-w-[14rem] text-xs text-signal-red">
                              {t("Not accepted")}: {m.last_rejection_reason}
                            </div>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <input
                        type="text"
                        disabled={!canEdit}
                        className={`input min-w-[11rem] py-1.5 disabled:opacity-60 ${(isChanging || (asked(m) && declining[id])) && !d.remark.trim() ? "border-signal-red/60" : ""}`}
                        placeholder={
                          isChanging || (asked(m) && declining[id]) ? t("Reason (required)") : t("Optional note")
                        }
                        value={d.remark}
                        onChange={(e) => setDraft(id, { remark: e.target.value })}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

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
