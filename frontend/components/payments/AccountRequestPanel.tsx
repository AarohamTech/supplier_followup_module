"use client";

import { useCallback, useEffect, useState } from "react";

import {
  AlertTriangle,
  Ban,
  Check,
  CheckCircle2,
  Loader2,
  MessageSquare,
  RotateCcw,
  ThumbsDown,
  ThumbsUp,
  X,
} from "@/components/icons";
import { accountWorkloadApi } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { CheckKey, PaymentRequestDetail } from "@/lib/types";
import { PaymentsTable } from "./RequesterPayments";
import {
  Attachments,
  CHECK_LABELS,
  Drawer,
  Field,
  History,
  RequestInfo,
  Remark,
  Section,
  StageBadge,
  StatusBadge,
  errMsg,
  isConflict,
  money,
} from "./shared";

type Users = { id: number; name: string }[];

/** Account employee's working panel for one request: verify, decide, pay. */
export default function AccountRequestPanel({ id, accountUsers, refreshKey, onClose, onChanged }: {
  id: number;
  accountUsers: Users;
  /** Bumps when the report's change token moves, so an open panel stays current. */
  refreshKey: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const { t } = useT();
  const [d, setD] = useState<PaymentRequestDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => accountWorkloadApi.get(id).then((x) => { setD(x); return x; }), [id]);
  useEffect(() => {
    load().catch((e) => setErr(errMsg(e)));
  }, [load, refreshKey]);

  /** Run one action with the version we're looking at; a 409 means someone
   *  else acted first — reload and say so instead of overwriting. */
  const act = async (key: string, action: string, body: Record<string, unknown> = {}) => {
    if (!d) return false;
    setBusy(key);
    setErr(null);
    try {
      const next = await accountWorkloadApi.act(d.id, action, { ...body, version: d.version });
      setD(next);
      onChanged();
      return true;
    } catch (e) {
      if (isConflict(e)) {
        await load().catch(() => undefined);
        setErr(`${errMsg(e)} ${t("The latest version is now shown.")}`);
      } else {
        setErr(errMsg(e));
      }
      return false;
    } finally {
      setBusy(null);
    }
  };

  const can = (a: string) => !!d?.allowed_actions.includes(a);

  return (
    <Drawer
      open
      onClose={onClose}
      title={d ? <span className="flex flex-wrap items-center gap-2">{d.request_no} <StageBadge stage={d.stage} /></span> : t("Loading…")}
      subtitle={d ? `${d.requested_by_name ?? ""} · ${d.supplier_name ?? ""} · PO ${d.supplier_po_no} · ${money(d.requested_amount)}` : null}
    >
      {err && (
        <div className="flex items-start gap-2 rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" /> <span>{err}</span>
        </div>
      )}
      {!d ? (
        <div className="py-10 text-center"><Loader2 size={18} className="mx-auto animate-spin text-brand-muted" /></div>
      ) : (
        <>
          {/* ── Status strip + assignment ── */}
          <div className="grid grid-cols-2 gap-3 rounded-lg border border-brand-border bg-card p-4 sm:grid-cols-5">
            <Field label="GST Status"><StatusBadge value={d.gst_status} /></Field>
            <Field label="Verification"><StatusBadge value={d.verification_status} /></Field>
            <Field label="Approval"><StatusBadge value={d.approval_status} /></Field>
            <Field label="Payment"><StatusBadge value={d.payment_status} /></Field>
            <Field label="Assigned To">
              <select
                className="input h-8 py-0 text-xs"
                value={d.assigned_to_user_id ?? ""}
                disabled={!can("assign") || busy !== null}
                onChange={(e) => void act("assign", "assign", { assignee_id: e.target.value ? Number(e.target.value) : null })}
              >
                <option value="">{t("Unassigned")}</option>
                {accountUsers.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                {d.assigned_to_user_id && !accountUsers.some((u) => u.id === d.assigned_to_user_id) && (
                  <option value={d.assigned_to_user_id}>{d.assigned_to_name}</option>
                )}
              </select>
            </Field>
          </div>

          <div className="space-y-2">
            <Remark label="Correction requested" text={d.stage === "CORRECTION_REQUIRED" ? d.correction_remarks : null}
                    by={d.correction_requested_by} at={d.correction_requested_at} tone="violet" />
            <Remark label="Rejection reason" text={d.rejection_reason} by={d.rejected_by} at={d.rejected_at} tone="red" />
            <Remark label="Approval remarks" text={d.approval_remarks} by={d.approved_by} at={d.approved_at} tone="green" />
            <Remark label="Account remarks" text={d.account_remarks} />
            {d.resubmission_count > 0 && (
              <div className="text-xs text-brand-muted">{t("Resubmitted {n} time(s) after correction.", { n: d.resubmission_count })}</div>
            )}
          </div>

          <Section title="Request Information"><RequestInfo d={d} /></Section>

          {/* ── Verification ── */}
          <Section
            title="Verification"
            actions={
              <div className="flex gap-2">
                {can("start_review") && (
                  <button className="btn-outline h-8 text-xs" disabled={busy !== null} onClick={() => void act("start", "start-review")}>
                    {busy === "start" && <Loader2 size={12} className="animate-spin" />} {t("Start review")}
                  </button>
                )}
                {can("mark_verified") && (
                  <button className="btn-dark h-8 text-xs" disabled={busy !== null} onClick={() => void act("verify", "verify")}>
                    {busy === "verify" ? <Loader2 size={12} className="animate-spin" /> : <CheckCircle2 size={12} />}
                    {t("Mark verified")}
                  </button>
                )}
              </div>
            }
          >
            <VerificationFacts d={d} />
            <div className="mt-4 divide-y divide-brand-border rounded-md border border-brand-border">
              {(["supplier", "po", "amount", "documents"] as CheckKey[]).map((k) => (
                <CheckRow
                  key={k}
                  label={CHECK_LABELS[k]}
                  status={d.checks[k].status}
                  remarks={d.checks[k].remarks}
                  by={d.checks[k].by}
                  at={d.checks[k].at}
                  editable={can("check")}
                  busy={busy === `check:${k}`}
                  disabled={busy !== null}
                  onSet={(status, remarks) => act(`check:${k}`, `checks/${k}`, { status, remarks })}
                />
              ))}
              <CheckRow
                label="GST Verification"
                extra={<span className="font-mono text-xs">{d.supplier_gst_number ?? t("No GST number on request")}</span>}
                status={d.gst_status}
                remarks={d.gst_remarks}
                by={d.gst_checked_by}
                at={d.gst_checked_at}
                editable={can("gst")}
                busy={busy === "gst"}
                disabled={busy !== null}
                onSet={(status, remarks) => act("gst", "gst", { status, remarks })}
              />
            </div>
            {d.verified_by && (
              <div className="mt-2 text-xs text-brand-muted">
                {t("Verified by {by} on {at}", { by: d.verified_by, at: fmtDateTime(d.verified_at) })}
              </div>
            )}
          </Section>

          {/* ── Decision ── */}
          {(can("approve") || can("reject") || can("request_correction") || can("reopen")) && (
            <Section title="Approval">
              <Decision d={d} can={can} busy={busy} act={act} />
            </Section>
          )}

          {/* ── Payment ── */}
          {d.approval_status === "APPROVED" && (
            <Section title="Payment Processing">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Field label="Requested Amount">{money(d.requested_amount)}</Field>
                <Field label="Approved Amount"><span className="font-semibold">{money(d.approved_amount)}</span></Field>
                <Field label="Paid Amount">{money(d.paid_amount)}</Field>
                <Field label="Remaining">{money(d.remaining_amount)}</Field>
                <Field label="Payment Date">{d.payment_date ? fmtDate(d.payment_date) : "—"}</Field>
                <Field label="Payment Reference"><span className="font-mono text-xs">{d.payment_reference ?? "—"}</span></Field>
                <Field label="Payment Remarks" wide>{d.payment_remarks ?? "—"}</Field>
              </div>
              {d.payments.length > 0 && <div className="mt-4"><PaymentsTable d={d} /></div>}
              {can("payment") && <PaymentForm d={d} busy={busy} act={act} />}
            </Section>
          )}

          <Section title="Attachments">
            <Attachments
              detail={d}
              kinds={["PO", "SUPPORTING", "PAYMENT"]}
              canUpload={can("upload")}
              uploadKinds={["PO", "SUPPORTING", "PAYMENT"]}
              downloadUrl={(attId) => accountWorkloadApi.downloadUrl(d.id, attId)}
              onUpload={async (kind, file) => {
                await accountWorkloadApi.upload(d.id, kind, file);
                await load();
                onChanged();
              }}
            />
          </Section>

          {can("remark") && (
            <Section title="Add Remarks">
              <ReasonBox
                placeholder={t("Note for the team and the requester (e.g. called supplier, awaiting invoice)")}
                cta={t("Add remark")}
                icon={<MessageSquare size={14} />}
                busy={busy === "remark"}
                disabled={busy !== null}
                onSubmit={(text) => act("remark", "remarks", { remarks: text })}
                alwaysOpen
              />
            </Section>
          )}

          <Section title="Audit History"><History items={d.history} /></Section>
        </>
      )}
    </Drawer>
  );
}

// ── Verification facts pulled live from the PO + supplier master ─────────────
function VerificationFacts({ d }: { d: PaymentRequestDetail }) {
  const { t } = useT();
  const v = d.verification_info;
  if (!v) return null;
  const poValue = v.po?.po_value ?? null;
  const committed = v.other_requests_on_po
    .filter((o) => o.stage !== "REJECTED")
    .reduce((sum, o) => sum + (o.approved_amount ?? o.requested_amount), 0);
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap gap-2">
        <Fact ok={v.supplier_found && v.supplier_active !== false}
              text={v.supplier_found ? (v.supplier_active === false ? t("Supplier is inactive in Supplier Master") : t("Supplier found in Supplier Master")) : t("Supplier not in Supplier Master")} />
        <Fact ok={v.po_found} text={v.po_found ? t("PO found ({n} line(s))", { n: v.po_lines.length }) : t("PO not found in procurement records")} />
        {poValue != null && (
          <Fact ok={d.requested_amount + committed <= poValue + 0.005}
                text={t("PO value {v} · requested {r}{o}", {
                  v: money(poValue), r: money(d.requested_amount),
                  o: committed ? ` · ${t("other requests")} ${money(committed)}` : "",
                })} />
        )}
        <Fact ok={!!d.supplier_gst_number} text={d.supplier_gst_number ? t("GSTIN format valid") : t("No GSTIN given")} />
        <Fact ok={d.attachments.length > 0} text={t("{n} document(s) attached", { n: d.attachments.length })} />
      </div>
      {v.po_lines.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-brand-border">
          <table className="w-full text-xs">
            <thead className="bg-subtle/60">
              <tr className="table-header text-left">
                <th className="px-2 py-1.5">{t("Material")}</th>
                <th className="px-2 py-1.5 text-right">{t("Qty")}</th>
                <th className="px-2 py-1.5 text-right">{t("Rate")}</th>
                <th className="px-2 py-1.5 text-right">{t("Value")}</th>
                <th className="px-2 py-1.5 text-right">{t("Received")}</th>
                <th className="px-2 py-1.5">{t("Receipt")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-brand-border">
              {v.po_lines.map((ln) => (
                <tr key={ln.id}>
                  <td className="px-2 py-1.5">{ln.material_name}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{ln.quantity ?? "—"} {ln.uom ?? ""}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{ln.rate != null ? money(ln.rate) : "—"}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{money(ln.value)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{ln.grn_qty ?? "—"}</td>
                  <td className="px-2 py-1.5">{ln.receipt_status ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {v.other_requests_on_po.length > 0 && (
        <div className="text-xs text-brand-muted">
          {t("Other requests on this PO:")}{" "}
          {v.other_requests_on_po.map((o) => `${o.request_no} (${o.stage.replaceAll("_", " ").toLowerCase()}, ${money(o.approved_amount ?? o.requested_amount)})`).join(" · ")}
        </div>
      )}
    </div>
  );
}

function Fact({ ok, text }: { ok: boolean; text: string }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs ${ok ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-200" : "bg-amber-50 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"}`}>
      {ok ? <Check size={12} /> : <AlertTriangle size={12} />} {text}
    </span>
  );
}

// ── One check row: Verify / Fail (with reason) / Reset ───────────────────────
function CheckRow({ label, extra, status, remarks, by, at, editable, busy, disabled, onSet }: {
  label: string;
  extra?: React.ReactNode;
  status: string;
  remarks: string | null;
  by: string | null;
  at: string | null;
  editable: boolean;
  busy: boolean;
  disabled: boolean;
  onSet: (status: string, remarks?: string | null) => Promise<boolean>;
}) {
  const { t } = useT();
  const [failing, setFailing] = useState(false);
  return (
    <div className="px-3 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm font-medium text-brand-dark">
            {t(label)} <StatusBadge value={status} />
            {busy && <Loader2 size={12} className="animate-spin text-brand-muted" />}
          </div>
          {extra && <div className="mt-0.5">{extra}</div>}
          {(by || remarks) && (
            <div className="mt-0.5 text-xs text-brand-muted">
              {remarks && <span className="text-brand-dark">{remarks} · </span>}
              {by}{at ? ` · ${fmtDateTime(at)}` : ""}
            </div>
          )}
        </div>
        {editable && !failing && (
          <div className="flex gap-1.5">
            {status !== "VERIFIED" && (
              <button className="btn-outline h-7 px-2 text-xs" disabled={disabled} onClick={() => void onSet("VERIFIED")}>
                <Check size={12} /> {t("Verify")}
              </button>
            )}
            {status !== "REJECTED" && (
              <button className="btn-ghost h-7 px-2 text-xs text-signal-red" disabled={disabled} onClick={() => setFailing(true)}>
                <X size={12} /> {t("Fail")}
              </button>
            )}
            {status !== "PENDING" && (
              <button className="btn-ghost h-7 px-2 text-xs" disabled={disabled} onClick={() => void onSet("PENDING")}
                      title={t("Reset to pending")}>
                <RotateCcw size={12} />
              </button>
            )}
          </div>
        )}
      </div>
      {failing && (
        <div className="mt-2">
          <ReasonBox
            placeholder={t("What is wrong?")}
            cta={t("Mark failed")}
            danger
            busy={busy}
            disabled={disabled}
            onCancel={() => setFailing(false)}
            onSubmit={async (text) => {
              const ok = await onSet("REJECTED", text);
              if (ok) setFailing(false);
              return ok;
            }}
          />
        </div>
      )}
    </div>
  );
}

// ── Approve / reject / correction / reopen ────────────────────────────────────
function Decision({ d, can, busy, act }: {
  d: PaymentRequestDetail;
  can: (a: string) => boolean;
  busy: string | null;
  act: (key: string, action: string, body?: Record<string, unknown>) => Promise<boolean>;
}) {
  const { t } = useT();
  const [mode, setMode] = useState<"approve" | "reject" | "correction" | "reopen" | null>(null);
  const [amount, setAmount] = useState(String(d.requested_amount));
  const [remarks, setRemarks] = useState("");

  const amt = Number(amount);
  const amountBad = !Number.isFinite(amt) || amt <= 0 || amt > d.requested_amount;

  return (
    <div className="space-y-3">
      {!mode && (
        <div className="flex flex-wrap gap-2">
          {can("approve") && (
            <button className="btn-primary h-9 !bg-emerald-600 hover:!bg-emerald-700" onClick={() => setMode("approve")}>
              <ThumbsUp size={14} /> {t("Approve")}
            </button>
          )}
          {can("request_correction") && (
            <button className="btn-outline h-9" onClick={() => setMode("correction")}>
              <RotateCcw size={14} /> {t("Request correction")}
            </button>
          )}
          {can("reject") && (
            <button className="btn-outline h-9 text-signal-red" onClick={() => setMode("reject")}>
              <ThumbsDown size={14} /> {t("Reject")}
            </button>
          )}
          {can("reopen") && (
            <button className="btn-outline h-9" onClick={() => setMode("reopen")}>
              <RotateCcw size={14} /> {t("Reopen for review")}
            </button>
          )}
          {!can("approve") && d.stage !== "REJECTED" && d.stage !== "CORRECTION_REQUIRED" && d.approval_status === "PENDING" && (
            <div className="self-center text-xs text-brand-muted">{t("Approval unlocks once every check and GST are verified and the request is marked verified.")}</div>
          )}
        </div>
      )}

      {mode === "approve" && (
        <div className="space-y-2 rounded-md border border-emerald-200 bg-emerald-50/50 p-3 dark:border-emerald-500/30 dark:bg-emerald-500/10">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Approved Amount (₹)")}</label>
              <input className={`input mt-1 tabular-nums ${amountBad ? "!border-signal-red" : ""}`} inputMode="decimal"
                     value={amount} onChange={(e) => setAmount(e.target.value)} />
              <div className="mt-1 text-[11px] text-brand-muted">{t("Requested")}: {money(d.requested_amount)}</div>
            </div>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Approval Remarks")}</label>
              <textarea className="input mt-1 min-h-[60px]" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button className="btn-ghost h-8 text-xs" onClick={() => setMode(null)}>{t("Cancel")}</button>
            <button
              className="btn-primary h-8 !bg-emerald-600 text-xs hover:!bg-emerald-700"
              disabled={amountBad || busy !== null}
              onClick={async () => {
                if (await act("approve", "approve", { approved_amount: amt, remarks: remarks.trim() || null })) setMode(null);
              }}
            >
              {busy === "approve" ? <Loader2 size={12} className="animate-spin" /> : <ThumbsUp size={12} />}
              {t("Approve {amount}", { amount: money(Number.isFinite(amt) ? amt : 0) })}
            </button>
          </div>
        </div>
      )}

      {mode === "reject" && (
        <ReasonBox placeholder={t("Reason for rejection (shown to the requester)")} cta={t("Reject request")} danger
                   icon={<Ban size={12} />} busy={busy === "reject"} disabled={busy !== null} onCancel={() => setMode(null)}
                   onSubmit={async (text) => { const ok = await act("reject", "reject", { reason: text }); if (ok) setMode(null); return ok; }} />
      )}
      {mode === "correction" && (
        <ReasonBox placeholder={t("What must the requester correct?")} cta={t("Send back for correction")}
                   icon={<RotateCcw size={12} />} busy={busy === "correction"} disabled={busy !== null} onCancel={() => setMode(null)}
                   onSubmit={async (text) => { const ok = await act("correction", "correction", { remarks: text }); if (ok) setMode(null); return ok; }} />
      )}
      {mode === "reopen" && (
        <ReasonBox placeholder={t("Why is this rejected request being reopened?")} cta={t("Reopen")}
                   icon={<RotateCcw size={12} />} busy={busy === "reopen"} disabled={busy !== null} onCancel={() => setMode(null)}
                   onSubmit={async (text) => { const ok = await act("reopen", "reopen", { remarks: text }); if (ok) setMode(null); return ok; }} />
      )}
    </div>
  );
}

// ── Payment update form ───────────────────────────────────────────────────────
function PaymentForm({ d, busy, act }: {
  d: PaymentRequestDetail;
  busy: string | null;
  act: (key: string, action: string, body?: Record<string, unknown>) => Promise<boolean>;
}) {
  const { t } = useT();
  const remaining = d.remaining_amount ?? 0;
  const [status, setStatus] = useState<"PAYMENT_INITIATED" | "PARTIALLY_PAID" | "PAID" | "FAILED">(
    d.payment_status === "APPROVED" || d.payment_status === "FAILED" ? "PAYMENT_INITIATED" : "PAID",
  );
  const [amount, setAmount] = useState(String(remaining));
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [reference, setReference] = useState("");
  const [remarks, setRemarks] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (status === "PAID") setAmount(String(remaining));
  }, [status, remaining]);

  const paying = status === "PAID" || status === "PARTIALLY_PAID";
  const amt = Number(amount);
  const amountBad = paying && (!Number.isFinite(amt) || amt <= 0 || amt > remaining + 0.001);

  const submit = async () => {
    setMsg(null);
    if (paying && !reference.trim()) return setMsg(t("Payment reference / transaction ID is required."));
    if (status === "FAILED" && !remarks.trim()) return setMsg(t("Say why the payment failed."));
    const ok = await act("payment", "payment", {
      status,
      amount: paying ? amt : null,
      payment_date: paying ? date : null,
      reference: reference.trim() || null,
      remarks: remarks.trim() || null,
    });
    if (ok) {
      setReference("");
      setRemarks("");
    }
  };

  return (
    <div className="mt-4 space-y-3 rounded-md border border-brand-border bg-subtle/40 p-3">
      <div className="text-xs font-semibold text-brand-muted">{t("Update Payment Status")}</div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label className="text-xs font-medium text-brand-muted">{t("Payment Status")}</label>
          <select className="input mt-1" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
            {d.payment_status !== "PAYMENT_INITIATED" && <option value="PAYMENT_INITIATED">{t("Payment Initiated")}</option>}
            <option value="PARTIALLY_PAID">{t("Partially Paid")}</option>
            <option value="PAID">{t("Paid (full remaining amount)")}</option>
            {d.payment_status !== "FAILED" && <option value="FAILED">{t("Failed")}</option>}
          </select>
        </div>
        {paying && (
          <>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Paid Amount (₹)")}</label>
              <input className={`input mt-1 tabular-nums ${amountBad ? "!border-signal-red" : ""}`} inputMode="decimal"
                     value={amount} disabled={status === "PAID"} onChange={(e) => setAmount(e.target.value)} />
              <div className="mt-1 text-[11px] text-brand-muted">{t("Remaining")}: {money(remaining)}</div>
            </div>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Payment Date")}</label>
              <input type="date" className="input mt-1" value={date} max={new Date().toISOString().slice(0, 10)}
                     onChange={(e) => setDate(e.target.value)} />
            </div>
            <div>
              <label className="text-xs font-medium text-brand-muted">{t("Payment Reference / Transaction ID")} *</label>
              <input className="input mt-1 font-mono" maxLength={128} value={reference} onChange={(e) => setReference(e.target.value)} />
            </div>
          </>
        )}
        <div className="sm:col-span-2">
          <label className="text-xs font-medium text-brand-muted">
            {t("Payment Remarks")}{status === "FAILED" ? " *" : ""}
          </label>
          <textarea className="input mt-1 min-h-[52px]" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
        </div>
      </div>
      {paying && (
        <div className="text-[11px] text-brand-muted">{t("Attach the payment advice under Attachments → Payment Attachment.")}</div>
      )}
      {msg && <div className="text-xs text-signal-red">{msg}</div>}
      <div className="flex justify-end">
        <button className="btn-dark h-9" disabled={busy !== null || amountBad} onClick={() => void submit()}>
          {busy === "payment" && <Loader2 size={14} className="animate-spin" />} {t("Save payment update")}
        </button>
      </div>
    </div>
  );
}

// ── Text box that requires a reason before confirming ─────────────────────────
function ReasonBox({ placeholder, cta, onSubmit, onCancel, busy, disabled, danger, icon, alwaysOpen }: {
  placeholder: string;
  cta: string;
  onSubmit: (text: string) => Promise<boolean>;
  onCancel?: () => void;
  busy: boolean;
  disabled: boolean;
  danger?: boolean;
  icon?: React.ReactNode;
  alwaysOpen?: boolean;
}) {
  const { t } = useT();
  const [text, setText] = useState("");
  return (
    <div className="space-y-2">
      <textarea className="input min-h-[64px]" placeholder={placeholder} value={text} onChange={(e) => setText(e.target.value)}
                autoFocus={!alwaysOpen} />
      <div className="flex justify-end gap-2">
        {onCancel && <button className="btn-ghost h-8 text-xs" onClick={onCancel}>{t("Cancel")}</button>}
        <button
          className={`h-8 text-xs ${danger ? "btn-primary" : "btn-dark"}`}
          disabled={disabled || !text.trim()}
          onClick={async () => {
            if (await onSubmit(text.trim())) setText("");
          }}
        >
          {busy ? <Loader2 size={12} className="animate-spin" /> : icon} {cta}
        </button>
      </div>
    </div>
  );
}
