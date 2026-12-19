"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import PageHeader from "@/components/layout/PageHeader";
import { FileText, Loader2, Pencil, Plus, RefreshCw, Search, Send, Trash2 } from "@/components/icons";
import { paymentRequestApi, type PaymentRequesterBase } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { PaymentPoOption, PaymentRequestDetail, PaymentRequestRow, PaymentStage } from "@/lib/types";
import {
  Attachments,
  Drawer,
  Field,
  History,
  RequestInfo,
  Remark,
  Section,
  STAGE_META,
  StageBadge,
  StatusBadge,
  errMsg,
  money,
} from "./shared";

const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const REFRESH_MS = 30_000;

/** "My Payment Requests": create, submit, track, correct and resubmit. Used by
 *  staff (/payment-requests) and the employee portal (/eportal/payment-requests). */
export default function RequesterPayments({ base }: { base: PaymentRequesterBase }) {
  const { t } = useT();
  const api = useMemo(() => paymentRequestApi(base), [base]);
  const [rows, setRows] = useState<PaymentRequestRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stage, setStage] = useState("");
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [form, setForm] = useState<{ mode: "new" } | { mode: "edit"; detail: PaymentRequestDetail } | null>(null);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const res = await api.list({ stage: stage || undefined, q: q || undefined, size: 200 });
      setRows(res.items);
      setTotal(res.total);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, [api, stage, q]);

  useEffect(() => {
    const id = setTimeout(() => void load(), q ? 300 : 0);
    return () => clearTimeout(id);
  }, [load, q]);

  // Pick up Account Department decisions without a manual refresh.
  useEffect(() => {
    const tick = () => document.visibilityState === "visible" && void load(true);
    const id = setInterval(tick, REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [load]);

  // Notification links land here with ?request=<id>.
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("request"));
    if (id) setOpenId(id);
  }, []);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    rows.forEach((r) => (c[r.stage] = (c[r.stage] ?? 0) + 1));
    return c;
  }, [rows]);

  return (
    <div className="page-stack">
      <PageHeader
        title={t("Payment Requests")}
        description={t("Raise payment requests against your POs and track them through Accounts.")}
        icon={FileText}
        tone="emerald"
        actions={
          <>
            <button className="btn-outline h-9" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
              <span className="hidden sm:inline">{t("Refresh")}</span>
            </button>
            <button className="btn-primary h-9" onClick={() => setForm({ mode: "new" })}>
              <Plus size={14} /> {t("New Request")}
            </button>
          </>
        }
      />

      <div className="flex flex-wrap gap-2">
        {(["", "DRAFT", "NEW", "IN_VERIFICATION", "CORRECTION_REQUIRED", "APPROVAL_PENDING", "APPROVED",
          "PAYMENT_PROCESSING", "COMPLETED", "REJECTED"] as const).map((s) => (
          <button
            key={s || "all"}
            onClick={() => setStage(s)}
            className={`chip ${stage === s ? "!border-signal-red !text-signal-red" : ""}`}
          >
            {s ? t(STAGE_META[s as PaymentStage].label) : t("All")}
            {s && counts[s] ? <span className="font-semibold tabular-nums">{counts[s]}</span> : null}
          </button>
        ))}
      </div>

      <div className="relative max-w-sm">
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
        <input className="input pl-8" placeholder={t("Search request, PO or supplier")} value={q}
               onChange={(e) => setQ(e.target.value)} />
      </div>

      {error && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</div>}

      <div className="table-shell">
        <table className="w-full text-sm">
          <thead className="border-b border-brand-border bg-subtle/60">
            <tr className="table-header text-left">
              <th className="px-3 py-2.5">{t("Request ID")}</th>
              <th className="px-3 py-2.5">{t("Request Date")}</th>
              <th className="px-3 py-2.5">{t("PO Number")}</th>
              <th className="px-3 py-2.5">{t("Supplier")}</th>
              <th className="px-3 py-2.5 text-right">{t("Requested")}</th>
              <th className="px-3 py-2.5 text-right">{t("Approved")}</th>
              <th className="px-3 py-2.5 text-right">{t("Paid")}</th>
              <th className="px-3 py-2.5">{t("Status")}</th>
              <th className="px-3 py-2.5">{t("Last Updated")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-brand-border">
            {loading && rows.length === 0 ? (
              <tr><td colSpan={9} className="px-3 py-10 text-center text-brand-muted">
                <Loader2 size={16} className="mx-auto animate-spin" />
              </td></tr>
            ) : rows.length === 0 ? (
              <tr><td colSpan={9} className="px-3 py-10 text-center text-brand-muted">
                {t("No payment requests yet. Use “New Request” to raise one.")}
              </td></tr>
            ) : rows.map((r) => (
              <tr key={r.id} className="cursor-pointer hover:bg-subtle" onClick={() => setOpenId(r.id)}>
                <td className="px-3 py-2.5 font-medium text-brand-dark">{r.request_no}</td>
                <td className="px-3 py-2.5 whitespace-nowrap">{r.submitted_at ? fmtDate(r.submitted_at) : <span className="text-brand-muted">{t("Draft")}</span>}</td>
                <td className="px-3 py-2.5">{r.supplier_po_no}</td>
                <td className="px-3 py-2.5 max-w-[220px] truncate">{r.supplier_name}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{money(r.requested_amount)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{money(r.approved_amount)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{r.paid_amount ? money(r.paid_amount) : "—"}</td>
                <td className="px-3 py-2.5"><StageBadge stage={r.stage} /></td>
                <td className="px-3 py-2.5 whitespace-nowrap text-brand-muted">{fmtDateTime(r.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > rows.length && <div className="text-xs text-brand-muted">{t("Showing the latest {n} of {total}.", { n: rows.length, total })}</div>}

      {openId !== null && (
        <RequesterDetail
          key={openId}
          id={openId}
          api={api}
          onClose={() => setOpenId(null)}
          onEdit={(d) => setForm({ mode: "edit", detail: d })}
          onChanged={() => void load(true)}
        />
      )}
      {form && (
        <RequestForm
          api={api}
          initial={form.mode === "edit" ? form.detail : null}
          onClose={() => setForm(null)}
          onSaved={(d) => {
            setForm(null);
            void load(true);
            setOpenId(null);
            setTimeout(() => setOpenId(d.id), 0);
          }}
        />
      )}
    </div>
  );
}

// ── Detail drawer ─────────────────────────────────────────────────────────────
function RequesterDetail({ id, api, onClose, onEdit, onChanged }: {
  id: number;
  api: ReturnType<typeof paymentRequestApi>;
  onClose: () => void;
  onEdit: (d: PaymentRequestDetail) => void;
  onChanged: () => void;
}) {
  const { t } = useT();
  const [d, setD] = useState<PaymentRequestDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.get(id).then(setD).catch((e) => setErr(errMsg(e))), [api, id]);
  useEffect(() => {
    void load();
    const tick = () => document.visibilityState === "visible" && void load();
    const iv = setInterval(tick, REFRESH_MS);
    return () => clearInterval(iv);
  }, [load]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      await load();
      onChanged();
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const can = (a: string) => !!d?.allowed_actions.includes(a);

  return (
    <Drawer
      open
      onClose={onClose}
      title={d ? <span className="flex items-center gap-2">{d.request_no} <StageBadge stage={d.stage} /></span> : t("Loading…")}
      subtitle={d ? `${d.supplier_name ?? ""} · PO ${d.supplier_po_no}` : null}
    >
      {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{err}</div>}
      {!d ? (
        <div className="py-10 text-center"><Loader2 size={18} className="mx-auto animate-spin text-brand-muted" /></div>
      ) : (
        <>
          {(can("edit") || can("submit") || can("delete")) && (
            <div className="flex flex-wrap gap-2">
              {can("edit") && (
                <button className="btn-outline h-9" disabled={busy} onClick={() => onEdit(d)}>
                  <Pencil size={14} /> {d.stage === "CORRECTION_REQUIRED" ? t("Correct request") : t("Edit")}
                </button>
              )}
              {can("submit") && (
                <button className="btn-primary h-9" disabled={busy} onClick={() => run(() => api.submit(d.id, d.version))}>
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}
                  {d.stage === "CORRECTION_REQUIRED" ? t("Resubmit to Accounts") : t("Submit to Accounts")}
                </button>
              )}
              {can("delete") && (
                <button
                  className="btn-ghost h-9 text-signal-red"
                  disabled={busy}
                  onClick={() => {
                    if (!window.confirm(t("Delete this draft? This cannot be undone."))) return;
                    void run(async () => {
                      await api.remove(d.id);
                      onClose();
                    });
                  }}
                >
                  <Trash2 size={14} /> {t("Delete draft")}
                </button>
              )}
            </div>
          )}

          <div className="space-y-2">
            <Remark label="Correction required" text={d.stage === "CORRECTION_REQUIRED" ? d.correction_remarks : null}
                    by={d.correction_requested_by} at={d.correction_requested_at} tone="violet" />
            <Remark label="Rejection reason" text={d.rejection_reason} by={d.rejected_by} at={d.rejected_at} tone="red" />
            <Remark label="Approval remarks" text={d.approval_remarks} by={d.approved_by} at={d.approved_at} tone="green" />
          </div>

          <Section title="Status">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field label="GST Status"><StatusBadge value={d.gst_status} /></Field>
              <Field label="Account Verification"><StatusBadge value={d.verification_status} /></Field>
              <Field label="Approval Status"><StatusBadge value={d.approval_status} /></Field>
              <Field label="Payment Status"><StatusBadge value={d.payment_status} /></Field>
              <Field label="Approved Amount">{money(d.approved_amount)}</Field>
              <Field label="Paid Amount">{money(d.paid_amount)}</Field>
              <Field label="Payment Date">{d.payment_date ? fmtDate(d.payment_date) : "—"}</Field>
              <Field label="Handled By">{d.assigned_to_name ?? t("Awaiting assignment")}</Field>
            </div>
          </Section>

          <Section title="Request Information"><RequestInfo d={d} /></Section>

          {d.payments.length > 0 && (
            <Section title="Payments">
              <PaymentsTable d={d} />
            </Section>
          )}

          <Section title="Attachments">
            <Attachments
              detail={d}
              kinds={["PO", "SUPPORTING", "PAYMENT"]}
              canUpload={can("upload")}
              uploadKinds={["PO", "SUPPORTING"]}
              downloadUrl={(attId) => api.downloadUrl(d.id, attId)}
              onUpload={async (kind, file) => {
                await api.upload(d.id, kind, file);
                await load();
              }}
            />
          </Section>

          <Section title="History"><History items={d.history} /></Section>
        </>
      )}
    </Drawer>
  );
}

export function PaymentsTable({ d }: { d: PaymentRequestDetail }) {
  const { t } = useT();
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="table-header text-left">
            <th className="py-1.5 pr-3">{t("Date")}</th>
            <th className="py-1.5 pr-3 text-right">{t("Amount")}</th>
            <th className="py-1.5 pr-3">{t("Reference / Transaction ID")}</th>
            <th className="py-1.5 pr-3">{t("Remarks")}</th>
            <th className="py-1.5">{t("Recorded By")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-brand-border">
          {d.payments.map((p) => (
            <tr key={p.id}>
              <td className="py-1.5 pr-3 whitespace-nowrap">{fmtDate(p.payment_date)}</td>
              <td className="py-1.5 pr-3 text-right font-medium tabular-nums">{money(p.amount)}</td>
              <td className="py-1.5 pr-3 font-mono text-xs">{p.reference}</td>
              <td className="py-1.5 pr-3">{p.remarks ?? "—"}</td>
              <td className="py-1.5 text-brand-muted">{p.recorded_by}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ── Create / edit form ────────────────────────────────────────────────────────
function RequestForm({ api, initial, onClose, onSaved }: {
  api: ReturnType<typeof paymentRequestApi>;
  initial: PaymentRequestDetail | null;
  onClose: () => void;
  onSaved: (d: PaymentRequestDetail) => void;
}) {
  const { t } = useT();
  const [po, setPo] = useState<PaymentPoOption | null>(
    initial
      ? {
          supplier_po_no: initial.supplier_po_no, po_no: initial.po_no, supplier_name: initial.supplier_name,
          customer_name: initial.customer_name, materials: [], line_count: 0, po_value: null, lead_time_days: null,
          procurement_record_id: 0,
        }
      : null,
  );
  const [poQuery, setPoQuery] = useState("");
  const [options, setOptions] = useState<PaymentPoOption[]>([]);
  const [searching, setSearching] = useState(false);
  const [gst, setGst] = useState(initial?.supplier_gst_number ?? "");
  const [material, setMaterial] = useState(initial?.material_description ?? "");
  const [days, setDays] = useState(initial?.delivery_days != null ? String(initial.delivery_days) : "");
  const [amount, setAmount] = useState(initial ? String(initial.requested_amount) : "");
  const [remarks, setRemarks] = useState(initial?.request_remarks ?? "");
  const [busy, setBusy] = useState<"draft" | "submit" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const poChanged = useRef(false);

  useEffect(() => {
    if (po) return; // only search while picking
    let cancelled = false;
    setSearching(true);
    const id = setTimeout(() => {
      api.poOptions(poQuery || undefined)
        .then((o) => !cancelled && setOptions(o))
        .catch((e) => !cancelled && setErr(errMsg(e)))
        .finally(() => !cancelled && setSearching(false));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(id);
    };
  }, [api, poQuery, po]);

  const pick = (o: PaymentPoOption) => {
    poChanged.current = true;
    setPo(o);
    if (!material.trim()) setMaterial(o.materials.join("; "));
    if (!days && o.lead_time_days != null) setDays(String(o.lead_time_days));
  };

  const gstNorm = gst.replace(/\s/g, "").toUpperCase();
  const gstBad = gstNorm !== "" && !GSTIN_RE.test(gstNorm);
  const amt = Number(amount);
  const amountBad = amount !== "" && (!Number.isFinite(amt) || amt <= 0);

  const save = async (submit: boolean) => {
    setErr(null);
    if (!po) return setErr(t("Select a PO."));
    if (amount === "" || amountBad) return setErr(t("Enter a requested amount greater than zero."));
    if (gstBad) return setErr(t("Supplier GST number must be a valid 15-character GSTIN."));
    if (submit && (!gstNorm || !material.trim())) return setErr(t("GST number and material description are required to submit."));
    const body = {
      ...(initial && !poChanged.current ? {} : { supplier_po_no: po.supplier_po_no, supplier_name: po.supplier_name }),
      supplier_gst_number: gstNorm || null,
      material_description: material.trim() || null,
      delivery_days: days === "" ? null : Number(days),
      requested_amount: amt,
      request_remarks: remarks.trim() || null,
    };
    setBusy(submit ? "submit" : "draft");
    try {
      let d: PaymentRequestDetail;
      if (initial) {
        d = await api.update(initial.id, { ...body, version: initial.version });
        if (submit) d = await api.submit(d.id, d.version);
      } else {
        d = await api.create({ ...body, submit });
      }
      onSaved(d);
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(null);
    }
  };

  const correcting = initial?.stage === "CORRECTION_REQUIRED";

  return (
    <div className="modal-overlay fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="modal-panel flex max-h-[92vh] w-full max-w-2xl flex-col rounded-xl bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="border-b border-brand-border px-5 py-3.5">
          <div className="text-base font-semibold text-brand-dark">
            {initial ? (correcting ? t("Correct {no}", { no: initial.request_no }) : t("Edit {no}", { no: initial.request_no })) : t("New Payment Request")}
          </div>
          {correcting && initial?.correction_remarks && (
            <div className="mt-2 rounded-md bg-violet-50 px-3 py-2 text-sm text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">
              <span className="font-semibold">{t("Accounts asked:")}</span> {initial.correction_remarks}
            </div>
          )}
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div>
            <label className="text-xs font-medium text-brand-muted">{t("Purchase Order")} *</label>
            {po ? (
              <div className="mt-1 flex items-start justify-between gap-2 rounded-md border border-brand-border bg-subtle/50 px-3 py-2">
                <div className="min-w-0 text-sm">
                  <div className="font-medium text-brand-dark">PO {po.supplier_po_no}{po.po_no ? ` · ${po.po_no}` : ""}</div>
                  <div className="text-xs text-brand-muted">
                    {po.supplier_name}{po.customer_name ? ` · ${po.customer_name}` : ""}
                    {po.po_value != null ? ` · ${t("PO value")} ${money(po.po_value)}` : ""}
                  </div>
                </div>
                <button className="btn-ghost h-7 px-2 text-xs" onClick={() => { poChanged.current = true; setPo(null); }}>
                  {t("Change")}
                </button>
              </div>
            ) : (
              <div className="mt-1 space-y-1.5">
                <div className="relative">
                  <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
                  <input autoFocus className="input pl-8" placeholder={t("Search your POs by number, supplier, customer or material")}
                         value={poQuery} onChange={(e) => setPoQuery(e.target.value)} />
                </div>
                <div className="max-h-56 overflow-y-auto rounded-md border border-brand-border">
                  {searching && options.length === 0 ? (
                    <div className="px-3 py-4 text-center text-xs text-brand-muted"><Loader2 size={14} className="mx-auto animate-spin" /></div>
                  ) : options.length === 0 ? (
                    <div className="px-3 py-4 text-center text-xs text-brand-muted">{t("No POs found in your scope.")}</div>
                  ) : options.map((o) => (
                    <button key={`${o.supplier_name}|${o.supplier_po_no}`} onClick={() => pick(o)}
                            className="block w-full border-b border-brand-border px-3 py-2 text-left last:border-0 hover:bg-subtle">
                      <div className="text-sm font-medium text-brand-dark">
                        PO {o.supplier_po_no}{o.po_no ? ` · ${o.po_no}` : ""} <span className="font-normal text-brand-muted">· {o.supplier_name}</span>
                      </div>
                      <div className="truncate text-xs text-brand-muted">
                        {o.customer_name ? `${o.customer_name} · ` : ""}{o.materials.slice(0, 3).join(", ")}{o.materials.length > 3 ? "…" : ""}
                        {o.po_value != null ? ` · ${money(o.po_value)}` : ""}
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Supplier GST Number")} *</label>
              <input className={`input mt-1 font-mono uppercase ${gstBad ? "!border-signal-red" : ""}`} maxLength={20}
                     placeholder="27ABCDE1234F1Z5" value={gst} onChange={(e) => setGst(e.target.value)} />
              {gstBad && <div className="mt-1 text-[11px] text-signal-red">{t("Not a valid 15-character GSTIN.")}</div>}
            </div>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Requested Amount (₹)")} *</label>
              <input className={`input mt-1 tabular-nums ${amountBad ? "!border-signal-red" : ""}`} inputMode="decimal"
                     placeholder="0.00" value={amount} onChange={(e) => setAmount(e.target.value)} />
              {po?.po_value != null && amt > po.po_value && (
                <div className="mt-1 text-[11px] text-amber-700">{t("More than the PO value ({v}).", { v: money(po.po_value) })}</div>
              )}
            </div>
            <div className="sm:col-span-2">
              <label className="text-xs font-medium text-brand-muted">{t("Material Description")} *</label>
              <textarea className="input mt-1 min-h-[64px]" value={material} onChange={(e) => setMaterial(e.target.value)} />
            </div>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Delivery Days")}</label>
              <input className="input mt-1" inputMode="numeric" value={days}
                     onChange={(e) => setDays(e.target.value.replace(/[^0-9]/g, ""))} />
            </div>
            <div className="sm:col-span-2">
              <label className="text-xs font-medium text-brand-muted">{t("Remarks for Accounts")}</label>
              <textarea className="input mt-1 min-h-[56px]" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </div>
          </div>
          <p className="text-xs text-brand-muted">
            {t("Attach the PO and supporting documents from the request after saving it.")}
          </p>
          {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{err}</div>}
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-brand-border px-5 py-3">
          <button className="btn-ghost h-9" onClick={onClose} disabled={busy !== null}>{t("Cancel")}</button>
          {!correcting && (
            <button className="btn-outline h-9" onClick={() => void save(false)} disabled={busy !== null}>
              {busy === "draft" && <Loader2 size={14} className="animate-spin" />} {t("Save draft")}
            </button>
          )}
          {correcting && (
            <button className="btn-outline h-9" onClick={() => void save(false)} disabled={busy !== null}>
              {busy === "draft" && <Loader2 size={14} className="animate-spin" />} {t("Save changes")}
            </button>
          )}
          <button className="btn-primary h-9" onClick={() => void save(true)} disabled={busy !== null}>
            {busy === "submit" ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}
            {correcting ? t("Save & resubmit") : t("Submit to Accounts")}
          </button>
        </div>
      </div>
    </div>
  );
}
