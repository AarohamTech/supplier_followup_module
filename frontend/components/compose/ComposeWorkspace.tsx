"use client";

import { useEffect, useId, useMemo, useState } from "react";
import { Loader2, Mail, Save, Send, Sparkles, X } from "@/components/icons";
import PageHeader from "@/components/layout/PageHeader";
import { useT } from "@/lib/i18n";

export interface SupplierContact {
  supplier_name: string;
  to_emails: string[];
  cc_emails: string[];
}

export interface ComposeResult {
  ok: boolean;
  sent: boolean;
  status: string;
  message_id?: number;
  /** Why the immediate send failed (the send worker retries it). */
  error?: string | null;
  will_retry?: boolean;
}

export interface ComposeAdapter {
  /** Whether the Supplier/Customer audience toggle is offered (staff only). */
  allowCustomer: boolean;
  compose: (body: {
    audience: "supplier" | "customer";
    to_emails: string[];
    cc_emails?: string[];
    bcc_emails?: string[];
    subject: string;
    body: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    send: boolean;
  }) => Promise<ComposeResult>;
  composeDraft: (body: {
    audience: "supplier" | "customer";
    instruction: string;
    subject?: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    recipient_name?: string | null;
  }) => Promise<{ body: string; source: "ai" | "template" }>;
  loadSupplierContacts: () => Promise<SupplierContact[]>;
  /** Where the sender can follow delivery (staff: Mail Log). Optional. */
  mailLogHref?: string;
}

