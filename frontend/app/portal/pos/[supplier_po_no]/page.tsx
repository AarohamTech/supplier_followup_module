"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { AlertTriangle, ArrowLeft, CalendarCheck, Clock, History, ListChecks, Lock, MessageSquare, Save, Truck } from "@/components/icons";

import { api } from "@/lib/api";
import { fmtDate, fmtNum } from "@/lib/format";
import { useErrorText, useT } from "@/lib/i18n";
import { SUPPLIER_ESCALATED_LABEL, supplierSignalChip } from "@/lib/messageLabels";
import type { Asn, PortalCommitmentHistory, PortalPo, PortalPoMaterial, PortalTask } from "@/lib/types";
import AsnTable from "@/components/portal/AsnTable";
import AsnDrawer from "@/components/portal/AsnDrawer";
import PoPdfButton from "@/components/po/PoPdfButton";
import PoAckButton from "@/components/portal/PoAckButton";

// Values are sent to the server as-is; only the displayed words are translated.
const STATUS_OPTIONS = ["CONFIRMED", "DELAYED", "PARTIAL", "DISPATCHED", "ON_HOLD", "CANCELLED"];
const MATERIAL_COLUMNS = [
  "Material", "CRM", "Ordered", "Inward", "Pending", "UOM", "PO date", "Required by", "Committed date", "Status", "Remark",
];

function taskStatusBadge(status: string): string {
  const s = (status || "").toUpperCase();
  if (s === "DONE") return "bg-emerald-50 text-emerald-700";
  if (s === "BLOCKED") return "bg-red-50 text-signal-red";
  if (s.startsWith("WAITING")) return "bg-amber-50 text-amber-700";
  if (s === "IN_PROGRESS") return "bg-blue-50 text-blue-600";
  return "bg-subtle text-brand-muted";
}

function taskPriorityBadge(priority: string): string {
  const p = (priority || "").toUpperCase();
  if (p === "HIGH") return "bg-red-50 text-signal-red";
  if (p === "MEDIUM") return "bg-amber-50 text-amber-700";
  return "bg-subtle text-brand-muted";
}

type Draft = { date: string; status: string; remark: string };

function isoDay(s?: string | null): string {
  return s ? s.slice(0, 10) : "";
}

const HISTORY_STATUS: Record<string, { label: string; cls: string }> = {
  PENDING: { label: "Waiting for approval", cls: "bg-amber-50 text-amber-700" },
  APPROVED: { label: "Approved", cls: "bg-emerald-50 text-emerald-700" },
  REJECTED: { label: "Rejected", cls: "bg-red-50 text-signal-red" },
  NOT_APPLIED: { label: "Not applied", cls: "bg-subtle text-brand-muted" },
};

