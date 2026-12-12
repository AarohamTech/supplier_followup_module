"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Inbox,
  Loader2,
  Mail,
  MessagesSquare,
  Package,
  RefreshCcw,
  Search,
  Send,
} from "@/components/icons";

import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import type { AttachmentMeta, PortalMessage, PortalTask } from "@/lib/types";
import {
  AttachButton,
  AttachmentChips,
  AttachmentDropArea,
  PendingAttachments,
} from "@/components/attachments/Attachments";
import { EmailHtmlView } from "@/components/EmailHtmlView";
import { useErrorText, useT } from "@/lib/i18n";
import { humanizeEnum, messageKindChip } from "@/lib/messageLabels";
import { PlainTextWithTables } from "@/lib/plainTextTables";
import { supplierPoNo } from "@/lib/portalPoRefs";

// ─── Normalized PO row shape (works for both EmployeePo and PortalPo) ────────
export interface CommHubPoRow {
  /** Routing / API key (the CRM counter). Never shown when po_ref exists. */
  supplier_po_no: string;
  /** Every counter of this logical PO (deep links may name any of them). */
  supplier_po_nos?: string[];
  /** Vendor PO document number the supplier knows — the displayed PO number. */
  po_ref?: string | null;
  /** Counterparty label — supplier name (employee) or buyer/"Your buyer" (supplier). */
  counterparty: string;
  crm_no?: string | null;
  signal?: string | null;
  material_count?: number | null;
  unread_inbound?: number;
  escalated?: boolean;
}

export interface CommHubAdapter {
  listPos: () => Promise<CommHubPoRow[]>;
  listMessages: (supplierPoNo: string) => Promise<PortalMessage[]>;
  sendMessage: (supplierPoNo: string, body: string, attachmentIds?: number[]) => Promise<PortalMessage>;
  markRead: (supplierPoNo: string) => Promise<{ marked: number }>;
  /** Chat file uploads (drag-drop / paperclip) + the scoped download endpoint. */
  uploadAttachment: (file: File) => Promise<AttachmentMeta>;
  attachmentEndpoint: (id: number) => string;
  /** Optional context-panel data. */
  listMaterials?: (supplierPoNo: string) => Promise<{ material_name: string; signal?: string | null; commitment_date?: string | null }[]>;
  listTasks?: (supplierPoNo: string) => Promise<PortalTask[]>;
  /** Supplier only: addressing for "Open in Outlook" (company inbox + PO subject). */
  outlookCompose?: (supplierPoNo: string) => Promise<{ to: string[]; subject: string }>;
}

const SIGNAL_DOT: Record<string, string> = {
  GREEN: "bg-emerald-500",
  YELLOW: "bg-amber-500",
  RED: "bg-signal-red",
  BLACK: "bg-ink",
};

const SIGNAL_CHIP: Record<string, string> = {
  GREEN: "bg-emerald-50 text-emerald-700",
  YELLOW: "bg-amber-50 text-amber-700",
  RED: "bg-red-50 text-signal-red",
  BLACK: "bg-ink text-white",
};

function fmtTime(value: string | null | undefined, lang: "en" | "mr") {
  if (!value) return "";
  const d = new Date(value);
  if (isNaN(d.getTime())) return "";
  return fmtDateTime(value, lang, { year: false });
}

function EmptyState({ children, icon }: { children: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-10 text-center text-sm text-brand-muted">
      {icon}
      <div>{children}</div>
    </div>
  );
}