const EMAIL_RE = /^[^\s@<>,;"]+@[^\s@<>,;"]+\.[^\s@<>,;"]+$/;

/** Split raw text / stored entries into single addresses. Handles pasted lists
 *  ("a@x.com; b@y.com"), display names ("Name <a@x.com>") and stray separators.
 *  Returns valid addresses (deduped, case-insensitive) and the invalid leftovers. */
export function splitEmails(raw: string | string[]): { valid: string[]; invalid: string[] } {
  const entries = Array.isArray(raw) ? raw : [raw];
  const valid: string[] = [];
  const invalid: string[] = [];
  const seen = new Set<string>();
  for (const entry of entries) {
    for (const part of (entry || "").split(/[;,]+/)) {
      const angled = [...part.matchAll(/<([^<>]+)>/g)].map((m) => m[1]);
      const tokens = angled.length ? angled : part.split(/\s+/);
      for (let tok of tokens) {
        tok = tok.trim().replace(/^mailto:/i, "").replace(/^['"]|['"]$/g, "").replace(/\.$/, "");
        if (!tok) continue;
        if (EMAIL_RE.test(tok)) {
          const key = tok.toLowerCase();
          if (!seen.has(key)) {
            seen.add(key);
            valid.push(tok);
          }
        } else {
          invalid.push(tok);
        }
      }
    }
  }
  return { valid, invalid };
}

export default function ComposeWorkspace({
  adapter,
  title = "Compose Mail",
  description = "Write and send an email to a supplier or customer — delivered in your branded HTML format.",
}: {
  adapter: ComposeAdapter;
  title?: string;
  description?: string;
}) {
  const { t } = useT();
  const [audience, setAudience] = useState<"supplier" | "customer">("supplier");
  const [to, setTo] = useState<string[]>([]);
  const [cc, setCc] = useState<string[]>([]);
  const [bcc, setBcc] = useState<string[]>([]);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [supplierName, setSupplierName] = useState<string | null>(null);
  const [supplierPoNo, setSupplierPoNo] = useState("");
  const [instruction, setInstruction] = useState("");

  const [contacts, setContacts] = useState<SupplierContact[]>([]);
  const [sending, setSending] = useState<false | "send" | "draft">(false);
  const [drafting, setDrafting] = useState(false);
  const [toast, setToast] = useState<{ tone: "ok" | "err"; msg: string } | null>(null);
  // Outcome of the last Send — stays on screen until the next send so a failed
  // delivery is never just a 3-second flash.
  const [lastSend, setLastSend] = useState<{ ok: boolean; text: string } | null>(null);
  // Recipients that came from the supplier picker, so choosing another supplier
  // REPLACES them instead of stacking; addresses typed by hand are kept.
  const [autoTo, setAutoTo] = useState<string[]>([]);
  const [autoCc, setAutoCc] = useState<string[]>([]);

  useEffect(() => {
    adapter
      .loadSupplierContacts()
      .then((rows) =>
        // Email Master entries can hold "a@x.com; b@y.com" in one value — split
        // them so every chip is one deliverable address.
        setContacts(
          rows.map((c) => ({
            ...c,
            to_emails: splitEmails(c.to_emails ?? []).valid,
            cc_emails: splitEmails(c.cc_emails ?? []).valid,
          })),
        ),
      )
      .catch(() => setContacts([]));
  }, [adapter]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), toast.tone === "err" ? 8000 : 3000);
    return () => clearTimeout(id);
  }, [toast]);

  const emailSuggestions = useMemo(() => {
    const set = new Set<string>();
    for (const c of contacts) [...c.to_emails, ...c.cc_emails].forEach((e) => e && set.add(e));
    return [...set];
  }, [contacts]);

  const pickSupplier = (name: string) => {
    const c = contacts.find((x) => x.supplier_name === name);
    setSupplierName(name || null);
    const nextTo = c ? c.to_emails.filter(Boolean) : [];
    const nextCc = c ? c.cc_emails.filter(Boolean) : [];
    const lower = (list: string[]) => new Set(list.map((e) => e.toLowerCase()));
    const prevTo = lower(autoTo);
    const prevCc = lower(autoCc);
    // Drop what the previous supplier added, keep manual entries, add the new set.
    setTo(dedupe([...to.filter((e) => !prevTo.has(e.toLowerCase())), ...nextTo]));
    setCc(dedupe([...cc.filter((e) => !prevCc.has(e.toLowerCase())), ...nextCc]));
    setAutoTo(nextTo);
    setAutoCc(nextCc);
  };

  const canSend = subject.trim() && body.trim() && !sending;

  const runDraft = async () => {
    setDrafting(true);
    try {
      const res = await adapter.composeDraft({
        audience,
        instruction: instruction.trim(),
        subject: subject.trim() || undefined,
        supplier_name: supplierName,
        supplier_po_no: supplierPoNo.trim() || undefined,
        recipient_name: supplierName ?? undefined,
      });
      setBody(res.body);
      setToast({ tone: "ok", msg: res.source === "ai" ? t("HI drafted the email.") : t("Draft ready (template).") });
    } catch (e) {
      setToast({ tone: "err", msg: (e as Error).message });
    } finally {
      setDrafting(false);
    }
  };

  const submit = async (send: boolean) => {
    if (to.length === 0) return setToast({ tone: "err", msg: t("Add at least one recipient.") });
    if (!subject.trim()) return setToast({ tone: "err", msg: t("Subject is required.") });
    if (!body.trim()) return setToast({ tone: "err", msg: t("Message body is required.") });
    setSending(send ? "send" : "draft");
    try {
      const res = await adapter.compose({
        audience,
        to_emails: to,
        cc_emails: cc,
        bcc_emails: bcc,
        subject: subject.trim(),
        body,
        supplier_name: audience === "supplier" ? supplierName : null,
        supplier_po_no: audience === "supplier" ? supplierPoNo.trim() || null : null,
        send,
      });
      if (send) {
        if (res.sent) {
          setToast({ tone: "ok", msg: t("Email sent.") });
          setLastSend({ ok: true, text: t("Email sent to {to}.", { to: to.join(", ") }) });
          setTo([]); setCc([]); setBcc([]); setSubject(""); setBody(""); setInstruction("");
          setSupplierName(null); setSupplierPoNo(""); setAutoTo([]); setAutoCc([]);
        } else {
          // Not delivered yet: the mail stays queued and the send worker retries it.
          const why = res.error ? ` ${t("Reason: {error}", { error: res.error })}` : "";
          setToast({ tone: "err", msg: t("Not sent yet — queued ({status}).", { status: res.status }) });
          setLastSend({
            ok: false,
            text: `${t("The email was not delivered yet. It is queued and will be retried automatically.")}${why}`,
          });
        }
      } else {
        setToast({ tone: "ok", msg: t("Saved as draft.") });
      }
    } catch (e) {
      setToast({ tone: "err", msg: (e as Error).message });
      if (send) setLastSend({ ok: false, text: `${t("The email was not sent.")} ${(e as Error).message}` });
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title={t(title)}
        description={t(description)}
        icon={Mail}
        tone="red"
        actions={
          toast ? (
            <span
              className={`rounded-md px-3 py-1.5 text-xs ${
                toast.tone === "ok" ? "bg-emerald-600 text-white" : "bg-signal-red text-white"
              }`}
            >
              {toast.msg}
            </span>
          ) : null
        }
      />

      <div className="mx-auto max-w-3xl space-y-4 rounded-xl border border-brand-border bg-card p-5 shadow-sm">
        {/* Audience */}
        {adapter.allowCustomer && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold text-brand-muted">{t("To audience")}</span>
            <div className="inline-flex rounded-lg border border-brand-border bg-subtle p-0.5 text-xs font-semibold">
              {(["supplier", "customer"] as const).map((a) => (
                <button
                  key={a}
                  onClick={() => setAudience(a)}
                  className={`rounded-md px-3 py-1.5 capitalize transition ${
                    audience === a ? "bg-card text-signal-red shadow-sm" : "text-brand-muted hover:text-brand-dark"
                  }`}
                >
                  {a === "supplier" ? t("Supplier") : t("Customer")}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Supplier picker + PO (supplier audience) */}
        {audience === "supplier" && (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-brand-muted">
                {t("Load recipients from supplier")}
              </span>
              <select
                value={supplierName ?? ""}
                onChange={(e) => pickSupplier(e.target.value)}
                className="input h-9 w-full text-sm"
              >
                <option value="">{t("Select a supplier…")}</option>
                {contacts.map((c) => (
                  <option key={c.supplier_name} value={c.supplier_name}>
                    {c.supplier_name}
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-brand-muted">
                {t("Link PO No. (optional)")}
              </span>
              <input
                value={supplierPoNo}
                onChange={(e) => setSupplierPoNo(e.target.value)}
                placeholder={t("e.g. 000449")}
                className="input h-9 w-full text-sm"
              />
            </label>
          </div>
        )}

        <ChipField label={t("To")} values={to} onChange={setTo} suggestions={emailSuggestions} required />
        <ChipField label={t("Cc")} values={cc} onChange={setCc} suggestions={emailSuggestions} />
        <ChipField label={t("Bcc")} values={bcc} onChange={setBcc} suggestions={emailSuggestions} />

        <label className="block">
          <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-brand-muted">{t("Subject")}</span>
          <input
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder={t("Subject line")}
            className="input h-9 w-full text-sm"
          />
        </label>

        {/* HI assist */}
        <div className="rounded-lg border border-signal-red/20 bg-red-50/50 p-3">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-signal-red">
            <Sparkles size={14} /> {t("Harmony Intelligence — draft for you")}
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder={t("What should this email say? e.g. request an updated commitment date for PO 000449")}
              className="input h-9 flex-1 text-sm"
            />
            <button onClick={runDraft} disabled={drafting} className="btn-outline h-9 shrink-0">
              {drafting ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
              {t("Draft with HI")}
            </button>
          </div>
        </div>

        <label className="block">
          <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-brand-muted">{t("Message")}</span>
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={10}
            placeholder={t("Write your message… (sent in your branded HTML format)")}
            className="w-full resize-y rounded-lg border border-brand-border bg-subtle px-3 py-2.5 text-sm outline-none focus:border-signal-red/40 focus:bg-card"
          />
        </label>

        {lastSend && (
          <div
            role={lastSend.ok ? "status" : "alert"}
            className={`flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border px-3 py-2 text-xs ${
              lastSend.ok
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-red-200 bg-red-50 text-signal-red"
            }`}
          >
            <span className="min-w-0 flex-1 break-words">{lastSend.text}</span>
            {!lastSend.ok && adapter.mailLogHref && (
              <a href={adapter.mailLogHref} className="shrink-0 font-semibold underline">
                {t("Open Mail Log")}
              </a>
            )}
          </div>
        )}

        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-brand-muted">{t("Delivered as branded HTML via the mail engine.")}</span>
          <div className="flex items-center gap-2">
            <button onClick={() => submit(false)} disabled={!!sending} className="btn-ghost h-9">
              {sending === "draft" ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {t("Save draft")}
            </button>
            <button
              onClick={() => submit(true)}
              disabled={!canSend}
              className="inline-flex h-9 items-center gap-1.5 rounded-md bg-signal-red px-4 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {sending === "send" ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} {t("Send")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function dedupe(list: string[]): string[] {
  return [...new Set(list.filter(Boolean))];
}

function ChipField({
  label,
  values,
  onChange,
  suggestions,
  required,
}: {
  label: string;
  values: string[];
  onChange: (v: string[]) => void;
  suggestions: string[];
  required?: boolean;
}) {
  const { t } = useT();
  const [input, setInput] = useState("");
  const [bad, setBad] = useState(false);
  const listId = useId();

  const add = (raw: string) => {
    if (!raw.trim()) return;
    // Accept pasted lists ("a@x.com; b@y.com") and "Name <a@x.com>" forms.
    const { valid, invalid } = splitEmails(raw);
    if (valid.length) onChange(dedupe([...values, ...valid]));
    // Keep anything unparseable in the box (flagged) instead of silently
    // dropping it — a lost address is how a mail "doesn't go".
    setInput(invalid.join(" "));
    setBad(invalid.length > 0);
  };

  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-brand-muted">
        {label} {required && <span className="text-signal-red">*</span>}
      </span>
      <div
        className={`flex flex-wrap items-center gap-1.5 rounded-lg border bg-subtle px-2 py-1.5 focus-within:border-signal-red/40 focus-within:bg-card ${
          bad ? "border-signal-red" : "border-brand-border"
        }`}
      >
        {values.map((e) => (
          <span key={e} className="inline-flex items-center gap-1 rounded bg-card px-2 py-0.5 text-xs text-brand-dark ring-1 ring-brand-border">
            {e}
            <button type="button" onClick={() => onChange(values.filter((x) => x !== e))} className="text-brand-muted hover:text-signal-red">
              <X size={11} />
            </button>
          </span>
        ))}
        <input
          value={input}
          list={listId}
          onChange={(e) => {
            setInput(e.target.value);
            if (bad) setBad(false);
          }}
          onPaste={(e) => {
            const text = e.clipboardData.getData("text");
            if (/[;,\s]/.test(text.trim())) {
              e.preventDefault();
              add(`${input} ${text}`);
            }
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === "," || e.key === ";") {
              e.preventDefault();
              add(input);
            } else if (e.key === "Backspace" && !input && values.length) {
              onChange(values.slice(0, -1));
            }
          }}
          onBlur={() => add(input)}
          placeholder={values.length ? "" : t("type an email, Enter to add")}
          className="min-w-[12rem] flex-1 bg-transparent px-1 py-0.5 text-sm outline-none"
        />
        <datalist id={listId}>
          {suggestions.map((s) => (
            <option key={s} value={s} />
          ))}
        </datalist>
      </div>
    </label>
  );
}