// One material's commitment iterations, oldest first.
function CommitmentTimeline({ items, lang, t }: { items: PortalCommitmentHistory[]; lang: Parameters<typeof fmtDate>[1]; t: (s: string, v?: Record<string, string | number>) => string }) {
  return (
    <ol className="relative ml-2 border-l border-brand-border">
      {items.map((h) => {
        const st = HISTORY_STATUS[h.status] ?? { label: h.status, cls: "bg-subtle text-brand-muted" };
        const moved = h.moved_days;
        return (
          <li key={`${h.iteration}-${h.source}-${h.requested_at}`} className="relative pb-4 pl-5 last:pb-0">
            <span
              aria-hidden="true"
              className={`absolute -left-[5px] top-1.5 h-2.5 w-2.5 rounded-full ring-2 ring-card ${
                h.status === "APPROVED" ? "bg-signal-green" : h.status === "REJECTED" ? "bg-signal-red" : h.status === "PENDING" ? "bg-signal-yellow" : "bg-brand-muted/50"
              }`}
            />
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
              <span className="font-semibold text-brand-dark">
                {h.kind === "CHANGE" ? t("Change {n}", { n: h.iteration }) : t("First date")}
              </span>
              <span className="text-brand-dark">{fmtDate(h.proposed_date, lang)}</span>
              {moved != null && moved !== 0 && (
                <span className={`text-xs font-semibold ${moved > 0 ? "text-signal-red" : "text-signal-green"}`}>
                  {moved > 0 ? "+" : "−"}{Math.abs(moved)} {t(Math.abs(moved) === 1 ? "day" : "days")}
                </span>
              )}
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${st.cls}`}>{t(st.label)}</span>
              {h.source === "EMAIL" && <span className="text-xs text-brand-muted">{t("From email")}</span>}
              {h.source === "LINK" && <span className="text-xs text-brand-muted">{t("From email link")}</span>}
            </div>
            <div className="mt-0.5 text-xs text-brand-muted">
              {t("Sent {date}", { date: fmtDate(h.requested_at, lang) })}
              {h.previous_date ? `, ${t("was {date}", { date: fmtDate(h.previous_date, lang) })}` : ""}
              {h.decided_by ? `. ${t("Decided by {name}, {date}", { name: h.decided_by, date: fmtDate(h.decided_at, lang) })}` : ""}
            </div>
            {h.supplier_remark && <div className="mt-1 text-xs text-brand-dark">{t("Your note")}: {h.supplier_remark}</div>}
            {h.decision_reason && <div className="mt-0.5 text-xs text-brand-dark">{t("Buyer")}: “{h.decision_reason}”</div>}
          </li>
        );
      })}
    </ol>
  );
}

export default function PoDetailPage() {
  const router = useRouter();
  const { t, lang } = useT();
  const errorText = useErrorText();
  const params = useParams<{ supplier_po_no: string }>();
  const poNo = decodeURIComponent(
    Array.isArray(params.supplier_po_no) ? params.supplier_po_no[0] : params.supplier_po_no,
  );

  const [po, setPo] = useState<PortalPo | null>(null);
  const [materials, setMaterials] = useState<PortalPoMaterial[]>([]);
  const [asns, setAsns] = useState<Asn[]>([]);
  const [tasks, setTasks] = useState<PortalTask[]>([]);
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [openAsn, setOpenAsn] = useState<Asn | null>(null);
  const [escalateOpen, setEscalateOpen] = useState(false);
  const [escalateReason, setEscalateReason] = useState("");
  const [escalating, setEscalating] = useState(false);
  const [escalated, setEscalated] = useState(false);
  const [changing, setChanging] = useState<Record<number, boolean>>({});
  const [historyOpen, setHistoryOpen] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [pos, mats, asnRes, taskList] = await Promise.all([
          api.portalPos(),
          api.portalPoMaterials(poNo),
          api.portalAsns(),
          api.portalPoTasks(poNo),
        ]);
        if (cancelled) return;
        // poNo may be any counter of a logical PO (old links / notifications).
        const row =
          pos.items.find((p) => p.supplier_po_no === poNo) ??
          pos.items.find((p) => p.supplier_po_nos?.includes(poNo)) ??
          null;
        const counters = new Set(row?.supplier_po_nos?.length ? row.supplier_po_nos : [poNo]);
        setPo(row);
        setMaterials(mats);
        setAsns(asnRes.items.filter((a) => counters.has(a.supplier_po_no)));
        setTasks(taskList);
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [poNo]);

  // Seed the editable commitment drafts whenever materials (re)load.
  useEffect(() => {
    const d: Record<number, Draft> = {};
    for (const m of materials) {
      d[m.procurement_record_id] = {
        date: isoDay(m.pending_date || m.commitment_date),
        status: m.commitment_status || "CONFIRMED",
        remark: m.frozen ? "" : m.commitment_remark || "",
      };
    }
    setDrafts(d);
    setChanging({});
  }, [materials]);

  const poAsns = useMemo(() => asns, [asns]);
  const committedCount = materials.filter((m) => m.commitment_date).length;
  const pendingCount = materials.filter((m) => m.approval_state === "PENDING").length;
  // A line is editable unless a date is waiting for approval, or it is frozen
  // (approved) and the supplier has not opened "Request change".
  const editable = (m: PortalPoMaterial) => m.approval_state !== "PENDING" && (!m.frozen || !!changing[m.procurement_record_id]);
  const anyEditable = materials.some(editable);

  const setDraft = (id: number, patch: Partial<Draft>) =>
    setDrafts((prev) => ({ ...prev, [id]: { ...prev[id], ...patch } }));

  const isEscalated = Boolean(po?.escalated) || escalated;

  const escalate = async () => {
    setEscalating(true);
    setError(null);
    try {
      await api.portalEscalate(poNo, escalateReason.trim() || null);
      setEscalated(true);
      setEscalateOpen(false);
      setEscalateReason("");
      setSavedMsg(t("Escalation sent — your buyer team has been notified and will prioritise this PO."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setEscalating(false);
    }
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    setSavedMsg(null);
    try {
      const missingReason = materials.find(
        (m) => m.frozen && changing[m.procurement_record_id] && !drafts[m.procurement_record_id]?.remark?.trim(),
      );
      if (missingReason) {
        setError(t("Give a reason for changing the approved date of {m}.", { m: missingReason.material_name }));
        setSaving(false);
        return;
      }
      const items = materials.filter(editable).map((m) => {
        const d = drafts[m.procurement_record_id];
        return {
          procurement_record_id: m.procurement_record_id,
          commitment_date: d?.date || null,
          supplier_status: d?.date ? d?.status || "CONFIRMED" : null,
          supplier_remark: d?.remark || null,
        };
      });
      const updated = await api.submitPortalCommitments(poNo, items);
      setMaterials(updated);
      setSavedMsg(t("Sent for approval. Your buyer will confirm the dates; approved dates are then fixed."));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5">
      <button onClick={() => router.push("/portal/pos")} className="btn-ghost w-fit px-0 hover:bg-transparent">
        <ArrowLeft size={15} /> {t("Back to purchase orders")}
      </button>

      <section className="card overflow-hidden">
        <div className="flex flex-col gap-4 px-5 py-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight text-brand-dark">PO {po?.po_ref || poNo}</h1>
              {/* Supplier-friendly status chips — not the internal signal enums. */}
              {po?.escalated && <span className="badge badge-critical">{t(SUPPLIER_ESCALATED_LABEL)}</span>}
              {!po?.completed && supplierSignalChip(po?.overall_signal) && (
                <span className={"badge " + supplierSignalChip(po?.overall_signal)!.cls}>
                  {t(supplierSignalChip(po?.overall_signal)!.label)}
                </span>
              )}
              {po?.completed ? (
                <span className="badge badge-track">{t("Completed")}</span>
              ) : (
                <span className="badge badge-due">{t("In progress")}</span>
              )}
            </div>
            <p className="mt-1 max-w-2xl text-sm text-brand-muted">
              {t("Review material commitments, buyer tasks and shipment progress for this purchase order.")}
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <PoAckButton supplierPoNo={poNo} />
            {po?.po_trn_no && (
              <PoPdfButton
                trnNo={po.po_trn_no}
                fileLabel={po.po_ref || poNo}
                endpoint="/api/portal/po-pdf"
                label={t("Download PO PDF")}
                className="btn-outline"
              />
            )}
            {isEscalated ? (
              <span className="inline-flex items-center gap-1.5 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-signal-red">
                <AlertTriangle size={13} /> {t("Escalated to buyer team")}
              </span>
            ) : (
              <button onClick={() => setEscalateOpen((v) => !v)} className="btn-outline border-red-200 text-signal-red hover:bg-red-50">
                <AlertTriangle size={15} /> {t("Escalate")}
              </button>
            )}
            <button onClick={() => router.push(`/portal/communication?po=${encodeURIComponent(poNo)}`)} className="btn-outline">
              <MessageSquare size={15} /> {t("Open communication")}
            </button>
          </div>
        </div>

        {escalateOpen && !isEscalated && (
          <div className="border-t border-brand-border bg-red-50/40 px-5 py-4 dark:bg-red-950/20">
            <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-brand-dark">
              <AlertTriangle size={14} className="text-signal-red" /> {t("Escalate this purchase order")}
            </div>
            <p className="mb-2 text-xs text-brand-muted">
              {t("This alerts the buyer team immediately and opens a priority task on their side. Add a short reason so they can act fast.")}
            </p>
            <textarea
              value={escalateReason}
              onChange={(e) => setEscalateReason(e.target.value)}
              rows={2}
              maxLength={500}
              placeholder={t("e.g. Production line blocked — need dispatch confirmation today")}
              className="input w-full resize-none text-sm"
            />
            <div className="mt-2 flex items-center justify-end gap-2">
              <button className="btn-ghost text-xs" onClick={() => setEscalateOpen(false)} disabled={escalating}>
                {t("Cancel")}
              </button>
              <button className="btn-primary text-xs" onClick={() => void escalate()} disabled={escalating}>
                {escalating ? t("Sending…") : t("Confirm escalation")}
              </button>
            </div>
          </div>
        )}

        <dl className="grid grid-cols-2 border-t border-brand-border bg-subtle/70 sm:grid-cols-4">
          {[
            ["CRM reference", po?.crm_no || "—"],
            ["Materials", String(materials.length)],
            ["Commitments", t("{n} of {total}", { n: committedCount, total: materials.length })],
            ["Shipments", String(poAsns.length)],
          ].map(([label, value], index) => (
            <div key={label} className={`px-5 py-3 ${index % 2 ? "border-l border-brand-border" : ""} ${index > 1 ? "border-t border-brand-border sm:border-t-0" : ""} sm:border-l sm:first:border-l-0`}>
              <dt className="text-[10px] font-semibold uppercase tracking-wider text-brand-muted">{t(label)}</dt>
              <dd className="mt-0.5 text-sm font-semibold text-brand-dark">{value}</dd>
            </div>
          ))}
        </dl>
      </section>

      {error && <div role="alert" className="rounded-md border border-red-100 bg-red-50 px-3 py-2 text-xs text-signal-red">{errorText(error)}</div>}
      {savedMsg && <div role="status" className="rounded-md border border-emerald-100 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">{savedMsg}</div>}

      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-brand-border px-4 py-3">
          <div className="flex items-center gap-2">
            <CalendarCheck size={15} className="text-signal-red" />
            <div>
              <h2 className="text-sm font-semibold text-brand-dark">{t("Material commitments")}</h2>
              <p className="text-xs text-brand-muted">{t("Confirm dispatch dates and current material status.")}</p>
            </div>
          </div>
          <span className="text-xs font-medium text-brand-muted">
            {t("{n}/{total} recorded", { n: committedCount, total: materials.length })}
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-[1120px] w-full text-sm">
            <thead className="bg-subtle">
              <tr>
                {MATERIAL_COLUMNS.map((h) => (
                  <th key={h} className="whitespace-nowrap px-3 py-3 text-left table-header">{t(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading && <tr><td colSpan={11} className="px-4 py-10 text-center text-brand-muted">{t("Loading…")}</td></tr>}
              {!loading && materials.length === 0 && (
                <tr><td colSpan={11} className="px-4 py-10 text-center text-brand-muted">{t("No materials found for this order.")}</td></tr>
              )}
              {materials.map((m) => {
                const d = drafts[m.procurement_record_id] || { date: "", status: "CONFIRMED", remark: "" };
                const id = m.procurement_record_id;
                const canEdit = editable(m);
                const isChanging = m.frozen && !!changing[id];
                const hist = m.history ?? [];
                return (
                  <Fragment key={id}>
                  <tr className="border-t border-brand-border align-middle hover:bg-subtle/60">
                    <td className="min-w-[260px] px-3 py-3 font-medium text-brand-dark">
                      {m.material_name}
                      {hist.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setHistoryOpen((h) => (h === id ? null : id))}
                          aria-expanded={historyOpen === id}
                          className="mt-1 flex items-center gap-1 text-xs font-medium text-brand-muted hover:text-brand-dark"
                        >
                          <History size={12} /> {t("Date history ({n})", { n: hist.length })}
                        </button>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs text-brand-muted">{m.crm_no}</td>
                    {/* Same ordered / inward / pending definitions as the buyer's views. */}
                    <td className="px-3 py-3 tabular-nums">{fmtNum(m.ordered_qty ?? m.qty)}</td>
                    <td className="px-3 py-3 tabular-nums">{fmtNum(m.inward_qty)}</td>
                    <td className="px-3 py-3 tabular-nums">{fmtNum(m.pending_qty)}</td>
                    <td className="px-3 py-3 text-xs text-brand-muted">{m.uom || "—"}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs">{fmtDate(m.po_date, lang)}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs">{fmtDate(m.shipment_date, lang)}</td>
                    <td className="min-w-[11rem] px-3 py-3">
                      {m.approval_state === "PENDING" ? (
                        <div>
                          <div className="flex items-center gap-1.5 font-semibold text-brand-dark">
                            <Clock size={13} className="text-amber-600" /> {fmtDate(m.pending_date, lang)}
                          </div>
                          <div className="text-xs text-amber-700">{t("Waiting for approval")}</div>
                          {m.frozen && m.commitment_date && (
                            <div className="text-xs text-brand-muted">{t("Approved: {date}", { date: fmtDate(m.commitment_date, lang) })}</div>
                          )}
                        </div>
                      ) : m.frozen && !isChanging ? (
                        <div>
                          <div className="flex items-center gap-1.5 font-semibold text-brand-dark">
                            <Lock size={13} className="text-signal-green" /> {fmtDate(m.commitment_date, lang)}
                          </div>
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
                          <input type="date" className="input min-w-[9.5rem] py-1.5" value={d.date} onChange={(e) => setDraft(id, { date: e.target.value })} />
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
                          {m.approval_state === "REJECTED" && m.last_rejection_reason && (
                            <div className="mt-1 max-w-[14rem] text-xs text-signal-red">{t("Rejected")}: {m.last_rejection_reason}</div>
                          )}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-3">
                      <select disabled={!canEdit} className="input min-w-[8.5rem] py-1.5 disabled:opacity-60" value={d.status} onChange={(e) => setDraft(id, { status: e.target.value })}>
                        {STATUS_OPTIONS.map((s) => <option key={s} value={s}>{t(s.replace(/_/g, " "))}</option>)}
                      </select>
                    </td>
                    <td className="px-3 py-3">
                      <input
                        type="text"
                        disabled={!canEdit}
                        className={`input min-w-[11rem] py-1.5 disabled:opacity-60 ${isChanging && !d.remark.trim() ? "border-signal-red/60" : ""}`}
                        placeholder={isChanging ? t("Reason for change (required)") : t("Optional note")}
                        value={d.remark}
                        onChange={(e) => setDraft(id, { remark: e.target.value })}
                      />
                    </td>
                  </tr>
                  {historyOpen === id && hist.length > 0 && (
                    <tr className="bg-subtle/50">
                      <td colSpan={11} className="px-5 py-4">
                        <CommitmentTimeline items={hist} lang={lang} t={t} />
                      </td>
                    </tr>
                  )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex flex-col gap-3 border-t border-brand-border bg-subtle/70 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="max-w-3xl text-xs leading-relaxed text-brand-muted">
            {t("Dates you send go to your buyer for approval. Once approved, a date is fixed; use Request change to propose a new one.")}
            {pendingCount > 0 && ` ${t("{n} waiting for approval.", { n: pendingCount })}`}
          </p>
          <button className="btn-primary shrink-0" disabled={saving || loading || !anyEditable} onClick={save}>
            <Save size={15} /> {saving ? t("Sending…") : t("Send for approval")}
          </button>
        </div>
      </section>

      <section className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-brand-border px-4 py-3">
          <div className="flex items-center gap-2">
            <ListChecks size={15} className="text-signal-red" />
            <div>
              <h2 className="text-sm font-semibold text-brand-dark">{t("Buyer tasks")}</h2>
              <p className="text-xs text-brand-muted">{t("Read-only actions tracked by the buyer's team.")}</p>
            </div>
          </div>
          <span className="badge bg-subtle text-brand-dark">{tasks.length}</span>
        </div>

        {tasks.length === 0 ? (
          <div className="px-4 py-10 text-center text-sm text-brand-muted">{t("No buyer tasks for this purchase order.")}</div>
        ) : (
          <div className="divide-y divide-brand-border">
            {tasks.map((task) => (
              <article key={task.id} className="flex flex-col gap-2 px-4 py-3 hover:bg-subtle/60 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0 flex-1">
                  <h3 className="text-sm font-medium leading-snug text-brand-dark">{task.title}</h3>
                  {task.description && <p className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-brand-muted">{task.description}</p>}
                  {(task.material_name || task.due_date) && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[11px] text-brand-muted">
                      {task.material_name && <span>{task.material_name}</span>}
                      {task.due_date && <span>{t("Due {date}", { date: fmtDate(task.due_date, lang) })}</span>}
                    </div>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <span className={"badge " + taskPriorityBadge(task.priority)}>{t(task.priority)}</span>
                  <span className={"badge " + taskStatusBadge(task.status)}>{t(task.status.replace(/_/g, " "))}</span>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section>
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Truck size={15} className="text-signal-red" />
            <div>
              <h2 className="text-sm font-semibold text-brand-dark">{t("Shipments")}</h2>
              <p className="text-xs text-brand-muted">{t("Advance Shipping Notices linked to this order.")}</p>
            </div>
          </div>
          <span className="text-xs font-medium text-brand-muted">
            {t(poAsns.length === 1 ? "{n} ASN" : "{n} ASNs", { n: poAsns.length })}
          </span>
        </div>
        <AsnTable items={poAsns} loading={loading} onOpen={setOpenAsn} poLabel={() => po?.po_ref || poNo} emptyLabel="No ASNs for this PO yet." />
      </section>

      {openAsn && (
        <AsnDrawer
          asn={openAsn}
          poLabel={() => po?.po_ref || poNo}
          onClose={() => setOpenAsn(null)}
          onUpdated={(a) => {
            setOpenAsn(a);
            setAsns((prev) => prev.map((x) => (x.id === a.id ? a : x)));
          }}
        />
      )}
    </div>
  );
}
