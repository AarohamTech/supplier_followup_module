"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AttachButton, AttachmentDropArea } from "@/components/attachments/Attachments";
import PageHeader from "@/components/layout/PageHeader";
import { FileText, Loader2, Pencil, Plus, RefreshCw, Search, Send, Trash2, X } from "@/components/icons";
import { paymentRequestApi, type PaymentRequesterBase } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useAuth } from "@/lib/auth";
import { useT } from "@/lib/i18n";
import type { PaymentPoOption, PaymentRequestDetail, PaymentRequestRow } from "@/lib/types";
import {
  AccountColumns,
  COMPANY_NAMES,
  CUSTOMER_NAMES,
  Drawer,
  HARIOM_PEOPLE,
  History,
  PO_PI_MAX_FILES,
  PO_PI_MAX_MB,
  PoPiFiles,
  RequestInfo,
  Section,
  poPiFileProblem,
  SheetBadge,
  StageBadge,
  choicesWith,
  errMsg,
  money,
} from "./shared";

const REFRESH_MS = 30_000;
const VIEWS: { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "DRAFT", label: "Drafts" },
  { value: "OPEN", label: "Awaiting payment" },
  { value: "WRONG_DETAILS", label: "Wrong Details" },
  { value: "DONE", label: "Payment DONE" },
];

/** "My Payment Requests": create, submit and track them on the Account sheet;
 *  correct and resubmit when Accounts marks one Wrong Details. Used by staff
 *  (/payment-requests) and the employee portal (/eportal/payment-requests). */