export default function PortalCommHub({
  adapter,
  mode,
}: {
  adapter: CommHubAdapter;
  mode: "employee" | "supplier";
}) {
  const { t } = useT();
  const errorText = useErrorText();
  const [pos, setPos] = useState<CommHubPoRow[]>([]);
  const [active, setActive] = useState<string | null>(null);
  // When the workspace is narrow (phones) it shows one pane at a time: the PO
  // list or the open conversation (container queries on .hub-shell, globals.css).
  const [mobilePane, setMobilePane] = useState<"list" | "chat">("list");
  const [messages, setMessages] = useState<PortalMessage[]>([]);
  const [materials, setMaterials] = useState<{ material_name: string; signal?: string | null; commitment_date?: string | null }[]>([]);
  const [poTasks, setPoTasks] = useState<PortalTask[]>([]);
  const [loadingPos, setLoadingPos] = useState(true);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  const [search, setSearch] = useState("");
  const [composer, setComposer] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingFiles, setPendingFiles] = useState<AttachmentMeta[]>([]);
  const [uploadingCount, setUploadingCount] = useState(0);
  const endRef = useRef<HTMLDivElement | null>(null);

  const counterpartyLabel = mode === "employee" ? t("Supplier") : t("Buyer");

  const refreshPos = useCallback(async () => {
    const list = await adapter.listPos();
    setPos(list);
    return list;
  }, [adapter]);

  // Initial load.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await refreshPos();
        if (cancelled) return;
        // Deep-link: ?po=… pre-selects that thread, else first unread/first.
        const wanted =
          typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("po") : null;
        const target =
          (wanted && list.find((p) => p.supplier_po_no === wanted)) ||
          (wanted && list.find((p) => p.supplier_po_nos?.includes(wanted))) ||
          list.find((p) => (p.unread_inbound ?? 0) > 0) ||
          list[0];
        if (target) setActive(target.supplier_po_no);
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoadingPos(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshPos]);

  // Load a thread + context whenever the active PO changes, then mark read.
  useEffect(() => {
    if (!active) {
      setMessages([]);
      setMaterials([]);
      setPoTasks([]);
      return;
    }
    let cancelled = false;
    setLoadingMsgs(true);
    (async () => {
      try {
        const [msgs] = await Promise.all([
          adapter.listMessages(active),
          adapter.listMaterials?.(active).then((m) => !cancelled && setMaterials(m)).catch(() => setMaterials([])),
          adapter.listTasks?.(active).then((t) => !cancelled && setPoTasks(t)).catch(() => setPoTasks([])),
        ]);
        if (cancelled) return;
        setMessages(msgs);
        setError(null);
        // Clear the unread cue and refresh the PO list so the badge disappears.
        try {
          await adapter.markRead(active);
          if (!cancelled) await refreshPos();
        } catch {
          /* non-fatal */
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoadingMsgs(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, adapter]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length, active]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return [...pos]
      .filter(
        (p) =>
          !q ||
          `${p.po_ref ?? ""} ${p.supplier_po_no} ${p.counterparty} ${p.crm_no ?? ""}`.toLowerCase().includes(q),
      )
      .sort((a, b) => {
        // Unread float to the top.
        const au = (a.unread_inbound ?? 0) > 0 ? 1 : 0;
        const bu = (b.unread_inbound ?? 0) > 0 ? 1 : 0;
        if (au !== bu) return bu - au;
        return supplierPoNo(a).localeCompare(supplierPoNo(b));
      });
  }, [pos, search]);

  const activePo = pos.find((p) => p.supplier_po_no === active) ?? null;

  // Outlook addressing for the active PO, fetched up front so a failing
  // endpoint disables the button (with a tooltip) instead of raising a
  // page-level error banner when clicked.
  const [outlook, setOutlook] = useState<{ to: string[]; subject: string } | null>(null);
  const [outlookState, setOutlookState] = useState<"idle" | "loading" | "ready" | "unavailable">("idle");
  useEffect(() => {
    if (!active || !adapter.outlookCompose) {
      setOutlook(null);
      setOutlookState("idle");
      return;
    }
    let cancelled = false;
    setOutlookState("loading");
    adapter
      .outlookCompose(active)
      .then((c) => {
        if (cancelled) return;
        setOutlook(c);
        setOutlookState(c.to.length > 0 ? "ready" : "unavailable");
      })
      .catch(() => {
        if (cancelled) return;
        setOutlook(null);
        setOutlookState("unavailable");
      });
    return () => {
      cancelled = true;
    };
  }, [active, adapter]);

  const send = async () => {
    const body = composer.trim();
    if ((!body && pendingFiles.length === 0) || !active || sending || uploadingCount > 0) return;
    setSending(true);
    try {
      const m = await adapter.sendMessage(
        active,
        body || "(file attached)",
        pendingFiles.map((f) => f.id),
      );
      setMessages((cur) => [...cur, m]);
      setComposer("");
      setPendingFiles([]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  // Open the supplier's own mail app (Outlook etc.) addressed to the company
  // inbox; the mail is read back into this PO thread by the inbox fetcher.
  const openInOutlook = () => {
    if (!active || !outlook || outlookState !== "ready") return;
    const { to, subject } = outlook;
    const body = composer.trim();
    window.location.href =
      `mailto:${encodeURIComponent(to.join(","))}?subject=${encodeURIComponent(subject)}` +
      (body ? `&body=${encodeURIComponent(body)}` : "");
    if (pendingFiles.length > 0) {
      setError(t("Attach your files again in Outlook — they can't be passed over to it."));
    }
  };

  const addFiles = async (files: File[]) => {
    if (!active) return;
    setUploadingCount((n) => n + files.length);
    for (const file of files) {
      try {
        const meta = await adapter.uploadAttachment(file);
        setPendingFiles((cur) => [...cur, meta]);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setUploadingCount((n) => Math.max(0, n - 1));
      }
    }
  };

  return (
    <div className="-mx-4 -my-6 flex h-[calc(100vh-65px)] min-h-0 flex-col bg-brand-surface sm:-m-6 lg:-m-8">
      {/* Header */}
      <header className="flex shrink-0 flex-wrap items-center gap-3 border-b border-brand-border bg-card px-4 py-3 sm:px-6">
        <span className="icon-tile bg-red-50 text-signal-red">
          <MessagesSquare size={17} />
        </span>
        <div className="min-w-0">
          <h1 className="truncate text-base font-semibold text-brand-dark">{t("Communication Hub")}</h1>
          <p className="hidden text-xs text-brand-muted sm:block">
            {mode === "employee"
              ? t("Message suppliers on the purchase orders assigned to you.")
              : t("Message your buyer about any PO. Replies appear here live.")}
          </p>
        </div>
        <div className="relative ml-auto w-full min-w-[200px] max-w-sm flex-1">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t("Search PO or counterparty…")}
            className="input h-9 pl-9"
          />
        </div>
        <button onClick={() => void refreshPos()} className="btn-outline h-9" disabled={loadingPos}>
          {loadingPos ? <Loader2 size={14} className="animate-spin" /> : <RefreshCcw size={14} />}
          <span className="hidden sm:inline">{t("Refresh")}</span>
        </button>
      </header>

      {error && (
        <div className="mx-6 mt-3 rounded-md border border-red-100 bg-red-50 px-3 py-2 text-sm text-signal-red">
          {errorText(error)}
        </div>
      )}

      {/* Workspace */}
      <div data-pane={mobilePane} className="hub-shell flex min-h-0 flex-1 gap-4 overflow-hidden p-3 sm:p-4">
        {/* LEFT — PO list */}
        <aside className="hub-list min-h-0 shrink-0 flex-col overflow-hidden rounded-xl border border-brand-border bg-card shadow-sm">
          <div className="flex items-center justify-between px-4 py-2.5">
            <span className="text-xs font-semibold uppercase tracking-wide text-brand-muted">{t("Purchase Orders")}</span>
            <span className="text-[11px] text-brand-muted">{filtered.length}</span>
          </div>
          <div className="hub-scroll min-h-0 flex-1 overflow-y-auto border-t border-brand-border">
            {loadingPos && pos.length === 0 ? (
              <EmptyState icon={<Loader2 className="animate-spin" size={18} />}>{t("Loading…")}</EmptyState>
            ) : filtered.length === 0 ? (
              <EmptyState icon={<Inbox size={20} />}>{t("No purchase orders found.")}</EmptyState>
            ) : (
              filtered.map((p) => (
                <PoRow
                  key={p.supplier_po_no}
                  p={p}
                  counterpartyLabel={counterpartyLabel}
                  active={p.supplier_po_no === active}
                  onClick={() => {
                    setActive(p.supplier_po_no);
                    setMobilePane("chat");
                  }}
                />
              ))
            )}
          </div>
        </aside>

        {/* CENTER — conversation */}
        <main className="hub-chat min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-brand-border bg-card shadow-sm">
          {activePo ? (
            <>
              <div className="flex items-center gap-2 border-b border-brand-border px-3 py-3 sm:px-5">
                <button
                  type="button"
                  onClick={() => setMobilePane("list")}
                  aria-label={t("Back")}
                  title={t("Back")}
                  className="hub-back -ml-1 h-8 w-8 shrink-0 place-items-center rounded-full text-brand-dark hover:bg-subtle"
                >
                  <ArrowLeft size={18} />
                </button>
                <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${SIGNAL_DOT[(activePo.signal || "").toUpperCase()] ?? "bg-subtle"}`} />
                <h2 className="min-w-0 truncate font-semibold text-brand-dark">
                  PO {supplierPoNo(activePo)}
                  {/* "Your buyer" (supplier mode) is translated; real names pass through unchanged. */}
                  <span className="ml-2 font-normal text-brand-muted">{t(activePo.counterparty)}</span>
                </h2>
                <span className="ml-2 hidden text-xs text-brand-muted md:inline">
                  {t(messages.length === 1 ? "{n} message" : "{n} messages", { n: messages.length })}
                </span>
              </div>

              <div className="hub-scroll min-h-0 flex-1 space-y-6 overflow-y-auto px-3 py-5 sm:px-6 sm:py-6 lg:px-10">
                {loadingMsgs ? (
                  <EmptyState icon={<Loader2 className="animate-spin" size={22} />}>{t("Loading messages…")}</EmptyState>
                ) : messages.length === 0 ? (
                  <EmptyState icon={<MessagesSquare size={22} />}>
                    {t("No messages yet. Start the conversation below.")}
                  </EmptyState>
                ) : (
                  messages.map((m) => (
                    <MessageBubble key={m.id} m={m} attachmentEndpoint={adapter.attachmentEndpoint} />
                  ))
                )}
                <div ref={endRef} />
              </div>

              {/* Composer */}
              <div className="shrink-0 border-t border-brand-border px-3 py-3 sm:px-5">
                <AttachmentDropArea onFiles={(files) => void addFiles(files)}>
                  <div className="relative">
                    <textarea
                      value={composer}
                      onChange={(e) => setComposer(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          void send();
                        }
                      }}
                      placeholder={t("Type your message…  (Enter to send, Shift+Enter for a new line; drop files to attach)")}
                      className={`h-24 w-full resize-none rounded-lg border border-brand-border bg-subtle p-3 ${
                        adapter.outlookCompose ? "sm:pr-44" : "sm:pr-24"
                      } text-sm outline-none focus:border-signal-red/40 focus:bg-card`}
                    />
                    <div className="mt-2 flex items-center justify-end gap-1.5 sm:absolute sm:bottom-3 sm:right-3 sm:mt-0">
                      <AttachButton onFiles={(files) => void addFiles(files)} disabled={sending} />
                      {adapter.outlookCompose && (
                        <button
                          className="inline-flex items-center gap-1 rounded-md border border-brand-border bg-card px-2 py-1.5 text-xs font-medium text-brand-dark hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-card"
                          onClick={openInOutlook}
                          disabled={outlookState !== "ready"}
                          title={
                            outlookState === "ready"
                              ? t("Write this message in Outlook (or your mail app) instead")
                              : outlookState === "loading"
                              ? t("Preparing Outlook…")
                              : t("Outlook is not available for this PO right now — send your message here instead")
                          }
                        >
                          <Mail size={14} /> Outlook
                        </button>
                      )}
                      <button
                        className="rounded-md bg-signal-red p-2 text-white shadow-sm hover:opacity-90 disabled:opacity-50"
                        disabled={(!composer.trim() && pendingFiles.length === 0) || sending || uploadingCount > 0}
                        onClick={() => void send()}
                        title={t("Send message")}
                        aria-label={t("Send message")}
                      >
                        {sending ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />}
                      </button>
                    </div>
                  </div>
                  <PendingAttachments
                    items={pendingFiles}
                    uploading={uploadingCount}
                    onRemove={(id) => setPendingFiles((cur) => cur.filter((f) => f.id !== id))}
                  />
                </AttachmentDropArea>
              </div>
            </>
          ) : (
            <div className="grid flex-1 place-items-center text-brand-muted">
              <div className="text-center">
                <MessagesSquare size={34} className="mx-auto mb-2 opacity-40" />
                <p className="text-sm">{t("Select a purchase order to view the conversation.")}</p>
              </div>
            </div>
          )}
        </main>

        {/* RIGHT — context panel */}
        <aside className="hidden w-[300px] shrink-0 flex-col overflow-hidden rounded-xl border border-brand-border bg-card shadow-sm lg:flex">
          <div className="border-b border-brand-border px-4 py-3">
            <div className="text-sm font-semibold text-brand-dark">{t("Context")}</div>
            <div className="truncate text-[11px] text-brand-muted">
              {activePo ? `PO ${supplierPoNo(activePo)}` : t("No PO selected")}
            </div>
          </div>
          <div className="hub-scroll min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
            {!activePo ? (
              <EmptyState icon={<Inbox size={18} />}>{t("Select a PO to see its details.")}</EmptyState>
            ) : (
              <>
                {/* Materials */}
                <div>
                  <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-brand-muted">
                    <Package size={12} /> {t("Materials ({n})", { n: materials.length || activePo.material_count || 0 })}
                  </div>
                  {materials.length === 0 ? (
                    <div className="text-xs text-brand-muted">{t("No materials on this PO.")}</div>
                  ) : (
                    <div className="space-y-1.5">
                      {materials.map((m, i) => (
                        <div key={i} className="rounded-lg border border-brand-border p-2 text-xs">
                          <div className="flex items-center gap-1.5">
                            <span className={`h-2 w-2 shrink-0 rounded-full ${SIGNAL_DOT[(m.signal || "").toUpperCase()] ?? "bg-subtle"}`} />
                            <span className="truncate font-medium text-brand-dark" title={m.material_name}>{m.material_name}</span>
                          </div>
                          {m.commitment_date && (
                            <div className="mt-0.5 pl-3.5 text-brand-muted">{t("Committed: {date}", { date: m.commitment_date })}</div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Tasks */}
                {adapter.listTasks && (
                  <div>
                    <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-brand-muted">
                      {t("Tasks ({n})", { n: poTasks.length })}
                    </div>
                    {poTasks.length === 0 ? (
                      <div className="text-xs text-brand-muted">{t("No tasks for this PO.")}</div>
                    ) : (
                      <div className="space-y-2">
                        {poTasks.map((task) => {
                          const sig = (task.signal || "").toUpperCase();
                          const done = (task.status || "").toUpperCase() === "DONE";
                          return (
                            <div key={task.id} className={`rounded-lg border border-brand-border bg-card p-2.5 text-xs ${done ? "opacity-60" : ""}`}>
                              <div className="flex items-start gap-2">
                                <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${SIGNAL_DOT[sig] ?? "bg-subtle"}`} />
                                <div className="min-w-0">
                                  <p className={`font-semibold leading-snug ${done ? "text-brand-muted line-through" : "text-brand-dark"}`}>{task.title}</p>
                                  {task.material_name && <p className="mt-0.5 truncate text-[10px] text-brand-muted">{task.material_name}</p>}
                                </div>
                              </div>
                              <div className="mt-1.5 flex items-center justify-between">
                                <span className={`rounded px-1.5 py-0.5 text-[9px] font-bold ${SIGNAL_CHIP[sig] ?? "bg-subtle text-brand-muted"}`}>
                                  {t(task.priority)}
                                </span>
                                <span className="text-[10px] text-brand-muted">{t(humanizeEnum(task.status))}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

function PoRow({
  p,
  active,
  counterpartyLabel,
  onClick,
}: {
  p: CommHubPoRow;
  active: boolean;
  counterpartyLabel: string;
  onClick: () => void;
}) {
  const { t } = useT();
  const sig = (p.signal || "GREEN").toUpperCase();
  const unread = (p.unread_inbound ?? 0) > 0;
  return (
    <button
      onClick={onClick}
      className={`w-full border-b border-brand-border px-4 py-3 text-left transition hover:bg-subtle ${
        active
          ? "bg-red-50/50 ring-1 ring-inset ring-red-100"
          : unread
          ? "border-l-4 border-l-emerald-500 bg-emerald-50/40"
          : ""
      }`}
    >
      <div className="flex items-center gap-2">
        {unread && <span className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" title={t("Unread replies")} />}
        <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${SIGNAL_DOT[sig] ?? "bg-subtle"}`} />
        <span className={`flex-1 truncate text-sm text-brand-dark ${unread ? "font-bold" : "font-medium"}`}>
          PO {supplierPoNo(p)}
        </span>
        {unread && (
          <span className="rounded-full bg-emerald-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
            {(p.unread_inbound ?? 0) > 99 ? "99+" : p.unread_inbound}
          </span>
        )}
        {p.escalated && (
          <span className="rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-bold text-signal-red">{t("Escalated to buyer")}</span>
        )}
      </div>
      <p className={`mt-1 truncate pl-4 text-xs ${unread ? "font-medium text-brand-dark/80" : "text-brand-muted"}`}>
        {counterpartyLabel}: {p.counterparty ? t(p.counterparty) : "—"}
      </p>
    </button>
  );
}

function MessageBubble({
  m,
  attachmentEndpoint,
}: {
  m: PortalMessage;
  attachmentEndpoint: (id: number) => string;
}) {
  // OUTGOING (mine) → right; INCOMING → left.
  const { t, lang } = useT();
  const isMine = m.mine;
  const kind = messageKindChip(m.mail_type);
  return (
    <div className={`flex flex-col ${isMine ? "items-end" : "items-start"}`}>
      <div
        className={`min-w-0 rounded-2xl border p-3 shadow-sm sm:p-4 ${
          // An HTML mail needs its width up front (an iframe alone would size
          // the bubble to the default 300px and squeeze the mail's tables).
          m.body_html ? "w-full" : "max-w-[92%] sm:max-w-[82%]"
        } ${
          isMine
            ? "border-amber-100 bg-amber-50 dark:border-amber-500/20 dark:bg-amber-500/10"
            : "border-brand-border bg-card"
        }`}
      >
        {m.subject && (
          <div className="mb-1 truncate text-xs font-semibold text-brand-dark">{m.subject}</div>
        )}
        {m.body_html ? (
          <EmailHtmlView html={m.body_html} />
        ) : (
          // Older plain-text mails carry pipe tables — rendered as real tables.
          <PlainTextWithTables
            text={m.body}
            className="text-sm leading-relaxed text-brand-dark"
          />
        )}
        <AttachmentChips items={m.attachments} endpointFor={attachmentEndpoint} />
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-brand-muted">
          <span>{fmtTime(m.at, lang)}</span>
          <span>·</span>
          <span>{m.author}</span>
          {m.mail_type && (
            <span className={`rounded px-1.5 py-0.5 font-semibold ${kind.cls}`}>{t(kind.label)}</span>
          )}
        </div>
      </div>
    </div>
  );
}