export default function RequesterPayments({ base }: { base: PaymentRequesterBase }) {
  const { t } = useT();
  const api = useMemo(() => paymentRequestApi(base), [base]);
  const [rows, setRows] = useState<PaymentRequestRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState("");
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState<number | null>(null);
  const [form, setForm] = useState<{ mode: "new" } | { mode: "edit"; detail: PaymentRequestDetail } | null>(null);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const res = await api.list({ view: view || undefined, q: q || undefined, size: 200 });
      setRows(res.items);
      setTotal(res.total);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
  }, [api, view, q]);

  useEffect(() => {
    const id = setTimeout(() => void load(), q ? 300 : 0);
    return () => clearTimeout(id);
  }, [load, q]);

  // Pick up Account Department changes without a manual refresh.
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

  return (
    <div className="page-stack">
      <PageHeader
        title={t("Advance Payment Sheet")}
        description={t("Raise advance payment requests and follow them on the Account sheet.")}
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
        {VIEWS.map((v) => (
          <button key={v.value || "all"} onClick={() => setView(v.value)}
                  className={`chip ${view === v.value ? "!border-signal-red !text-signal-red" : ""}`}>
            {t(v.label)}
          </button>
        ))}
      </div>

      <div className="relative max-w-sm">
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
        <input className="input pl-8" placeholder={t("Search supplier, customer, PO or sale bill")} value={q}
               onChange={(e) => setQ(e.target.value)} />
      </div>

      {error && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</div>}

      <div className="table-shell">
        <div className="report-scroll hub-scroll">
          <table className="w-full min-w-[1200px] text-sm">
            <thead className="bg-subtle/60">
              <tr className="table-header text-left">
                <th className="px-3 py-2.5">{t("Request ID")}</th>
                <th className="px-3 py-2.5">{t("Timestamp")}</th>
                <th className="px-3 py-2.5">{t("SUPPLIER NAME")}</th>
                <th className="px-3 py-2.5 text-right">{t("AMOUNT")}</th>
                <th className="px-3 py-2.5">{t("CUSTOMER NAME")}</th>
                <th className="px-3 py-2.5">{t("CUSTOMER PO NUMBER")}</th>
                <th className="px-3 py-2.5">{t("SALE BILL NUMBER")}</th>
                <th className="px-3 py-2.5">{t("GST STATUS")}</th>
                <th className="px-3 py-2.5">{t("ACCOUNT STATUS")}</th>
                <th className="px-3 py-2.5">{t("PAYMENT STATUS")}</th>
                <th className="px-3 py-2.5">{t("Last Updated")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {loading && rows.length === 0 ? (
                <tr><td colSpan={11} className="px-3 py-10 text-center text-brand-muted">
                  <Loader2 size={16} className="mx-auto animate-spin" />
                </td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={11} className="px-3 py-10 text-center text-brand-muted">
                  {t("No payment requests yet. Use “New Request” to raise one.")}
                </td></tr>
              ) : rows.map((r) => (
                <tr key={r.id} className="cursor-pointer hover:bg-subtle" onClick={() => setOpenId(r.id)}>
                  <td className="whitespace-nowrap px-3 py-2.5 font-medium text-brand-dark">
                    {r.request_no}
                    {r.stage === "DRAFT" && <div className="mt-0.5"><StageBadge stage={r.stage} /></div>}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5">{r.submitted_at ? fmtDateTime(r.submitted_at) : "—"}</td>
                  <td className="max-w-[220px] truncate px-3 py-2.5">{r.supplier_name}</td>
                  <td className="px-3 py-2.5 text-right tabular-nums">{money(r.requested_amount)}</td>
                  <td className="max-w-[180px] truncate px-3 py-2.5">{r.customer_name ?? "—"}</td>
                  <td className="px-3 py-2.5">{r.customer_po_no ?? "—"}</td>
                  <td className="px-3 py-2.5">{r.sale_bill_no ?? "—"}</td>
                  <td className="px-3 py-2.5"><SheetBadge field="gst_status" value={r.gst_status} /></td>
                  <td className="px-3 py-2.5"><SheetBadge field="sunil_status" value={r.sunil_status} /></td>
                  <td className="px-3 py-2.5"><SheetBadge field="payment_status" value={r.payment_status} /></td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-brand-muted">{fmtDateTime(r.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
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
  const wrong = d?.stage === "SUBMITTED" && d.sunil_status === "WRONG_DETAILS";

  return (
    <Drawer
      open
      onClose={onClose}
      title={d ? <span className="flex items-center gap-2">{d.request_no} <StageBadge stage={d.stage} /></span> : t("Loading…")}
      subtitle={d ? `${d.supplier_name ?? ""} · ${money(d.requested_amount)}` : null}
    >
      {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{err}</div>}
      {!d ? (
        !err && <div className="py-10 text-center"><Loader2 size={18} className="mx-auto animate-spin text-brand-muted" /></div>
      ) : (
        <>
          {wrong && (
            <div className="rounded-md bg-violet-50 px-3 py-2 text-sm text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">
              <div className="font-semibold">{t("Accounts marked this request Wrong Details.")}</div>
              {d.sunil_remarks && <div className="mt-0.5 whitespace-pre-wrap">{d.sunil_remarks}</div>}
              <div className="mt-1 text-xs opacity-80">{t("Correct it and resubmit.")}</div>
            </div>
          )}
          {(can("edit") || can("submit") || can("delete")) && (
            <div className="flex flex-wrap gap-2">
              {can("edit") && (
                <button className="btn-outline h-9" disabled={busy} onClick={() => onEdit(d)}>
                  <Pencil size={14} /> {wrong ? t("Correct request") : t("Edit")}
                </button>
              )}
              {can("submit") && (
                <button className="btn-primary h-9" disabled={busy} onClick={() => run(() => api.submit(d.id, d.version))}>
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}
                  {wrong ? t("Resubmit to Accounts") : t("Submit to Accounts")}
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

          {d.stage === "SUBMITTED" && <Section title="Account Department"><AccountColumns d={d} /></Section>}
          <Section title="Request"><RequestInfo d={d} /></Section>
          <Section title="PO / PI Attachment">
            <PoPiFiles
              files={d.attachments}
              enabled={d.attachments_enabled}
              canUpload={can("upload")}
              downloadUrl={(attId) => api.downloadUrl(d.id, attId)}
              onUpload={async (file) => {
                await api.upload(d.id, "PO", file);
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

// ── Create / edit form (the Google Form's questions) ──────────────────────────
function RequestForm({ api, initial, onClose, onSaved }: {
  api: ReturnType<typeof paymentRequestApi>;
  initial: PaymentRequestDetail | null;
  onClose: () => void;
  onSaved: (d: PaymentRequestDetail) => void;
}) {
  const { t } = useT();
  const [po, setPo] = useState<PaymentPoOption | null>(
    initial?.supplier_po_no
      ? {
          supplier_po_no: initial.supplier_po_no, po_no: initial.po_no, supplier_name: initial.supplier_name,
          customer_name: initial.customer_name, materials: [], line_count: 0, po_value: null, lead_time_days: null,
          procurement_record_id: 0,
        }
      : null,
  );
  const [picking, setPicking] = useState(false);
  const [poQuery, setPoQuery] = useState("");
  const [options, setOptions] = useState<PaymentPoOption[]>([]);
  const [searching, setSearching] = useState(false);
  const [supplier, setSupplier] = useState(initial?.supplier_name ?? "");
  const [amount, setAmount] = useState(initial ? String(initial.requested_amount) : "");
  const [material, setMaterial] = useState(initial?.material_description ?? "");
  const [days, setDays] = useState(initial?.delivery_days != null ? String(initial.delivery_days) : "");
  const [customer, setCustomer] = useState(initial?.customer_name ?? "");
  const [customerPo, setCustomerPo] = useState(initial?.customer_po_no ?? "");
  const [saleBill, setSaleBill] = useState(initial?.sale_bill_no ?? "");
  const [contact, setContact] = useState(initial?.customer_contact_person ?? "");
  const { user, company: activeCompany } = useAuth();
  // Defaults: the logged-in person when they are on the HARIOM PERSON list,
  // and HARIOM TECH when working in the Hariom Tech company.
  const [companyName, setCompanyName] = useState(() => {
    if (initial?.company_name) return initial.company_name;
    const label = `${activeCompany?.display_name ?? ""} ${activeCompany?.code ?? ""}`.toUpperCase();
    return label.includes("TECH") ? "HARIOM TECH" : "";
  });
  const [hariom, setHariom] = useState(() => {
    if (initial) return initial.hariom_person ?? initial.requested_by_name ?? "";
    const me = (user?.full_name ?? "").trim().toLowerCase();
    return HARIOM_PEOPLE.find((n) => n.toLowerCase() === me) ?? "";
  });
  // PO / PI files picked in this form; uploaded when the request is saved.
  const [files, setFiles] = useState<File[]>([]);
  const attachedCount = initial?.attachments.length ?? 0;
  const [remarks, setRemarks] = useState(initial?.request_remarks ?? "");
  const [busy, setBusy] = useState<"draft" | "submit" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const poChanged = useRef(false);

  useEffect(() => {
    if (!picking) return;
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
  }, [api, poQuery, picking]);

  const pick = (o: PaymentPoOption) => {
    poChanged.current = true;
    setPo(o);
    setPicking(false);
    setSupplier(o.supplier_name ?? "");
    const listed = CUSTOMER_NAMES.find((c) => c.toLowerCase() === (o.customer_name ?? "").trim().toLowerCase());
    if (!customer.trim() && listed) setCustomer(listed);
    if (!material.trim()) setMaterial(o.materials.join("; "));
    if (!days && o.lead_time_days != null) setDays(String(o.lead_time_days));
  };

  const amt = Number(amount.replace(/[,₹\s]/g, ""));
  const amountBad = amount !== "" && (!Number.isFinite(amt) || amt <= 0);

  // Picked or dropped PO / PI files: checked here, uploaded when the request is saved.
  const addFiles = (picked: File[]) => {
    const problem = picked.map(poPiFileProblem).find(Boolean);
    if (problem) return setErr(problem);
    if (picked.length > PO_PI_MAX_FILES - attachedCount - files.length) {
      return setErr(t("At most {n} files can be attached.", { n: PO_PI_MAX_FILES }));
    }
    setErr(null);
    setFiles((cur) => [...cur, ...picked]);
  };

  const save = async (submit: boolean) => {
    setErr(null);
    if (!supplier.trim()) return setErr(t("Enter the supplier name, or pick a PO."));
    if (amount === "" || amountBad) return setErr(t("Enter an amount greater than zero."));
    if (submit) {
      const missing = [
        [material, "MATERIAL DESCRIPTION"], [days, "DELIVERY TIME (DAYS ONLY)"],
        [hariom, "HARIOM PERSON"], [contact, "CUSTOMER CONTACT PERSON"], [customer, "CUSTOMER NAME"],
        [customerPo, "CUSTOMER PO NUMBER"], [saleBill, "SALE BILL NUMBER"],
      ].find(([v]) => !v.trim());
      if (missing) return setErr(t("{field} is required to submit.", { field: t(missing[1]) }));
      // The API decides when the PO / PI is required (it needs file storage);
      // where storage is known to be on, say so before any upload.
      if (initial?.attachments_enabled && attachedCount + files.length === 0) {
        return setErr(t("Attach the PO / PI document before submitting."));
      }
    }
    const body = {
      ...(initial && !poChanged.current ? {} : { supplier_po_no: po?.supplier_po_no ?? null }),
      supplier_name: supplier.trim(),
      requested_amount: amt,
      material_description: material.trim() || null,
      delivery_days: days === "" ? null : Number(days),
      customer_name: customer.trim() || null,
      customer_po_no: customerPo.trim() || null,
      sale_bill_no: saleBill.trim() || null,
      customer_contact_person: contact.trim() || null,
      company_name: companyName || null,
      hariom_person: hariom || null,
      request_remarks: remarks.trim() || null,
    };
    setBusy(submit ? "submit" : "draft");
    try {
      // Save first (as a draft when new), upload the picked files, then submit,
      // so the request reaches Accounts with its PO / PI attached.
      let d: PaymentRequestDetail = initial
        ? await api.update(initial.id, { ...body, version: initial.version })
        : await api.create({ ...body, submit: false });
      for (let i = 0; i < files.length; i++) {
        try {
          await api.upload(d.id, "PO", files[i]);
        } catch (e) {
          setFiles(files.slice(i));
          throw new Error(`${files[i].name}: ${errMsg(e)}`);
        }
      }
      if (files.length) {
        setFiles([]);
        d = await api.get(d.id);
      }
      if (submit) d = await api.submit(d.id, d.version);
      onSaved(d);
    } catch (e) {
      setErr(errMsg(e));
    } finally {
      setBusy(null);
    }
  };

  const correcting = initial?.stage === "SUBMITTED";
  const label = (text: string, required = false, no?: number) => (
    <label className="text-xs font-medium text-brand-muted">
      {no ? `${no}) ` : ""}{t(text)}{required && <span className="text-signal-red"> *</span>}
    </label>
  );

  return (
    <div className="modal-overlay fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="modal-panel flex max-h-[92vh] w-full max-w-2xl flex-col rounded-xl bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="border-b border-brand-border px-5 py-3.5">
          <div className="text-base font-semibold text-brand-dark">
            {initial ? (correcting ? t("Correct {no}", { no: initial.request_no }) : t("Edit {no}", { no: initial.request_no })) : t("New Advance Payment Request")}
          </div>
          {correcting && initial?.sunil_remarks && (
            <div className="mt-2 rounded-md bg-violet-50 px-3 py-2 text-sm text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">
              <span className="font-semibold">{t("Accounts said:")}</span> {initial.sunil_remarks}
            </div>
          )}
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          <div>
            {label("Supplier PO (optional — fills the form from the PO)")}
            {po && !picking ? (
              <div className="mt-1 flex items-start justify-between gap-2 rounded-md border border-brand-border bg-subtle/50 px-3 py-2">
                <div className="min-w-0 text-sm">
                  <div className="font-medium text-brand-dark">PO {po.supplier_po_no}{po.po_no ? ` · ${po.po_no}` : ""}</div>
                  <div className="text-xs text-brand-muted">
                    {po.supplier_name}{po.customer_name ? ` · ${po.customer_name}` : ""}
                    {po.po_value != null ? ` · ${t("PO value")} ${money(po.po_value)}` : ""}
                  </div>
                </div>
                <div className="flex gap-1">
                  <button className="btn-ghost h-7 px-2 text-xs" onClick={() => setPicking(true)}>{t("Change")}</button>
                  <button className="btn-ghost h-7 px-2 text-xs" title={t("Remove the PO link")}
                          onClick={() => { poChanged.current = true; setPo(null); }}><X size={12} /></button>
                </div>
              </div>
            ) : picking ? (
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
                <button className="btn-ghost h-7 px-2 text-xs" onClick={() => setPicking(false)}>{t("Cancel")}</button>
              </div>
            ) : (
              <div className="mt-1">
                <button className="btn-outline h-8 text-xs" onClick={() => setPicking(true)}>
                  <Search size={12} /> {t("Pick one of your POs")}
                </button>
              </div>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              {label("COMPANY NAME", false, 1)}
              <select className="input mt-1" value={companyName} onChange={(e) => setCompanyName(e.target.value)}>
                <option value="">{t("Choose")}</option>
                {choicesWith(COMPANY_NAMES, companyName).map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              {label("SUPPLIER NAME", true, 2)}
              <input className="input mt-1" value={supplier} disabled={!!po}
                     title={po ? t("Comes from the linked PO") : undefined}
                     onChange={(e) => setSupplier(e.target.value)} />
            </div>
            <div>
              {label("AMOUNT (₹)", true, 3)}
              <input className={`input mt-1 tabular-nums ${amountBad ? "!border-signal-red" : ""}`} inputMode="decimal"
                     placeholder="0.00" value={amount} onChange={(e) => setAmount(e.target.value)} />
              {po?.po_value != null && amt > po.po_value && (
                <div className="mt-1 text-[11px] text-amber-700">{t("More than the PO value ({v}).", { v: money(po.po_value) })}</div>
              )}
            </div>
            <div>
              {label("DELIVERY TIME (DAYS ONLY)", true, 5)}
              <input className="input mt-1" inputMode="numeric" value={days}
                     onChange={(e) => setDays(e.target.value.replace(/[^0-9]/g, ""))} />
            </div>
            <div className="sm:col-span-2 sm:row-start-3">
              {label("MATERIAL DESCRIPTION", true, 4)}
              <textarea className="input mt-1 min-h-[64px]" value={material} onChange={(e) => setMaterial(e.target.value)} />
            </div>
            <div>
              {label("HARIOM PERSON", true, 6)}
              <select className="input mt-1" value={hariom} onChange={(e) => setHariom(e.target.value)}>
                <option value="">{t("Choose")}</option>
                {choicesWith(HARIOM_PEOPLE, hariom).map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </div>
            <div>
              {label("CUSTOMER CONTACT PERSON", true, 7)}
              <input className="input mt-1" value={contact} onChange={(e) => setContact(e.target.value)} />
            </div>
            <div>
              {label("CUSTOMER NAME", true, 8)}
              <select className="input mt-1" value={customer} onChange={(e) => setCustomer(e.target.value)}>
                <option value="">{t("Choose")}</option>
                {choicesWith(CUSTOMER_NAMES, customer).map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              {label("CUSTOMER PO NUMBER", true, 9)}
              <input className="input mt-1" value={customerPo} onChange={(e) => setCustomerPo(e.target.value)} />
            </div>
            <div>
              {label("SALE BILL NUMBER", true, 10)}
              <input className="input mt-1" value={saleBill} onChange={(e) => setSaleBill(e.target.value)} />
            </div>
          </div>
          <div>
            {label("PO / PI ATTACHMENT", true, 11)}
            <AttachmentDropArea onFiles={addFiles} disabled={attachedCount + files.length >= PO_PI_MAX_FILES} className="mt-1">
              <div className="rounded-lg border border-dashed border-brand-border p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-medium uppercase tracking-wide text-brand-muted">{t("Attachments")}</span>
                  {attachedCount + files.length < PO_PI_MAX_FILES && (
                    <AttachButton
                      onFiles={addFiles}
                      className="inline-flex items-center gap-1 rounded-md border border-brand-border px-2 py-1 text-xs hover:bg-subtle"
                    />
                  )}
                </div>
                {attachedCount + files.length === 0 ? (
                  <p className="mt-1 text-xs text-brand-muted">{t("Drop files here or use the paperclip.")}</p>
                ) : (
                  <div className="mt-2 space-y-1.5">
                    {initial?.attachments.map((a) => (
                      <div key={a.id} className="flex items-center gap-1.5 text-sm text-brand-muted">
                        <FileText size={13} className="shrink-0" /> <span className="truncate">{a.filename}</span>
                        <span className="text-[11px]">· {t("attached")}</span>
                      </div>
                    ))}
                    {files.map((f, i) => (
                      <div key={`${f.name}-${i}`} className="flex items-center justify-between gap-2 rounded-md border border-brand-border px-2.5 py-1.5 text-sm">
                        <span className="flex min-w-0 items-center gap-1.5 text-brand-dark">
                          <FileText size={13} className="shrink-0 text-brand-muted" />
                          <span className="truncate">{f.name}</span>
                          <span className="shrink-0 text-[11px] text-brand-muted">{(f.size / 1024 / 1024).toFixed(1)} MB</span>
                        </span>
                        <button className="btn-ghost h-6 px-1.5" title={t("Remove")} onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                          <X size={12} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                <div className="mt-2 text-[11px] text-brand-muted">
                  {t("Up to {n} files, max {mb} MB each: PDF, JPG, PNG, Word or Excel.", { n: PO_PI_MAX_FILES, mb: PO_PI_MAX_MB })}
                </div>
              </div>
            </AttachmentDropArea>
          </div>
          <div className="border-t border-brand-border pt-4">
            {label("Remarks for Accounts")}
            <textarea className="input mt-1 min-h-[56px]" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
          </div>
          {err && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{err}</div>}
        </div>

        <div className="flex flex-wrap justify-end gap-2 border-t border-brand-border px-5 py-3">
          <button className="btn-ghost h-9" onClick={onClose} disabled={busy !== null}>{t("Cancel")}</button>
          <button className="btn-outline h-9" onClick={() => void save(false)} disabled={busy !== null}>
            {busy === "draft" && <Loader2 size={14} className="animate-spin" />} {correcting ? t("Save changes") : t("Save draft")}
          </button>
          <button className="btn-primary h-9" onClick={() => void save(true)} disabled={busy !== null}>
            {busy === "submit" ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}
            {correcting ? t("Save & resubmit") : t("Submit to Accounts")}
          </button>
        </div>
      </div>
    </div>
  );
}
