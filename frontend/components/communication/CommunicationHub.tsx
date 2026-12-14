"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import api from "@/lib/api";
import { useStore } from "@/lib/store";
import { overdueDays } from "@/lib/format";
import { useT } from "@/lib/i18n";
import TaskCreateForm from "@/components/tasks/TaskCreateForm";
import { EmailHtmlView } from "@/components/EmailHtmlView";
import { messageKindChip, messageStatusChip } from "@/lib/messageLabels";
import { PlainTextWithTables, cutQuotedReply, hasPipeTable } from "@/lib/plainTextTables";
import CustomerWorkspace from "@/components/customer-mails/CustomerWorkspace";
import {
  AttachButton,
  AttachmentChips,
  AttachmentDropArea,
  PendingAttachments,
} from "@/components/attachments/Attachments";
import type {
  AttachmentMeta,
  CommHubDashboard,
  CommHubMessage,
  CommHubPO,
  CommHubSupplier,
  CommHubTasksGrouped,
  CommHubThread,
  CommunicationTask,
  CommunicationTaskCreate,
  HiChatMessage,
  OtherMailThread,
  PoFollowupMaterial,
  SupplierMaterialCommitment,
  TaskAssignee,
  TaskPriority,
  TaskSignal,
  TaskStatus,
  ThreadTableRow,
} from "@/lib/types";
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  CheckCircle2,
  ChevronDown,
  Inbox,
  Info,
  Loader2,
  Mail,
  MailCheck,
  Check,
  MessagesSquare,
  MoreHorizontal,
  Pin,
  Star,
  Package,
  Plus,
  RefreshCcw,
  Search,
  Send,
  Sparkles,
  UserPlus,
  X,
} from "@/components/icons";

// ─────────────────────────────────────────────────────────────────────────────
// Hub data adapter — every data dependency the Hub needs, so the same component
// can talk to the admin (/api/communication-hub/*) or the employee-scoped
// (/api/eportal/hub/*) backend. The two backends return BYTE-IDENTICAL shapes,
// so the types below are derived 1:1 from the admin api methods.
// ─────────────────────────────────────────────────────────────────────────────
export interface CommHubAdapter {
  dashboard: () => Promise<CommHubDashboard>;
  suppliers: () => Promise<CommHubSupplier[]>;
  posByName: (supplierName: string) => Promise<CommHubPO[]>;
  posById: (supplierId: number) => Promise<CommHubPO[]>;
  otherMails: typeof api.hubOtherMails;
  thread: typeof api.hubThread;
  markThreadRead: typeof api.hubMarkThreadRead;
  /** Optional: Gmail-style per-user "Mark as unread" (staff hub only). */
  markThreadUnread?: typeof api.hubMarkThreadUnread;
  /** Optional: read / unread toggle on ONE supplier mail (staff hub only). */
  setMessageRead?: typeof api.hubSetMessageRead;
  /** Optional: per-user Important / Pin on ONE mail (staff hub only). */
  setMessageFlags?: typeof api.hubSetMessageFlags;
  importantSuppliers?: typeof api.hubImportantSuppliers;
  tasks: typeof api.hubTasks;
  createTask: typeof api.hubCreateTask;
  updateTask: typeof api.hubUpdateTask;
  aiReply: typeof api.hubAiReply;
  reply: typeof api.hubReply;
  replyOutlook: typeof api.hubReplyOutlook;
  escalate: typeof api.hubEscalate;
  agent: typeof api.hubAgent;
  agentHistory: typeof api.hubAgentHistory;
  agentConfirm: typeof api.hubAgentConfirm;
  agentDismissAction: typeof api.hubAgentDismissAction;
  sendMail: typeof api.hubSendMail;
  assignees: () => Promise<TaskAssignee[]>;
  mentionTargets: () => Promise<TaskAssignee[]>;
  commitments: (params: { supplier_po_no: string; supplier_po_nos?: string; supplier_name?: string }) => Promise<SupplierMaterialCommitment[]>;
  approveMessage: typeof api.approveMessage;
  discardMessage: typeof api.discardMessage;
  /** Chat file uploads (drag-drop / paperclip) + the scoped download endpoint. */
  uploadAttachment: (file: File) => Promise<AttachmentMeta>;
  attachmentEndpoint: (id: number) => string;
}

export interface CommunicationHubProps {
  hub: CommHubAdapter;
  // Whether to expose the Suppliers/Customers toggle + CustomerWorkspace.
  showCustomers?: boolean;
}

// ─────────────────────────────────────────────────────────────────────────────
// Constants
// ─────────────────────────────────────────────────────────────────────────────

const TEMPLATES: { label: string; body: string }[] = [
  {
    label: "Professional",
    body: "Dear Team,\n\nKindly share the latest status on the referenced PO at your earliest convenience.\n\nBest regards,",
  },
  {
    label: "Reminder",
    body: "Dear Team,\n\nThis is a gentle reminder regarding the pending dispatch for the referenced PO. Please share an updated commitment.\n\nRegards,",
  },
  {
    label: "Strong Follow-up",
    body: "Dear Team,\n\nWe have not received an update on the referenced PO despite multiple follow-ups. Please confirm dispatch status today.\n\nRegards,",
  },
  {
    label: "Escalation",
    body: "Dear Team,\n\nThe delay on the referenced PO is now critical and will impact our line. We are escalating this matter to leadership.\n\nRegards,",
  },
];

const SIGNAL_DOT: Record<string, string> = {
  GREEN: "bg-emerald-500",
  YELLOW: "bg-amber-500",
  RED: "bg-signal-red",
  BLACK: "bg-ink",
};

const SIGNAL_LABEL: Record<string, string> = {
  GREEN: "On Track",
  YELLOW: "Reminder",
  RED: "Delayed",
  BLACK: "Critical",
};

const SIGNAL_CHIP: Record<string, string> = {
  GREEN: "bg-emerald-50 text-emerald-700",
  YELLOW: "bg-amber-50 text-amber-700",
  RED: "bg-red-50 text-signal-red",
  BLACK: "bg-ink text-white",
};

const STATUS_GROUPS: { key: TaskStatus; label: string }[] = [
  { key: "TODO", label: "To Do" },
  { key: "WAITING_SUPPLIER", label: "Waiting Supplier" },
  { key: "IN_PROGRESS", label: "In Progress" },
  { key: "DONE", label: "Done" },
];

const PRIORITY_CHIP: Record<TaskPriority, string> = {
  HIGH: "bg-red-100 text-signal-red",
  MEDIUM: "bg-amber-100 text-amber-700",
  LOW: "bg-subtle text-brand-muted",
};

type QueueFilter = "needs_reply" | "unread" | "read" | "important" | "drafts" | "delayed" | "tasks" | "all";

// All / Unread / Read come first (All is the default). Read state never
// changes the order of a list: rows keep their place and only their look
// (bold, dot, badge) changes.
const QUEUE_FILTERS: { key: QueueFilter; label: string; description: string }[] = [
  { key: "all", label: "All", description: "Full supplier queue" },
  { key: "unread", label: "Unread", description: "Suppliers with mail you have not read" },
  { key: "read", label: "Read", description: "Suppliers with no unread mail" },
  { key: "needs_reply", label: "Needs Reply", description: "Drafts, red flags, and open work" },
  { key: "important", label: "Important", description: "Mail you starred as important" },
  { key: "drafts", label: "Drafts", description: "Generated mails waiting to send" },
  { key: "delayed", label: "Delayed", description: "RED and BLACK signals" },
  { key: "tasks", label: "Tasks", description: "Suppliers with open actions" },
];

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────
function signalRank(s: string): number {
  return ({ GREEN: 0, YELLOW: 1, RED: 2, BLACK: 3 } as Record<string, number>)[s] ?? 0;
}

type Translate = ReturnType<typeof useT>["t"];

function relTime(value: string | null | undefined, t: Translate): string {
  if (!value) return "—";
  const d = new Date(value);
  if (isNaN(d.getTime())) return "—";
  const diffMs = Date.now() - d.getTime();
  const min = Math.floor(diffMs / 60000);
  if (min < 1) return t("just now");
  if (min < 60) return t("{n}m ago", { n: min });
  const hr = Math.floor(min / 60);
  if (hr < 24) return t("{n}h ago", { n: hr });
  const day = Math.floor(hr / 24);
  if (day < 30) return t("{n}d ago", { n: day });
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

function fmtTime(value: string | null | undefined): string {
  if (!value) return "";
  const d = new Date(value);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtDueDate(value: string | null | undefined, t: Translate): { text: string; overdue: boolean } {
  if (!value) return { text: t("No due date"), overdue: false };
  const d = new Date(value);
  if (isNaN(d.getTime())) return { text: value, overdue: false };
  const overdue = d.getTime() < Date.now();
  return {
    text: d.toLocaleString("en-IN", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }),
    overdue,
  };
}

function truncate(s: string, n: number) {
  if (!s) return "";
  return s.length > n ? s.slice(0, n) + "…" : s;
}

function toDatetimeLocal(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "cm-123" (a communication_messages row in the thread) → 123, else null.
 *  Used as the task's `source_message_id` so the task carries the mail's
 *  context and attachments. */
function hubMessageId(value: number | string | null | undefined): number | null {
  if (typeof value !== "string") return null;
  const m = /^cm-(\d+)$/.exec(value);
  return m ? Number(m[1]) : null;
}

function numericMailId(value: number | string | null | undefined): number | null {
  return typeof value === "number" ? value : null;
}

function stripTableText(body: string | null | undefined): string {
  if (!body) return "";
  const cleaned: string[] = [];
  let skippingTableBlock = false;

  for (const line of body.split("\n")) {
    const trimmed = line.trim();
    if (/^On .+ wrote:\s*$/i.test(trimmed) || trimmed.startsWith(">") || trimmed === "-----Original Message-----") {
      break;
    }
    if (!trimmed) {
      skippingTableBlock = false;
      cleaned.push("");
      continue;
    }

    const startsTableBlock =
      /^sr\s*no\b/i.test(trimmed) ||
      /^crm\s*no\b/i.test(trimmed) ||
      trimmed.includes("\t") ||
      trimmed.includes("|");

    if (startsTableBlock) {
      if (/please reply by filling/i.test(trimmed) && trimmed.includes("|")) {
        cleaned.push(trimmed.split("|")[0].trim());
      }
      skippingTableBlock = true;
      continue;
    }

    if (skippingTableBlock) {
      continue;
    }

    if (/^[\-: ]+$/.test(trimmed)) {
      continue;
    }

    cleaned.push(line);
  }

  return cleaned
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function fmtTableDate(value: string | null | undefined): string {
  if (!value) return "-";
  const d = new Date(value);
  if (isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function fmtTableQty(value: number | null | undefined): string {
  if (value == null || Number.isNaN(Number(value))) return "-";
  return Number(value).toLocaleString("en-IN", { maximumFractionDigits: 3 });
}

/** Unread / Read filter for PO and no-PO rows; other filters keep every row.
 * A row the user opened or toggled (sticky) always stays. */
function readFilterRow(filter: QueueFilter, sticky: Set<string>) {
  return (key: string, unread: number | undefined) => {
    if (filter !== "unread" && filter !== "read") return true;
    if (sticky.has(key)) return true;
    return filter === "unread" ? (unread || 0) > 0 : (unread || 0) === 0;
  };
}

function supplierMatchesFilter(s: CommHubSupplier, filter: QueueFilter): boolean {
  const signal = (s.highest_signal || "").toUpperCase();
  if (filter === "all") return true;
  if (filter === "unread") return (s.unread_inbound || 0) > 0;
  if (filter === "read") return (s.unread_inbound || 0) === 0;
  if (filter === "important") return false; // decided by the caller (per-user stars)
  if (filter === "drafts") return s.draft_mail_count > 0;
  if (filter === "delayed") return signal === "RED" || signal === "BLACK";
  if (filter === "tasks") return s.task_count > 0;
  return s.draft_mail_count > 0 || s.task_count > 0 || signal === "RED" || signal === "BLACK";
}

function recommendedAction(signal: TaskSignal, draftCount: number, openTasks: number): string {
  if (signal === "BLACK") return "Escalate now";
  if (signal === "RED") return draftCount > 0 ? "Send strong follow-up" : "Generate HI reply";
  if (draftCount > 0) return "Review and send draft";
  if (openTasks > 0) return "Close open actions";
  if (signal === "YELLOW") return "Send reminder";
  return "Monitor";
}

function actionDescription(signal: TaskSignal, t: Translate, lastSubject?: string | null): string {
  if (signal === "BLACK") return t("Critical PO. Create escalation pressure and keep leadership visible.");
  if (signal === "RED") return t("Delayed PO. Push for a firm commitment date before this slips further.");
  if (signal === "YELLOW") return t("Follow up before this becomes late.");
  return lastSubject ? t("Latest thread: {subject}", { subject: lastSubject }) : t("No urgent action detected.");
}

// ─────────────────────────────────────────────────────────────────────────────
// Component
// ─────────────────────────────────────────────────────────────────────────────
export default function CommunicationHub({ hub, showCustomers = false }: CommunicationHubProps) {
  const { t } = useT();
  // ── API-driven state ──
  const [hubKpis, setHubKpis] = useState<CommHubDashboard | null>(null);
  const [supplierList, setSupplierList] = useState<CommHubSupplier[]>([]);
  // Per-user stars: upper-cased supplier name -> count of Important mails.
  const [importantBySupplier, setImportantBySupplier] = useState<Record<string, number>>({});
  const [poList, setPoList] = useState<CommHubPO[]>([]);
  const [thread, setThread] = useState<CommHubThread | null>(null);
  const [taskGroups, setTaskGroups] = useState<CommHubTasksGrouped | null>(null);

  // ── Selection state ──
  const [selectedSupplierName, setSelectedSupplierName] = useState<string | null>(null);
  const [selectedSupplierId, setSelectedSupplierId] = useState<number | null>(null);
  const [selectedProcurementId, setSelectedProcurementId] = useState<number | null>(null);
  // Non-PO "Other Mails": which list the lower panel shows. It's a swap, not a
  // stack — suppliers can have hundreds of POs, so the Other list must replace
  // the PO list rather than sit below it. Plus the loaded list + selected key.
  const [poView, setPoView] = useState<"pos" | "other">("pos");
  const [otherMails, setOtherMails] = useState<OtherMailThread[]>([]);
  const [selectedOtherKey, setSelectedOtherKey] = useState<string | null>(null);

  // ── UI state ──
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Separate boxes: typing a PO number must not empty the supplier list.
  const [search, setSearch] = useState("");
  const [poSearch, setPoSearch] = useState("");
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("all");
  // Rows the user opened or toggled while a filter is on stay listed until the
  // filter changes or the list is refreshed: reading a mail never makes its
  // row vanish (keys: "s:<supplier>", "p:<record id>", "o:<thread key>").
  const [stickyRows, setStickyRows] = useState<Set<string>>(() => new Set());
  const keepRow = useCallback((...keys: string[]) => {
    setStickyRows((cur) => (keys.every((k) => cur.has(k)) ? cur : new Set([...cur, ...keys])));
  }, []);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [headerMatsOpen, setHeaderMatsOpen] = useState(false);
  const [composer, setComposer] = useState("");
  const [sendAsEmail, setSendAsEmail] = useState(true);
  const [replying, setReplying] = useState(false);
  // Files staged on the composer (uploaded immediately, bound on send).
  const [pendingFiles, setPendingFiles] = useState<AttachmentMeta[]>([]);
  const [uploadingCount, setUploadingCount] = useState(0);

  const addFiles = async (files: File[]) => {
    setUploadingCount((n) => n + files.length);
    for (const file of files) {
      try {
        const meta = await hub.uploadAttachment(file);
        setPendingFiles((cur) => [...cur, meta]);
      } catch (e: unknown) {
        pushToast("err", e instanceof Error ? e.message : t("Upload failed"));
      } finally {
        setUploadingCount((n) => Math.max(0, n - 1));
      }
    }
  };
  const [agentBusyThreadId, setAgentBusyThreadId] = useState<number | null>(null);
  // /hi conversation lives in a dedicated right-side chat panel.
  const [hiOpen, setHiOpen] = useState(false);
  const [hiThreads, setHiThreads] = useState<Record<number, HiChatMessage[]>>({});
  const [hiInput, setHiInput] = useState("");
  const hiEndRef = useRef<HTMLDivElement | null>(null);
  const [mentionList, setMentionList] = useState<TaskAssignee[]>([]);
  const [taskAssignees, setTaskAssignees] = useState<TaskAssignee[]>([]);
  const [mentionIdx, setMentionIdx] = useState(0);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const [assignOpen, setAssignOpen] = useState(false);
  const [assignSeed, setAssignSeed] = useState<Partial<CommunicationTaskCreate>>({});
  const [toasts, setToasts] = useState<{ id: number; tone: "ok" | "err"; msg: string }[]>([]);
  const [commitments, setCommitments] = useState<SupplierMaterialCommitment[]>([]);
  const [showMaterials, setShowMaterials] = useState(false);
  const selectPoGroup = useStore((s) => s.selectPoGroup);

  // ── @mention autocomplete (assignable users + recent customers) ──
  useEffect(() => {
    hub.mentionTargets().then(setMentionList).catch(() => setMentionList([]));
  }, [hub]);

  // Clean assignable-user directory for the Create Task pickers (kept separate
  // from mentionList, which may also include customers for @-mentions).
  useEffect(() => {
    hub.assignees().then(setTaskAssignees).catch(() => setTaskAssignees([]));
  }, [hub]);

  // Active "@query" token at the end of the composer (only while typing a /hi command).
  const mentionQuery = useMemo(() => {
    if (!/^\/hi\b/i.test(composer)) return null;
    const m = composer.match(/@([^\s@]*)$/);
    return m ? m[1] : null;
  }, [composer]);

  const mentionMatches = useMemo(() => {
    if (mentionQuery === null) return [];
    const q = mentionQuery.toLowerCase();
    return mentionList
      .filter((a) => !q || a.label.toLowerCase().includes(q) || (a.email ?? "").toLowerCase().includes(q))
      .slice(0, 6);
  }, [mentionQuery, mentionList]);

  useEffect(() => setMentionIdx(0), [mentionQuery]);

  const insertMention = useCallback((label: string) => {
    setComposer((prev) => prev.replace(/@([^\s@]*)$/, `@${label} `));
    // Refocus so the user keeps typing in the textarea.
    requestAnimationFrame(() => composerRef.current?.focus());
  }, []);

  // ── Derived ──
  const activeSupplier = supplierList.find((s) => s.supplier_name === selectedSupplierName) ?? null;
  const activePo = poList.find((p) => p.procurement_record_id === selectedProcurementId) ?? null;
  const activeHiThreadId = activePo?.procurement_record_id ?? null;
  const hiMessages = activeHiThreadId == null ? [] : (hiThreads[activeHiThreadId] ?? []);
  const agentBusy = activeHiThreadId != null && agentBusyThreadId === activeHiThreadId;
  // Non-PO "Other Mails" conversation in focus (no PO selected).
  const inOther = selectedOtherKey !== null;
  const activeOther = otherMails.find((om) => om.thread_key === selectedOtherKey) ?? null;
  const otherSubject =
    activeOther?.subject ?? thread?.messages?.[0]?.subject ?? thread?.non_po_subject ?? t("Other mail");
  const otherSupplierName =
    activeOther?.supplier_name ?? thread?.supplier_name ?? selectedSupplierName ?? "";
  const threadMessages: CommHubMessage[] = thread?.messages ?? [];
  const draftCount = threadMessages.filter((m) => m.sent_status === "DRAFT").length;
  const sentCount = threadMessages.filter((m) => m.sent_status !== "DRAFT").length;
  const threadSignal = (thread?.signal ?? activePo?.signal ?? "GREEN") as TaskSignal;

  // Jump to the latest message whenever the thread loads/changes.
  useEffect(() => {
    if (threadMessages.length) threadEndRef.current?.scrollIntoView({ block: "end" });
  }, [thread, threadMessages.length]);
  const lastMessage = threadMessages[threadMessages.length - 1] ?? null;
  const lastMessageId = numericMailId(lastMessage?.id);

  const contextTasks = useMemo((): CommunicationTask[] => {
    if (!taskGroups) return [];
    return [
      ...(taskGroups.todo || []),
      ...(taskGroups.waiting_supplier || []),
      ...(taskGroups.in_progress || []),
      ...(taskGroups.done || []),
    ];
  }, [taskGroups]);

  const kpis = {
    drafts: hubKpis?.draft_mails ?? 0,
    waiting: hubKpis?.waiting_supplier ?? 0,
    delayed: hubKpis?.delayed_pos ?? 0,
    openTasks: hubKpis?.open_tasks ?? 0,
  };

  // ── Toast helper ──
  const pushToast = useCallback((tone: "ok" | "err", msg: string) => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, tone, msg }]);
    setTimeout(() => setToasts((prev) => prev.filter((x) => x.id !== id)), 3000);
  }, []);

  // ── Search filter (supplier name + last subject) ──
  const filteredSuppliers = useMemo(() => {
    const q = search.trim().toLowerCase();
    return supplierList
      // A supplier the user opened stays listed (sticky) until the next refresh.
      .filter(
        (s) =>
          (queueFilter === "important"
            ? (importantBySupplier[s.supplier_name.toUpperCase()] || 0) > 0
            : supplierMatchesFilter(s, queueFilter)) ||
          s.supplier_name === selectedSupplierName ||
          stickyRows.has(`s:${s.supplier_name}`),
      )
      .filter(
        (s) =>
          !q ||
          s.supplier_name.toLowerCase().includes(q) ||
          (s.last_subject || "").toLowerCase().includes(q),
      )
      .sort((a, b) => {
        // Never by read state: reading a mail must not move its row.
        const priority =
          signalRank((b.highest_signal || "GREEN").toUpperCase()) -
          signalRank((a.highest_signal || "GREEN").toUpperCase());
        if (priority !== 0) return priority;
        if (b.draft_mail_count !== a.draft_mail_count) return b.draft_mail_count - a.draft_mail_count;
        if (b.task_count !== a.task_count) return b.task_count - a.task_count;
        return new Date(b.last_activity_at || 0).getTime() - new Date(a.last_activity_at || 0).getTime();
      });
  }, [supplierList, search, queueFilter, selectedSupplierName, stickyRows, importantBySupplier]);

  // ── Search filter (PO threads of the selected supplier) ──
  // Matches the vendor PO number (2627-002867), the internal counter (005518,
  // with or without the leading #), any counter the thread spans, and material
  // names — so searching a PO number from Orders finds its thread here.
  const filteredPoList = useMemo(() => {
    const q = poSearch.trim().toLowerCase().replace(/^#/, "");
    const byRead = readFilterRow(queueFilter, stickyRows);
    return poList.filter((p) => {
      if (!byRead(`p:${p.procurement_record_id}`, p.unread_inbound)) return false;
      if (!q) return true;
      if ((p.po_ref || "").toLowerCase().includes(q)) return true;
      if ((p.supplier_po_no || "").toLowerCase().includes(q)) return true;
      if ((p.supplier_po_nos || []).some((po) => po.toLowerCase().includes(q))) return true;
      return (p.materials || []).some((m) =>
        (m.material_name || "").toLowerCase().includes(q),
      );
    });
  }, [poList, poSearch, queueFilter, stickyRows]);

  // Mails with no PO number, under the same Unread / Read filter.
  const filteredOtherMails = useMemo(() => {
    const byRead = readFilterRow(queueFilter, stickyRows);
    return otherMails.filter((om) => byRead(`o:${om.thread_key}`, om.unread_inbound));
  }, [otherMails, queueFilter, stickyRows]);

  // ── Data loaders ──
  const loadKpis = useCallback(async () => {
    try {
      setHubKpis(await hub.dashboard());
    } catch {}
  }, [hub]);

  const loadTasks = useCallback(
    async (opts: { supplier_id?: number | null; procurement_record_id?: number | null }) => {
      try {
        const params: Record<string, number> = {};
        if (opts.procurement_record_id != null) params.procurement_record_id = opts.procurement_record_id;
        else if (opts.supplier_id != null) params.supplier_id = opts.supplier_id;
        setTaskGroups(await hub.tasks(params));
      } catch {}
    },
    [hub],
  );

  const loadThread = useCallback(async (procurementRecordId: number) => {
    try {
      setThread(await hub.thread({ procurement_record_id: procurementRecordId }));
    } catch {}
  }, [hub]);

  const loadHiHistory = useCallback(async (procurementRecordId: number) => {
    try {
      const history = await hub.agentHistory(procurementRecordId);
      setHiThreads((prev) => ({ ...prev, [procurementRecordId]: history.messages }));
    } catch {
      // The PO conversation remains usable even if assistant history is unavailable.
    }
  }, [hub]);

  useEffect(() => {
    setHiInput("");
    if (activeHiThreadId != null) void loadHiHistory(activeHiThreadId);
  }, [activeHiThreadId, loadHiHistory]);

  const loadCommitments = useCallback(
    async (supplierName: string, supplierPoNo: string, supplierPoNos?: string[]) => {
      try {
        const rows = await hub.commitments({
          supplier_name: supplierName,
          supplier_po_no: supplierPoNo,
          // The vendor-PO thread can span several recycled CRM counters —
          // fetch commitments captured under any of them.
          ...(supplierPoNos && supplierPoNos.length > 1
            ? { supplier_po_nos: supplierPoNos.join(",") }
            : {}),
        });
        setCommitments(rows);
      } catch {
        setCommitments([]);
      }
    },
    [hub],
  );

  const loadPos = useCallback(
    async (supplierName: string, supplierId: number | null): Promise<CommHubPO[]> => {
      const pos = supplierId != null
        ? await hub.posById(supplierId)
        : await hub.posByName(supplierName);
      setPoList(pos);
      return pos;
    },
    [hub],
  );

  // Clear `n` unread replies from the selected supplier's row locally, instead
  // of re-fetching the whole supplier list (the slowest Hub call) after every
  // thread open. The next full refresh brings the exact server numbers.
  const dropSupplierUnread = useCallback(
    (n: number) => {
      if (!n || n <= 0) return;
      setSupplierList((list) =>
        list.map((s) =>
          s.supplier_name === selectedSupplierName && s.supplier_id === selectedSupplierId
            ? { ...s, unread_inbound: Math.max(0, (s.unread_inbound || 0) - n) }
            : s,
        ),
      );
    },
    [selectedSupplierName, selectedSupplierId],
  );

  const loadOtherMails = useCallback(
    async (supplierName: string | null, supplierId: number | null) => {
      if (!supplierName && supplierId == null) {
        setOtherMails([]);
        return;
      }
      try {
        setOtherMails(
          await hub.otherMails({ supplier_id: supplierId, supplier_name: supplierName }),
        );
      } catch {
        setOtherMails([]);
      }
    },
    [hub],
  );

  // ── Select a non-PO "Other Mails" thread ──
  const handleSelectOther = useCallback(
    async (om: OtherMailThread) => {
      if (om.thread_key === selectedOtherKey) {
        // Already open: a click still marks it read (it may have been marked
        // unread, or a reply arrived while it was open). Nothing reloads.
        const unreadHere = om.unread_inbound || 0;
        const unreadMsgs = thread?.messages?.some((m) => m.unread) ?? false;
        if (unreadHere <= 0 && !unreadMsgs) return;
        try {
          await hub.markThreadRead({
            supplier_id: om.supplier_id ?? selectedSupplierId,
            supplier_name: om.supplier_name ?? selectedSupplierName,
            non_po_subject: om.thread_key,
          });
          setThread((th) => (th ? { ...th, messages: th.messages.map((m) => (m.unread ? { ...m, unread: false } : m)) } : th));
          if (unreadHere > 0) {
            setOtherMails((list) =>
              list.map((x) => (x.thread_key === om.thread_key ? { ...x, unread_inbound: 0 } : x)),
            );
            dropSupplierUnread(unreadHere);
          }
        } catch {
          /* non-fatal */
        }
        return;
      }
      keepRow(`o:${om.thread_key}`);
      setSelectedProcurementId(null);
      setSelectedOtherKey(om.thread_key);
      setThread(null);
      setTaskGroups(null);
      setCommitments([]);
      setDetailsOpen(false);
      setHeaderMatsOpen(false);
      const params = {
        supplier_id: om.supplier_id ?? selectedSupplierId,
        supplier_name: om.supplier_name ?? selectedSupplierName,
        non_po_subject: om.thread_key,
      };
      try {
        setThread(await hub.thread(params));
        // Clear the unread badge for this non-PO thread (only when it has
        // unread replies), refresh the thread list and the supplier's badge.
        const unreadHere = om.unread_inbound || 0;
        try {
          await hub.markThreadRead(params);
          setThread((th) => (th ? { ...th, messages: th.messages.map((m) => (m.unread ? { ...m, unread: false } : m)) } : th));
          if (unreadHere > 0) {
            // Update the row in place (no reload, so nothing moves).
            setOtherMails((list) =>
              list.map((x) => (x.thread_key === om.thread_key ? { ...x, unread_inbound: 0 } : x)),
            );
            dropSupplierUnread(unreadHere);
          }
        } catch {
          /* non-fatal */
        }
      } catch {
        /* non-fatal */
      }
    },
    [selectedOtherKey, selectedSupplierId, selectedSupplierName, hub, dropSupplierUnread, keepRow, thread],
  );

  // ── Select supplier ──
  const handleSelectSupplier = useCallback(
    async (supplierName: string, supplierId: number | null) => {
      if (supplierName === selectedSupplierName) return;
      keepRow(`s:${supplierName}`);
      setSelectedSupplierName(supplierName);
      setSelectedSupplierId(supplierId);
      setSelectedProcurementId(null);
      setSelectedOtherKey(null);
      setOtherMails([]);
      setPoView("pos"); // new supplier → back to its PO list
      setPoSearch("");
      setPoList([]);
      setThread(null);
      setTaskGroups(null);
      try {
        const pos = await loadPos(supplierName, supplierId);
        if (pos.length > 0) {
          const first = pos[0];
          setSelectedProcurementId(first.procurement_record_id);
          await Promise.all([
            loadThread(first.procurement_record_id),
            loadTasks({ procurement_record_id: first.procurement_record_id }),
            loadCommitments(first.supplier_name, first.supplier_po_no, first.supplier_po_nos),
          ]);
        } else {
          await loadTasks({ supplier_id: supplierId });
        }
      } catch {}
    },
    [selectedSupplierName, loadPos, loadThread, loadTasks, loadCommitments, keepRow],
  );

  // ── Select PO ──
  const handleSelectPo = useCallback(
    async (procurementRecordId: number, supplierName?: string, supplierPoNo?: string, supplierPoNos?: string[]) => {
      if (procurementRecordId === selectedProcurementId) {
        // Already open: a click still marks it read (it may have been marked
        // unread, or a reply arrived while it was open). Nothing reloads.
        const unreadHere =
          poList.find((p) => p.procurement_record_id === procurementRecordId)?.unread_inbound ?? 0;
        const unreadMsgs = thread?.messages?.some((m) => m.unread) ?? false;
        if (!supplierPoNo || (unreadHere <= 0 && !unreadMsgs)) return;
        try {
          await hub.markThreadRead({
            supplier_po_no: supplierPoNo,
            procurement_record_id: procurementRecordId,
          });
          setThread((th) => (th ? { ...th, messages: th.messages.map((m) => (m.unread ? { ...m, unread: false } : m)) } : th));
          if (unreadHere > 0) {
            setPoList((list) =>
              list.map((p) => (p.procurement_record_id === procurementRecordId ? { ...p, unread_inbound: 0 } : p)),
            );
            dropSupplierUnread(unreadHere);
          }
        } catch {
          /* non-fatal */
        }
        return;
      }
      keepRow(`p:${procurementRecordId}`);
      setSelectedProcurementId(procurementRecordId);
      setSelectedOtherKey(null);
      setThread(null);
      setCommitments([]);
      try {
        await Promise.all([
          loadThread(procurementRecordId),
          loadTasks({ procurement_record_id: procurementRecordId }),
          supplierName && supplierPoNo
            ? loadCommitments(supplierName, supplierPoNo, supplierPoNos)
            : Promise.resolve(),
        ]);
        // Clear WhatsApp-style unread badge for this PO and refresh the PO list
        // so the counter disappears in the sidebar.
        const unreadHere =
          poList.find((p) => p.procurement_record_id === procurementRecordId)?.unread_inbound ?? 0;
        if (supplierPoNo) {
          try {
            await hub.markThreadRead({
              supplier_po_no: supplierPoNo,
              procurement_record_id: procurementRecordId,
            });
            // Opened = read: every mail box in the conversation shows "Read".
            setThread((th) => (th ? { ...th, messages: th.messages.map((m) => (m.unread ? { ...m, unread: false } : m)) } : th));
            if (unreadHere > 0) {
              // Update the row in place (no reload, so nothing moves).
              setPoList((list) =>
                list.map((p) => (p.procurement_record_id === procurementRecordId ? { ...p, unread_inbound: 0 } : p)),
              );
            }
            // Clear the supplier's unread dot/badge too (locally, no full reload).
            dropSupplierUnread(unreadHere);
          } catch {
            /* non-fatal */
          }
        }
      } catch {}
    },
    [
      selectedProcurementId,
      loadThread,
      loadTasks,
      loadCommitments,
      loadPos,
      selectedSupplierName,
      selectedSupplierId,
      hub,
      poList,
      dropSupplierUnread,
      keepRow,
      thread,
    ],
  );

  // ── Gmail-style Read / Unread toggle for the open thread (this user only) ──
  const canToggleRead = Boolean(hub.markThreadUnread);
  const openThreadUnread = inOther ? (activeOther?.unread_inbound ?? 0) : (activePo?.unread_inbound ?? 0);
  const [readBusy, setReadBusy] = useState(false);
  const handleToggleRead = useCallback(async () => {
    if (!hub.markThreadUnread || readBusy) return;
    const params = inOther
      ? {
          supplier_id: activeOther?.supplier_id ?? selectedSupplierId,
          supplier_name: activeOther?.supplier_name ?? selectedSupplierName,
          non_po_subject: selectedOtherKey,
        }
      : activePo
        ? { supplier_po_no: activePo.supplier_po_no, procurement_record_id: activePo.procurement_record_id }
        : null;
    if (!params) return;
    const wasUnread = openThreadUnread;
    setReadBusy(true);
    try {
      if (wasUnread > 0) {
        await hub.markThreadRead(params);
        dropSupplierUnread(wasUnread);
        pushToast("ok", t("Marked as read"));
      } else {
        await hub.markThreadUnread(params);
        // The selected supplier's row turns unread (bold + badge) again.
        setSupplierList((list) =>
          list.map((s) =>
            s.supplier_name === selectedSupplierName && s.supplier_id === selectedSupplierId
              ? { ...s, unread_inbound: (s.unread_inbound || 0) + 1 }
              : s,
          ),
        );
        pushToast("ok", t("Marked as unread"));
      }
      // Update the open row in place (no reload, so nothing moves). Mark
      // unread flags the thread's latest supplier mail: 1 unread.
      const nowUnread = wasUnread > 0 ? 0 : 1;
      if (inOther) {
        keepRow(`o:${selectedOtherKey}`);
        setOtherMails((list) =>
          list.map((x) => (x.thread_key === selectedOtherKey ? { ...x, unread_inbound: nowUnread } : x)),
        );
      } else if (activePo) {
        keepRow(`p:${activePo.procurement_record_id}`);
        setPoList((list) =>
          list.map((p) =>
            p.procurement_record_id === activePo.procurement_record_id ? { ...p, unread_inbound: nowUnread } : p,
          ),
        );
      }
      // Refresh each mail box's Read / Unread label.
      try {
        setThread(await hub.thread(params));
      } catch {
        /* non-fatal */
      }
    } catch {
      pushToast("err", t("Could not update read status"));
    } finally {
      setReadBusy(false);
    }
  }, [
    hub, readBusy, inOther, activeOther, activePo, selectedSupplierId, selectedSupplierName,
    selectedOtherKey, openThreadUnread, dropSupplierUnread, pushToast, t, keepRow,
  ]);

  // ── Read / Unread on ONE supplier mail (this user only) ──
  const handleToggleMessageRead = useCallback(
    async (mail: CommHubMessage) => {
      const id = hubMessageId(mail.id);
      if (!hub.setMessageRead || id == null || mail.unread == null) return;
      const makeRead = Boolean(mail.unread);
      const delta = makeRead ? -1 : 1;
      try {
        await hub.setMessageRead(id, makeRead);
        setThread((th) =>
          th ? { ...th, messages: th.messages.map((m) => (m.id === mail.id ? { ...m, unread: !makeRead } : m)) } : th,
        );
        // Keep the badges in the list in step, without a full reload.
        const bump = (n: number | undefined) => Math.max(0, (n || 0) + delta);
        if (inOther) {
          keepRow(`o:${selectedOtherKey}`);
          setOtherMails((list) =>
            list.map((om) => (om.thread_key === selectedOtherKey ? { ...om, unread_inbound: bump(om.unread_inbound) } : om)),
          );
        } else if (activePo) {
          keepRow(`p:${activePo.procurement_record_id}`);
          setPoList((list) =>
            list.map((p) =>
              p.procurement_record_id === activePo.procurement_record_id ? { ...p, unread_inbound: bump(p.unread_inbound) } : p,
            ),
          );
        }
        setSupplierList((list) =>
          list.map((s) =>
            s.supplier_name === selectedSupplierName && s.supplier_id === selectedSupplierId
              ? { ...s, unread_inbound: bump(s.unread_inbound) }
              : s,
          ),
        );
      } catch {
        pushToast("err", t("Could not update read status"));
      }
    },
    [hub, inOther, activePo, selectedOtherKey, selectedSupplierName, selectedSupplierId, pushToast, t, keepRow],
  );

  // ── Important / Pin on ONE mail (this user only) ──
  const handleSetFlags = useCallback(
    async (mail: CommHubMessage, flags: { important?: boolean; pinned?: boolean }) => {
      const id = hubMessageId(mail.id);
      if (!hub.setMessageFlags || id == null) return;
      try {
        const res = await hub.setMessageFlags(id, flags);
        setThread((th) =>
          th
            ? { ...th, messages: th.messages.map((m) => (m.id === mail.id ? { ...m, important: res.important, pinned: res.pinned } : m)) }
            : th,
        );
        if (flags.important !== undefined && Boolean(mail.important) !== res.important) {
          const key = (mail.supplier_name || selectedSupplierName || "").toUpperCase();
          if (key) {
            setImportantBySupplier((map) => ({ ...map, [key]: Math.max(0, (map[key] || 0) + (res.important ? 1 : -1)) }));
          }
        }
      } catch {
        pushToast("err", t("Could not update this mail"));
      }
    },
    [hub, selectedSupplierName, pushToast, t],
  );

  // ── Full refresh ──
  const loadAll = useCallback(async () => {
    setStickyRows(new Set()); // a refresh re-applies the filter
    setLoading(true);
    setError(null);
    try {
      const [, suppliers, important] = await Promise.all([
        loadKpis(),
        hub.suppliers(),
        hub.importantSuppliers ? hub.importantSuppliers().catch(() => []) : Promise.resolve([]),
      ]);
      setSupplierList(suppliers);
      setImportantBySupplier(Object.fromEntries(important.map((r) => [r.supplier_name.toUpperCase(), r.important])));
      if (suppliers.length > 0) {
        const first = suppliers[0];
        setSelectedSupplierName(first.supplier_name);
        setSelectedSupplierId(first.supplier_id);
        const pos = await loadPos(first.supplier_name, first.supplier_id);
        if (pos.length > 0) {
          const firstPo = pos[0];
          setSelectedProcurementId(firstPo.procurement_record_id);
          await Promise.all([
            loadThread(firstPo.procurement_record_id),
            loadTasks({ procurement_record_id: firstPo.procurement_record_id }),
            loadCommitments(firstPo.supplier_name, firstPo.supplier_po_no, firstPo.supplier_po_nos),
          ]);
        } else {
          await loadTasks({ supplier_id: first.supplier_id });
        }
      }
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Unable to load communication data. Retry.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [loadKpis, loadPos, loadThread, loadTasks, loadCommitments, hub]);

  // Suppliers (PO threads) vs Customers (customer inbox) — one Hub, two sources.
  // Customers are only available when the consuming surface enables them.
  const [source, setSource] = useState<"suppliers" | "customers">("suppliers");
  useEffect(() => {
    if (showCustomers && new URLSearchParams(window.location.search).get("source") === "customers") {
      setSource("customers");
    }
  }, [showCustomers]);

  useEffect(() => {
    if (source === "suppliers") void loadAll();
  }, [loadAll, source]);

  // Lazy-load the active supplier's non-PO "Other Mails" when its tab is active.
  useEffect(() => {
    if (source === "suppliers" && poView === "other" && selectedSupplierName) {
      void loadOtherMails(selectedSupplierName, selectedSupplierId);
    }
  }, [source, poView, selectedSupplierName, selectedSupplierId, loadOtherMails]);

  useEffect(() => {
    const handleMailHistoryUpdated = () => {
      void (async () => {
        await loadKpis();
        if (selectedSupplierName) {
          await loadPos(selectedSupplierName, selectedSupplierId);
        }
        if (selectedProcurementId != null) {
          await Promise.all([
            loadThread(selectedProcurementId),
            loadTasks({ procurement_record_id: selectedProcurementId }),
            activePo?.supplier_po_no
              ? loadCommitments(activePo.supplier_name, activePo.supplier_po_no, activePo.supplier_po_nos)
              : Promise.resolve(),
          ]);
        } else if (selectedSupplierId != null) {
          await loadTasks({ supplier_id: selectedSupplierId });
        }
      })();
    };

    window.addEventListener("mail-history-updated", handleMailHistoryUpdated);
    return () => {
      window.removeEventListener("mail-history-updated", handleMailHistoryUpdated);
    };
  }, [
    activePo?.supplier_name,
    activePo?.supplier_po_no,
    loadCommitments,
    loadKpis,
    loadPos,
    loadTasks,
    loadThread,
    selectedProcurementId,
    selectedSupplierId,
    selectedSupplierName,
  ]);

  // ── Actions ──
  const openAssign = (seed: Partial<CommunicationTaskCreate>) => {
    setAssignSeed(seed);
    setAssignOpen(true);
  };

  const handleCreateTask = async (payload: CommunicationTaskCreate) => {
    try {
      const created = await hub.createTask(payload);
      pushToast("ok", t("Task assigned to {name}", { name: created.assigned_to ?? "—" }));
      setAssignOpen(false);
      if (selectedProcurementId != null) {
        await loadTasks({ procurement_record_id: selectedProcurementId });
      } else if (selectedSupplierId != null) {
        await loadTasks({ supplier_id: selectedSupplierId });
      }
      await loadKpis();
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Failed to create task"));
    }
  };

  const handleToggleDone = async (task: CommunicationTask) => {
    try {
      const next: TaskStatus = task.status === "DONE" ? "TODO" : "DONE";
      await hub.updateTask(task.id, { status: next });
      if (selectedProcurementId != null) {
        await loadTasks({ procurement_record_id: selectedProcurementId });
      } else if (selectedSupplierId != null) {
        await loadTasks({ supplier_id: selectedSupplierId });
      }
      pushToast("ok", next === "DONE" ? t("Task closed") : t("Task reopened"));
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Failed to update task"));
    }
  };

  const handleEscalate = async () => {
    if (!activePo) return;
    try {
      await hub.escalate(activePo.procurement_record_id);
      pushToast("ok", t("Escalation triggered. Draft mail + task created."));
      await Promise.all([
        loadThread(activePo.procurement_record_id),
        loadTasks({ procurement_record_id: activePo.procurement_record_id }),
        loadKpis(),
      ]);
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Escalation failed"));
    }
  };

  const handleSendMailNow = async () => {
    if (!activePo) return;
    const targetId = lastMessageId;
    if (!targetId) {
      pushToast("err", t("No mail draft available to send."));
      return;
    }
    try {
      const result = await hub.sendMail(targetId);
      const sendResult = result?.send_result || {};
      const enabled = sendResult.enabled !== false;
      if (!enabled) {
        pushToast("err", t("SMTP disabled: {reason}", { reason: sendResult.reason || t("check settings") }));
      } else {
        const summary = sendResult.results?.[0] || {};
        const status = summary.status || "QUEUED";
        pushToast(
          status === "SENT" ? "ok" : "err",
          status === "SENT"
            ? t("Mail dispatched via SMTP.")
            : `${t("Mail status: {status}", { status })}${summary.error ? ` — ${summary.error}` : ""}`,
        );
      }
      await Promise.all([
        loadThread(activePo.procurement_record_id),
        loadKpis(),
      ]);
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Send mail failed"));
    }
  };

  const handleAiReply = async () => {
    if (!activePo) return;
    try {
      const result = await hub.aiReply(activePo.procurement_record_id);
      setComposer(result.body);
      pushToast("ok", t("HI reply generated"));
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("HI reply failed"));
    }
  };

  const handleAgent = async (message: string) => {
    if (!activePo || agentBusyThreadId !== null) return;
    const po = activePo;
    const threadId = po.procurement_record_id;
    setHiOpen(true);
    setHiThreads((prev) => ({
      ...prev,
      [threadId]: [...(prev[threadId] ?? []), { role: "user", text: message }],
    }));
    setAgentBusyThreadId(threadId);
    try {
      const res = await hub.agent({
        message,
        supplier_id: po.supplier_id,
        procurement_record_id: threadId,
        supplier_po_no: po.supplier_po_no,
      });
      setHiThreads((prev) => ({
        ...prev,
        [threadId]: res.messages ?? [
          ...(prev[threadId] ?? []),
          { role: "assistant", text: res.reply || t("(no response)"), actions: res.pending_actions ?? [] },
        ],
      }));
    } catch (e: unknown) {
      setHiThreads((prev) => ({
        ...prev,
        [threadId]: [
          ...(prev[threadId] ?? []),
          { role: "assistant", text: e instanceof Error ? e.message : t("HI agent could not respond.") },
        ],
      }));
    } finally {
      setAgentBusyThreadId((current) => current === threadId ? null : current);
    }
  };

  // The right-panel's own follow-up input (no /hi prefix needed there).
  const sendHi = () => {
    const text = hiInput.trim();
    if (!text || agentBusy || !activePo) return;
    setHiInput("");
    void handleAgent(text);
  };

  const confirmAgentAction = async (msgIndex: number, actionIndex: number) => {
    const action = hiMessages[msgIndex]?.actions?.[actionIndex];
    if (!action || activeHiThreadId == null) return;
    const threadId = activeHiThreadId;
    try {
      await hub.agentConfirm({
        action_type: action.type,
        id: (action.message_id ?? action.subscription_id) as number,
      });
      pushToast("ok", action.type === "draft" ? t("Sent") : t("Confirmed"));
      setHiThreads((prev) => ({
        ...prev,
        [threadId]: (prev[threadId] ?? []).map((m, i) =>
          i === msgIndex ? { ...m, actions: (m.actions ?? []).filter((_, j) => j !== actionIndex) } : m,
        ),
      }));
      if (activePo) await loadThread(activePo.procurement_record_id);
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Confirm failed"));
    }
  };

  const dismissAgentAction = async (msgIndex: number, actionIndex: number) => {
    const message = hiMessages[msgIndex];
    const action = message?.actions?.[actionIndex];
    if (!message || !action || activeHiThreadId == null) return;
    const actionId = action.message_id ?? action.subscription_id;
    try {
      if (message.id != null && actionId != null) {
        await hub.agentDismissAction({
          chat_message_id: message.id,
          action_type: action.type,
          id: actionId,
        });
      }
      const threadId = activeHiThreadId;
      setHiThreads((prev) => ({
        ...prev,
        [threadId]: (prev[threadId] ?? []).map((m, i) =>
          i === msgIndex ? { ...m, actions: (m.actions ?? []).filter((_, j) => j !== actionIndex) } : m,
        ),
      }));
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Could not dismiss action"));
    }
  };

  // Keep the HI chat scrolled to the latest message.
  useEffect(() => {
    if (hiOpen) hiEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [hiMessages, agentBusy, hiOpen]);

  const handleSendReply = async () => {
    const text = composer.trim() || (pendingFiles.length ? "(file attached)" : "");
    if (!text || replying || uploadingCount > 0) return;
    if (!activePo && !inOther) return;
    const attachmentIds = pendingFiles.map((f) => f.id);

    // Non-PO "Other Mails" reply — threads under the supplier's no-PO conversation.
    if (inOther) {
      if (/^\/hi\b/i.test(text)) {
        pushToast("err", t("The HI agent isn't available on non-PO mails yet."));
        return;
      }
      if (!selectedOtherKey) return;
      const params = {
        supplier_id: thread?.supplier_id ?? selectedSupplierId,
        supplier_name: thread?.supplier_name ?? selectedSupplierName,
        non_po_subject: selectedOtherKey,
      };
      setReplying(true);
      try {
        const res = await hub.reply({ ...params, body: text, send_email: sendAsEmail, attachment_ids: attachmentIds });
        setComposer("");
        setPendingFiles([]);
        if (res.no_email_on_file) {
          pushToast("ok", t("Saved (no email on file — add one in Email Master)"));
        } else if (res.channel === "email") {
          pushToast("ok", res.sent ? t("Sent by email") : t("Queued for email"));
        } else {
          pushToast("ok", t("Saved"));
        }
        try {
          setThread(await hub.thread(params));
        } catch {
          /* non-fatal */
        }
      } catch (e: unknown) {
        pushToast("err", e instanceof Error ? e.message : t("Send failed"));
      } finally {
        setReplying(false);
      }
      return;
    }

    if (!activePo) return;
    // /hi → route to the HI agent instead of posting a supplier message.
    if (/^\/hi\b/i.test(text)) {
      const message = text.replace(/^\/hi\b/i, "").trim() || "help";
      setComposer("");
      await handleAgent(message);
      return;
    }
    setReplying(true);
    try {
      const res = await hub.reply({
        procurement_record_id: activePo.procurement_record_id,
        supplier_po_no: activePo.supplier_po_no,
        supplier_id: activePo.supplier_id,
        supplier_name: activePo.supplier_name,
        body: text,
        send_email: sendAsEmail,
        attachment_ids: attachmentIds,
      });
      setComposer("");
      setPendingFiles([]);
      if (res.no_email_on_file) {
        pushToast("ok", t("Posted to supplier portal (no email on file — add one in Email Master)"));
      } else if (res.channel === "email") {
        pushToast("ok", res.sent ? t("Sent by email + portal") : t("Queued for email + posted to portal"));
      } else {
        pushToast("ok", t("Posted to supplier portal"));
      }
      await loadThread(activePo.procurement_record_id);
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Send failed"));
    } finally {
      setReplying(false);
    }
  };

  // "Send by Outlook": log the reply server-side, then open the user's own mail
  // client with a prefilled compose (they press Send in Outlook themselves).
  const handleOutlookReply = async () => {
    const text = composer.trim();
    if (!text || replying) return;
    if (!activePo && !inOther) return;
    if (/^\/hi\b/i.test(text)) return;
    const params = activePo
      ? {
          procurement_record_id: activePo.procurement_record_id,
          supplier_po_no: activePo.supplier_po_no,
          supplier_id: activePo.supplier_id,
          supplier_name: activePo.supplier_name,
        }
      : {
          supplier_id: thread?.supplier_id ?? selectedSupplierId,
          supplier_name: thread?.supplier_name ?? selectedSupplierName,
          non_po_subject: selectedOtherKey,
        };
    setReplying(true);
    try {
      const res = await hub.replyOutlook({
        ...params,
        body: text,
        attachment_ids: pendingFiles.map((f) => f.id),
      });
      const qs = [
        res.cc?.length ? `cc=${encodeURIComponent(res.cc.join(","))}` : null,
        `subject=${encodeURIComponent(res.subject)}`,
        `body=${encodeURIComponent(res.body)}`,
      ].filter(Boolean).join("&");
      window.location.href = `mailto:${encodeURIComponent((res.to || []).join(","))}?${qs}`;
      setComposer("");
      if (pendingFiles.length) {
        pushToast("ok", t("Opened in Outlook — attach the files there too (they stay on the portal copy)"));
      } else {
        pushToast("ok", t("Opened in Outlook — press Send there"));
      }
      setPendingFiles([]);
      if (activePo) await loadThread(activePo.procurement_record_id);
    } catch (e: unknown) {
      pushToast("err", e instanceof Error ? e.message : t("Could not open Outlook"));
    } finally {
      setReplying(false);
    }
  };

  const onPoMail = () => {
    if (!activePo) return;
    selectPoGroup({ supplier_name: activePo.supplier_name, supplier_po_no: activePo.supplier_po_no });
  };

  const seedAssign = () =>
    openAssign({
      supplier_name: activeSupplier?.supplier_name ?? null,
      supplier_po_no: activePo?.supplier_po_no ?? null,
      procurement_record_id: activePo?.procurement_record_id ?? null,
      linked_mail_id: lastMessageId,
      source_message_id: hubMessageId(lastMessage?.id),
    });

  const seedReminder = () => {
    if (!activePo || !activeSupplier) return seedAssign();
    openAssign({
      title: `Reminder: PO ${activePo.po_ref ?? activePo.supplier_po_no}`,
      supplier_name: activeSupplier.supplier_name,
      supplier_po_no: activePo.supplier_po_no,
      procurement_record_id: activePo.procurement_record_id,
      linked_mail_id: lastMessageId,
      source_message_id: hubMessageId(lastMessage?.id),
      task_source: "SUPPLIER",
      reminder_at: new Date(Date.now() + 86400000).toISOString(),
    });
  };

  // ── Chat-layout UI state (presentation only; no data is loaded here) ──
  // The selected supplier's row drops down to its POs; clicking it again folds it.
  const [collapsedSupplier, setCollapsedSupplier] = useState<string | null>(null);
  // The right panel slides; keep the last panel's content on screen while it closes.
  const panelKind: "hi" | "details" | null = hiOpen ? "hi" : detailsOpen ? "details" : null;
  const lastPanelRef = useRef<"hi" | "details">("details");
  if (panelKind) lastPanelRef.current = panelKind;
  const shownPanel = panelKind ?? lastPanelRef.current;
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    if (panelKind) el.removeAttribute("inert");
    else el.setAttribute("inert", "");
  }, [panelKind]);

  const noPo = !activePo || !activeSupplier;
  // When the Hub itself is narrow (phones, or a tablet next to the app sidebar)
  // it shows one pane at a time: the chat list, or the open conversation. The
  // breakpoints are container queries on the Hub's own width (.hub-shell in
  // globals.css), so the app's sidebar is accounted for.
  const [mobilePane, setMobilePane] = useState<"list" | "chat">("list");
  const mobileBack = (
    <button
      type="button"
      onClick={() => setMobilePane("list")}
      aria-label={t("Back")}
      title={t("Back")}
      className="hub-back -ml-1 h-9 w-9 shrink-0 place-items-center rounded-full text-brand-dark hover:bg-card active:scale-[0.97]"
    >
      <ArrowLeft size={19} />
    </button>
  );

  const sourceToggle = showCustomers ? (
    <div className="inline-flex shrink-0 rounded-lg border border-brand-border bg-subtle p-0.5 text-xs font-semibold">
      <button
        onClick={() => setSource("suppliers")}
        className={`rounded-md px-3 py-1.5 transition ${source === "suppliers" ? "bg-card text-signal-red shadow-sm" : "text-brand-muted hover:text-brand-dark"}`}
      >
        {t("Suppliers")}
      </button>
      <button
        onClick={() => setSource("customers")}
        className={`rounded-md px-3 py-1.5 transition ${source === "customers" ? "bg-card text-signal-red shadow-sm" : "text-brand-muted hover:text-brand-dark"}`}
      >
        {t("Customers")}
      </button>
    </div>
  ) : null;

  if (showCustomers && source === "customers") {
    return (
      <div>
        <div className="mb-3">{sourceToggle}</div>
        <CustomerWorkspace />
      </div>
    );
  }

  const openTaskCount = contextTasks.filter((tk) => tk.status !== "DONE").length;

  return (
    <div
      data-pane={mobilePane}
      className="hub-shell relative -mx-4 -my-6 flex h-[calc(100vh-65px)] min-h-0 overflow-hidden bg-brand-surface sm:-m-6 lg:-m-8"
    >
      {/* ── Chat list: suppliers; the selected one drops down to its POs ──── */}
      <aside
        className="hub-list min-h-0 shrink-0 flex-col overflow-hidden border-brand-border bg-card"
      >
        <div className="flex shrink-0 flex-col gap-3 px-4 pb-2 pt-4">
          <div className="flex items-center gap-1">
            <h1 className="min-w-0 flex-1 truncate text-[26px] font-semibold leading-none text-brand-dark">
              {t("Communication Hub")}
            </h1>
            <button
              onClick={loadAll}
              disabled={loading}
              aria-label={t("Refresh")}
              title={t("Refresh")}
              className="grid h-9 w-9 place-items-center rounded-full text-brand-muted hover:bg-subtle hover:text-brand-dark active:scale-[0.97] disabled:opacity-50"
            >
              {loading ? <Loader2 size={17} className="animate-spin" /> : <RefreshCcw size={17} />}
            </button>
            <button
              onClick={seedAssign}
              aria-label={t("Compose Task")}
              title={t("Compose Task")}
              className="grid h-9 w-9 place-items-center rounded-full bg-signal-red text-white hover:bg-red-700 active:scale-[0.97]"
            >
              <Plus size={18} />
            </button>
          </div>
          {sourceToggle}
          <SearchBox value={search} onChange={setSearch} placeholder={t("Search supplier or subject…")} />
          <div className="hub-scroll -mx-4 flex gap-1.5 overflow-x-auto overscroll-x-contain px-4 pb-2">
            {QUEUE_FILTERS.filter((f) => f.key !== "important" || hub.importantSuppliers).map((f) => {
              const count =
                f.key === "unread"
                  ? supplierList.filter((s) => (s.unread_inbound || 0) > 0).length
                  : f.key === "read"
                  ? supplierList.filter((s) => (s.unread_inbound || 0) === 0).length
                  : f.key === "important"
                  ? supplierList.filter((s) => (importantBySupplier[s.supplier_name.toUpperCase()] || 0) > 0).length
                  : f.key === "drafts"
                  ? kpis.drafts
                  : f.key === "delayed"
                    ? kpis.delayed
                    : f.key === "tasks"
                      ? kpis.openTasks
                      : f.key === "all"
                        ? supplierList.length
                        : kpis.drafts + kpis.delayed + kpis.openTasks;
              const active = queueFilter === f.key;
              return (
                <button
                  key={f.key}
                  onClick={() => {
                    setQueueFilter(f.key);
                    setStickyRows(new Set());
                  }}
                  title={t(f.description)}
                  aria-pressed={active}
                  className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full px-3 text-[13px] font-semibold active:scale-[0.97] ${
                    active ? "bg-ink text-white" : "bg-subtle text-brand-dark hover:bg-brand-border/60"
                  }`}
                >
                  {t(f.label)}
                  <span className={`tabular text-xs ${active ? "text-white/70" : "text-brand-muted"}`}>{count}</span>
                </button>
              );
            })}
          </div>
        </div>

        {error && <div className="mx-3 mb-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-signal-red">{t(error)}</div>}

        <div className="hub-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-2 pb-3">
          {loading && supplierList.length === 0 ? (
            <EmptyState icon={<Loader2 className="animate-spin" size={18} />}>{t("Loading…")}</EmptyState>
          ) : filteredSuppliers.length === 0 ? (
            <EmptyState icon={<Inbox size={20} />}>{t("Nothing in this queue.")}</EmptyState>
          ) : (
            filteredSuppliers.map((s) => {
              const isActive = s.supplier_name === selectedSupplierName;
              const open = isActive && collapsedSupplier !== s.supplier_name;
              const otherCount = poView === "other" ? otherMails.length : s.non_po_count ?? 0;
              return (
                <div key={s.supplier_name} className={`rounded-xl ${open ? "bg-subtle/70" : ""}`}>
                  <SupplierRow
                    s={s}
                    active={isActive}
                    expanded={open}
                    onClick={() => {
                      if (isActive) {
                        // Same supplier: just open / close its dropdown.
                        setCollapsedSupplier((c) => (c === s.supplier_name ? null : s.supplier_name));
                        return;
                      }
                      setCollapsedSupplier(null);
                      void handleSelectSupplier(s.supplier_name, s.supplier_id);
                    }}
                  />
                  <Fold open={open}>
                      {isActive && (
                        <div className="flex flex-col gap-1 px-2 pb-2.5 pl-[60px]">
                          {poView === "pos" ? (
                            <>
                              {poList.length > 6 && (
                                <div className="pb-1">
                                  <SearchBox value={poSearch} onChange={setPoSearch} placeholder={t("Search PO no. or material…")} />
                                </div>
                              )}
                              <div className="hub-scroll max-h-[420px] space-y-1 overflow-y-auto">
                                {poList.length === 0 ? (
                                  <div className="px-2.5 py-2 text-[13px] text-brand-muted">
                                    {loading ? t("Loading…") : t("No POs for this supplier.")}
                                  </div>
                                ) : filteredPoList.length === 0 ? (
                                  <div className="px-2.5 py-2 text-[13px] text-brand-muted">
                                    {t("No POs match “{q}”.", { q: poSearch.trim() })}
                                  </div>
                                ) : (
                                  filteredPoList.map((p) => (
                                    <PoRow
                                      key={p.procurement_record_id}
                                      p={p}
                                      active={p.procurement_record_id === selectedProcurementId && !inOther}
                                      onClick={() => {
                                        setMobilePane("chat");
                                        void handleSelectPo(p.procurement_record_id, p.supplier_name, p.supplier_po_no, p.supplier_po_nos);
                                      }}
                                    />
                                  ))
                                )}
                              </div>
                              <button
                                onClick={() => setPoView("other")}
                                className="mt-0.5 flex items-center justify-between rounded-lg border border-dashed border-brand-border px-2.5 py-2 text-[13px] text-brand-muted hover:bg-card hover:text-brand-dark active:scale-[0.99]"
                              >
                                {t("Mails with no PO number")}
                                <span className={otherCount > 0 ? "rounded-full bg-signal-red px-1.5 text-[11px] font-bold text-white" : "font-semibold text-brand-dark"}>
                                  {otherCount}
                                </span>
                              </button>
                            </>
                          ) : (
                            <>
                              <div className="hub-scroll max-h-[420px] space-y-1 overflow-y-auto">
                                {filteredOtherMails.length === 0 ? (
                                  <div className="px-2.5 py-2 text-[13px] text-brand-muted">{t("No mails without a PO for this supplier.")}</div>
                                ) : (
                                  filteredOtherMails.map((om) => (
                                    <OtherMailRow
                                      key={om.thread_key}
                                      t={om}
                                      active={om.thread_key === selectedOtherKey}
                                      onClick={() => {
                                        setMobilePane("chat");
                                        void handleSelectOther(om);
                                      }}
                                    />
                                  ))
                                )}
                              </div>
                              <button
                                onClick={() => setPoView("pos")}
                                className="mt-0.5 flex items-center justify-between rounded-lg border border-dashed border-brand-border px-2.5 py-2 text-[13px] text-brand-muted hover:bg-card hover:text-brand-dark active:scale-[0.99]"
                              >
                                {t("Purchase Orders")}
                                <span className="font-semibold text-brand-dark">{poList.length}</span>
                              </button>
                            </>
                          )}
                        </div>
                      )}
                  </Fold>
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* ── Conversation ─────────────────────────────────────────────────── */}
      <main className="hub-chat min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-subtle">
        {(activePo && activeSupplier) || (inOther && thread) ? (
          <>
            {activePo && activeSupplier ? (
              <header className="glass z-10 flex h-16 shrink-0 items-center gap-2 border-b border-brand-border/70 px-3 sm:gap-3 sm:px-5">
                {mobileBack}
                <span className="hidden shrink-0 sm:flex">
                  <Avatar name={activeSupplier.supplier_name} signal={threadSignal} size={40} />
                </span>
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-[17px] font-semibold leading-tight text-brand-dark">
                    PO {activePo.po_ref ?? `#${activePo.supplier_po_no}`}
                  </h2>
                  <div className="truncate text-[13px] text-brand-muted">{activeSupplier.supplier_name}</div>
                </div>
                <div className="flex shrink-0 items-center sm:gap-0.5">
                  {canToggleRead && (
                    <HeaderIcon
                      label={openThreadUnread > 0 ? t("Mark as read") : t("Mark as unread")}
                      onClick={() => void handleToggleRead()}
                      disabled={readBusy}
                    >
                      {openThreadUnread > 0 ? <MailCheck size={19} /> : <Mail size={19} />}
                    </HeaderIcon>
                  )}
                  <HeaderIcon label={t("Materials & committed dates")} pressed={headerMatsOpen} onClick={() => setHeaderMatsOpen((v) => !v)}>
                    <Package size={19} />
                  </HeaderIcon>
                  <HeaderIcon label={t("HI chat")} pressed={hiOpen} onClick={() => setHiOpen((v) => !v)} disabled={noPo} accent>
                    <Sparkles size={19} />
                  </HeaderIcon>
                  <HeaderIcon label={t("Send Draft")} onClick={() => void handleSendMailNow()} disabled={noPo}>
                    <Send size={18} />
                  </HeaderIcon>
                  <HeaderIcon label={t("Escalate")} onClick={() => void handleEscalate()} disabled={noPo}>
                    <AlertTriangle size={19} />
                  </HeaderIcon>
                  <HeaderIcon label={t("Details & actions")} pressed={detailsOpen && !hiOpen} onClick={() => { setHiOpen(false); setDetailsOpen((v) => (hiOpen ? true : !v)); }} badge={openTaskCount}>
                    <Info size={19} />
                  </HeaderIcon>
                  <HeaderIcon label={t("More")} onClick={seedAssign} className="hidden sm:grid">
                    <MoreHorizontal size={19} />
                  </HeaderIcon>
                </div>
              </header>
            ) : (
              /* Non-PO "Other Mails" header — no PO chrome (materials / details / tasks). */
              <header className="glass z-10 flex h-16 shrink-0 items-center gap-2 border-b border-brand-border/70 px-3 sm:gap-3 sm:px-5">
                {mobileBack}
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-card text-brand-muted ring-1 ring-brand-border">
                  <Mail size={17} />
                </span>
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-[17px] font-semibold leading-tight text-brand-dark">{otherSubject}</h2>
                  {otherSupplierName && <div className="truncate text-[13px] text-brand-muted">{otherSupplierName}</div>}
                </div>
                {canToggleRead && (
                  <div className="flex shrink-0 items-center">
                    <HeaderIcon
                      label={openThreadUnread > 0 ? t("Mark as read") : t("Mark as unread")}
                      onClick={() => void handleToggleRead()}
                      disabled={readBusy}
                    >
                      {openThreadUnread > 0 ? <MailCheck size={19} /> : <Mail size={19} />}
                    </HeaderIcon>
                  </div>
                )}
              </header>
            )}

            {/* Materials & committed dates — drops down from the header */}
            <div
              className="grid shrink-0 transition-[grid-template-rows] duration-500 ease-spring"
              style={{ gridTemplateRows: headerMatsOpen && activePo ? "1fr" : "0fr" }}
            >
              <div className="min-h-0 overflow-hidden">
                {activePo && (
                  <div className="border-b border-brand-border bg-card px-3 py-3 sm:px-5">
                    {(activePo.materials?.length ?? 0) === 0 ? (
                      <div className="text-sm text-brand-muted">{t("No materials on this PO.")}</div>
                    ) : (
                      <div className="hub-scroll max-h-56 overflow-auto">
                        <table className="min-w-full text-left text-[13px]">
                          <thead>
                            <tr className="text-xs text-brand-muted">
                              <th className="py-1.5 pr-4 font-semibold">{t("Material")}</th>
                              <th className="py-1.5 pr-4 font-semibold">{t("Overdue")}</th>
                              <th className="py-1.5 font-semibold">{t("Committed date")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {(activePo.materials ?? []).map((m: PoFollowupMaterial) => {
                              const commit =
                                commitments.find(
                                  (c) => c.material_name?.toUpperCase() === m.material_name?.toUpperCase(),
                                ) ?? m.commitment ?? null;
                              const od = overdueDays(m.due_date);
                              return (
                                <tr key={m.procurement_record_id} className="border-t border-brand-border">
                                  <td className="py-1.5 pr-4 text-brand-dark" title={m.material_name}>
                                    {m.material_name}
                                  </td>
                                  <td className="whitespace-nowrap py-1.5 pr-4">
                                    {od > 0 ? (
                                      <span className="font-semibold text-signal-red">{t("{n}d", { n: od })}</span>
                                    ) : (
                                      <span className="text-brand-muted">—</span>
                                    )}
                                  </td>
                                  <td className="py-1.5 text-brand-dark">
                                    {commit?.commitment_date ? (
                                      fmtTableDate(commit.commitment_date)
                                    ) : (
                                      <span className="text-brand-muted">{t("Awaiting supplier")}</span>
                                    )}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Thread */}
            <div className="hub-scroll min-h-0 flex-1 overflow-y-auto px-3 py-5 sm:px-6 lg:px-8">
              {/* Pinned facts */}
              <div className="mb-5 flex flex-wrap items-center justify-center gap-1.5">
                {activePo && activeSupplier ? (
                  <>
                    <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${SIGNAL_CHIP[threadSignal] ?? "bg-card text-brand-dark"}`}>
                      {SIGNAL_LABEL[threadSignal] ? t(SIGNAL_LABEL[threadSignal]) : threadSignal}
                    </span>
                    {activePo.acknowledged_at ? (
                      <span
                        className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700"
                        title={t(activePo.acknowledged_via === "portal" ? "Acknowledged in the supplier portal" : "Acknowledged from the email link")}
                      >
                        {t("PO ACK {time}", { time: new Date(activePo.acknowledged_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) })}
                      </span>
                    ) : (
                      <span className="rounded-full bg-card px-2.5 py-1 text-xs font-medium text-brand-muted">{t("Not acknowledged")}</span>
                    )}
                  </>
                ) : (
                  <span className="rounded-full bg-card px-2.5 py-1 text-xs font-semibold text-brand-muted">{t("No PO")}</span>
                )}
                <span className="rounded-full bg-card px-2.5 py-1 text-xs font-medium text-brand-muted">
                  {t(threadMessages.length === 1 ? "{n} message" : "{n} messages", { n: threadMessages.length })}
                </span>
              </div>

              {threadMessages.length === 0 ? (
                <EmptyState icon={<MessagesSquare size={22} />}>
                  {inOther ? t("No messages in this thread yet.") : t("No emails for this PO yet.")}
                </EmptyState>
              ) : (
                <div className="space-y-3">
                  {/* Pinned mails first (stable: the rest keep their order). */}
                  {[...threadMessages].sort((a, b) => Number(!!b.pinned) - Number(!!a.pinned)).map((m) => (
                    <MailBubble
                      key={String(m.id)}
                      mail={m}
                      attachmentEndpoint={hub.attachmentEndpoint}
                      onToggleRead={hub.setMessageRead ? () => void handleToggleMessageRead(m) : undefined}
                      onSetFlags={
                        hub.setMessageFlags && hubMessageId(m.id) != null
                          ? (flags) => void handleSetFlags(m, flags)
                          : undefined
                      }
                      onAssign={
                        activePo && activeSupplier
                          ? () =>
                              openAssign({
                                title: `Follow-up: ${m.subject}`,
                                supplier_name: activeSupplier.supplier_name,
                                supplier_po_no: activePo.supplier_po_no,
                                procurement_record_id: activePo.procurement_record_id,
                                linked_mail_id: numericMailId(m.id),
                                source_message_id: hubMessageId(m.id),
                                task_source: "SUPPLIER",
                              })
                          : () => {}
                      }
                    />
                  ))}
                </div>
              )}
              <div ref={threadEndRef} />
            </div>

            {/* Composer — floating card. /hi responses open the HI chat panel (right). */}
            <div className="shrink-0 px-3 pb-3 sm:px-5 sm:pb-4">
              <div className="glass rounded-[20px] p-2.5 shadow-float ring-1 ring-brand-border/70">
                {/^\/hi\b/i.test(composer) && (
                  <div className="mb-2 flex flex-wrap items-center gap-1.5 px-1 text-xs text-brand-muted">
                    <span className="font-semibold text-signal-red">{t("HI agent")}</span>
                    {[
                      "summarise this",
                      "send a summary to @username",
                      "give followup to @username",
                      "schedule a daily summary to @username",
                      "what's pending here",
                    ].map((ex) => (
                      <button
                        key={ex}
                        onClick={() => setComposer(`/hi ${ex}`)}
                        className="rounded-full border border-brand-border bg-card px-2.5 py-0.5 hover:bg-red-50 hover:text-signal-red"
                      >
                        {t(ex)}
                      </button>
                    ))}
                  </div>
                )}
                <div className="hub-scroll mb-2 flex gap-1.5 overflow-x-auto pb-1.5">
                  {TEMPLATES.map((tpl) => (
                    <button
                      key={tpl.label}
                      onClick={() => setComposer(tpl.body)}
                      title={t("Templates")}
                      className="h-8 shrink-0 rounded-full border border-brand-border bg-card px-3 text-[13px] font-semibold text-brand-dark hover:bg-subtle active:scale-[0.97]"
                    >
                      {t(tpl.label)}
                    </button>
                  ))}
                </div>
                <AttachmentDropArea onFiles={(files) => void addFiles(files)}>
                  <div className="relative">
                    {/* @mention autocomplete dropdown (above the textarea) */}
                    {mentionQuery !== null && mentionMatches.length > 0 && (
                      <div className="popover-panel absolute bottom-full left-0 z-20 mb-2 w-72 overflow-hidden rounded-xl border border-brand-border bg-card shadow-float [transform-origin:bottom_left]">
                        <div className="border-b border-brand-border px-3 py-1.5 text-xs text-brand-muted">
                          {t("Mention a teammate")}
                        </div>
                        {mentionMatches.map((a, i) => (
                          <button
                            key={`${a.type}-${a.email ?? a.id}-${i}`}
                            onMouseDown={(e) => { e.preventDefault(); insertMention(a.label); }}
                            onMouseEnter={() => setMentionIdx(i)}
                            className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm ${
                              i === mentionIdx ? "bg-red-50 text-signal-red" : "text-brand-dark hover:bg-subtle"
                            }`}
                          >
                            <span className="truncate font-medium">{a.label}</span>
                            <span className="ml-auto shrink-0 text-xs text-brand-muted">{a.type}</span>
                          </button>
                        ))}
                      </div>
                    )}
                    <div className="flex items-end gap-1.5">
                      <div className="pb-1">
                        <AttachButton onFiles={(files) => void addFiles(files)} disabled={replying} />
                      </div>
                      <textarea
                        ref={composerRef}
                        value={composer}
                        onChange={(e) => setComposer(e.target.value)}
                        onKeyDown={(e) => {
                          if (mentionQuery !== null && mentionMatches.length > 0) {
                            if (e.key === "ArrowDown") { e.preventDefault(); setMentionIdx((i) => (i + 1) % mentionMatches.length); return; }
                            if (e.key === "ArrowUp") { e.preventDefault(); setMentionIdx((i) => (i - 1 + mentionMatches.length) % mentionMatches.length); return; }
                            if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insertMention(mentionMatches[mentionIdx].label); return; }
                            if (e.key === "Escape") { e.preventDefault(); setComposer((prev) => `${prev} `); return; }
                          }
                        }}
                        rows={2}
                        aria-label={t("Message")}
                        placeholder={t("Type your message…  (tip: start with /hi to ask the HI agent)")}
                        className="max-h-48 min-h-[44px] flex-1 resize-none rounded-[22px] border border-brand-border bg-card px-4 py-2.5 text-[15px] leading-snug text-brand-dark outline-none [field-sizing:content] placeholder:text-brand-muted focus:border-signal-red/40"
                      />
                      <button
                        onClick={() => void handleOutlookReply()}
                        disabled={!composer.trim() || replying || /^\/hi\b/i.test(composer.trim())}
                        aria-label={t("Open this reply in Outlook (your own mail app) instead of sending from here")}
                        title={t("Open this reply in Outlook (your own mail app) instead of sending from here")}
                        className="mb-0.5 grid h-10 w-10 shrink-0 place-items-center rounded-full text-brand-dark hover:bg-card active:scale-[0.97] disabled:opacity-40"
                      >
                        <Mail size={19} />
                      </button>
                      {/* HI reply + /hi agent are PO-thread features; hidden on non-PO mails. */}
                      {!inOther && (
                        <button
                          onClick={() => void handleAiReply()}
                          aria-label={t("Generate a Harmony Intelligent reply")}
                          title={t("Generate a Harmony Intelligent reply")}
                          className="mb-0.5 grid h-10 w-10 shrink-0 place-items-center rounded-full text-signal-red hover:bg-red-50 active:scale-[0.97]"
                        >
                          <Sparkles size={19} />
                        </button>
                      )}
                      <button
                        className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-signal-red text-white hover:bg-red-700 active:scale-[0.97] disabled:opacity-40"
                        disabled={(!composer.trim() && pendingFiles.length === 0) || replying || agentBusy || uploadingCount > 0}
                        onClick={() => void handleSendReply()}
                        aria-label={t("Send")}
                        title={
                          /^\/hi\b/i.test(composer.trim())
                            ? t("Ask the HI agent")
                            : sendAsEmail
                              ? t("Send by email + post to portal")
                              : t("Post to supplier portal only")
                        }
                      >
                        {replying ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
                      </button>
                    </div>
                  </div>
                  <PendingAttachments
                    items={pendingFiles}
                    uploading={uploadingCount}
                    onRemove={(id) => setPendingFiles((cur) => cur.filter((f) => f.id !== id))}
                  />
                </AttachmentDropArea>
                <label
                  className="mt-2 flex w-fit cursor-pointer items-center gap-2 px-1 text-[13px] text-brand-muted"
                  title={sendAsEmail ? t("(emails them + shows in their portal)") : t("(portal only — they read & reply in their portal)")}
                >
                  <input
                    type="checkbox"
                    checked={sendAsEmail}
                    onChange={(e) => setSendAsEmail(e.target.checked)}
                    className="peer sr-only"
                  />
                  <span
                    aria-hidden
                    className="relative h-5 w-9 shrink-0 rounded-full bg-brand-border transition-colors peer-checked:bg-signal-red peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-signal-red/45 after:absolute after:left-0.5 after:top-0.5 after:h-4 after:w-4 after:rounded-full after:bg-white after:shadow after:transition-transform after:duration-300 after:ease-spring peer-checked:after:translate-x-4"
                  />
                  {t("Send as email to the supplier")}
                </label>
              </div>
            </div>
          </>
        ) : (
          <div className="grid flex-1 place-items-center text-brand-muted">
            <div className="text-center">
              <MessagesSquare size={34} className="mx-auto mb-2 opacity-40" />
              <p className="text-sm">{t("Select a purchase order or an Other Mail to view the conversation.")}</p>
            </div>
          </div>
        )}
      </main>

      {/* ── Info panel: HI chat or details & actions; slides in from the right ── */}
      <div
        ref={panelRef}
        aria-hidden={!panelKind}
        className={`hub-panel shrink-0 overflow-hidden border-brand-border bg-card transition-[width] duration-500 ease-spring ${panelKind ? "hub-panel-open" : ""}`}
        // On a narrow Hub the panel overlays the conversation instead of squeezing it.
        style={{ width: panelKind ? "min(360px, 100%)" : 0, borderLeftWidth: panelKind ? 1 : 0 }}
      >
        {shownPanel === "hi" ? (
          <aside aria-label={t("HI Assistant")} className="flex h-full w-[min(360px,100vw)] flex-col">
            <div className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-brand-border px-4">
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-red-50 text-signal-red">
                  <Sparkles size={17} />
                </span>
                <div className="min-w-0">
                  <div className="text-[15px] font-semibold text-brand-dark">{t("HI Assistant")}</div>
                  <div className="truncate text-xs text-brand-muted">
                    {activePo ? `PO ${activePo.po_ref ?? `#${activePo.supplier_po_no}`}` : t("Ask about this thread")}
                  </div>
                </div>
              </div>
              <button
                onClick={() => setHiOpen(false)}
                className="grid h-9 w-9 place-items-center rounded-full text-brand-muted hover:bg-subtle active:scale-[0.97]"
                aria-label={t("Close HI chat")}
                title={t("Close HI chat")}
              >
                <X size={17} />
              </button>
            </div>

            <div className="hub-scroll min-h-0 flex-1 space-y-2.5 overflow-y-auto bg-subtle/60 p-3">
              {hiMessages.length === 0 && !agentBusy && (
                <div className="mt-6 text-center text-[13px] text-brand-muted">
                  {t("Ask HI to summarise the thread, draft a reply, or set up a followup.")}
                </div>
              )}
              {hiMessages.map((msg, mi) => (
                <div key={mi} className={msg.role === "user" ? "flex justify-end" : "flex justify-start"}>
                  <div
                    className={
                      "max-w-[85%] px-3.5 py-2 text-sm " +
                      (msg.role === "user"
                        ? "rounded-[18px] rounded-br-md bg-signal-red text-white"
                        : "rounded-[18px] rounded-bl-md bg-card text-brand-dark shadow-card")
                    }
                  >
                    <div className="whitespace-pre-wrap leading-relaxed">{msg.text}</div>
                    {(msg.actions ?? []).map((a, ai) => (
                      <div
                        key={ai}
                        className="mt-2 flex items-center justify-between gap-2 rounded-xl border border-brand-border bg-card p-2 text-xs text-brand-dark"
                      >
                        <span className="min-w-0 truncate">
                          {a.type === "draft"
                            ? `✉️ ${a.recipient ? t("Email to {name}", { name: a.recipient }) : t("Email")}${a.subject ? `: ${a.subject}` : ""}`
                            : `🔔 ${a.kind === "SCHEDULED_SUMMARY" ? t("Scheduled summary") : t("Followup")}${a.recipient ? ` ${t("for {name}", { name: a.recipient })}` : ""}${a.schedule ? ` (${a.schedule})` : ""}`}
                        </span>
                        <span className="flex shrink-0 gap-1.5">
                          <button
                            className="rounded-full bg-signal-red px-3 py-1 text-xs font-semibold text-white hover:bg-red-700 active:scale-[0.97]"
                            onClick={() => void confirmAgentAction(mi, ai)}
                          >
                            {a.type === "draft" ? t("Send") : t("Confirm")}
                          </button>
                          <button
                            className="rounded-full border border-brand-border px-3 py-1 text-xs text-brand-muted hover:bg-subtle active:scale-[0.97]"
                            onClick={() => void dismissAgentAction(mi, ai)}
                          >
                            {t("Dismiss")}
                          </button>
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
              {agentBusy && (
                <div className="flex justify-start">
                  <div className="inline-flex items-center gap-1.5 rounded-[18px] rounded-bl-md bg-card px-3.5 py-2 text-sm text-brand-muted shadow-card">
                    <Loader2 size={13} className="animate-spin" /> {t("Thinking…")}
                  </div>
                </div>
              )}
              <div ref={hiEndRef} />
            </div>

            <div className="border-t border-brand-border p-3">
              {noPo ? (
                <div className="text-center text-xs text-brand-muted">{t("Select a PO to chat with HI.")}</div>
              ) : (
                <div className="flex items-end gap-2">
                  <textarea
                    value={hiInput}
                    onChange={(e) => setHiInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        sendHi();
                      }
                    }}
                    rows={1}
                    aria-label={t("Ask HI…")}
                    placeholder={t("Ask HI…")}
                    className="max-h-32 min-h-[40px] flex-1 resize-none rounded-[20px] border border-brand-border bg-subtle px-3.5 py-2 text-sm outline-none [field-sizing:content] focus:border-signal-red/40 focus:bg-card"
                  />
                  <button
                    className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-signal-red text-white hover:bg-red-700 active:scale-[0.97] disabled:opacity-40"
                    disabled={!hiInput.trim() || agentBusy}
                    onClick={() => sendHi()}
                    aria-label={t("Ask HI")}
                    title={t("Ask HI")}
                  >
                    <Send size={16} />
                  </button>
                </div>
              )}
            </div>
          </aside>
        ) : (
          <aside aria-label={t("Details & Actions")} className="flex h-full w-[min(360px,100vw)] flex-col">
            <div className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-brand-border px-4">
              <div className="min-w-0">
                <div className="font-display text-xl font-semibold leading-tight text-brand-dark">
                  {activePo ? `PO ${activePo.po_ref ?? `#${activePo.supplier_po_no}`}` : activeSupplier?.supplier_name || t("No PO selected")}
                </div>
              </div>
              <button
                onClick={() => setDetailsOpen(false)}
                className="grid h-9 w-9 place-items-center rounded-full text-brand-muted hover:bg-subtle active:scale-[0.97]"
                aria-label={t("Collapse")}
                title={t("Collapse")}
              >
                <X size={17} />
              </button>
            </div>

            <div className="hub-scroll min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
              {/* Recommended */}
              <div className="rounded-xl bg-red-50 p-3.5">
                <div className="text-xs font-semibold text-signal-red">{t("Recommended")}</div>
                <div className="mt-0.5 text-[15px] font-semibold text-brand-dark">
                  {noPo ? t("Select a PO") : t(recommendedAction(threadSignal, draftCount, openTaskCount))}
                </div>
                <p className="mt-1 text-[13px] leading-snug text-brand-muted">
                  {noPo ? t("Choose a supplier and PO to unlock actions.") : actionDescription(threadSignal, t, lastMessage?.subject)}
                </p>
              </div>

              {/* Quick actions */}
              <div>
                <SectionTitle>{t("Quick actions")}</SectionTitle>
                <div className="grid grid-cols-2 gap-2">
                  <QuickAction icon={<MessagesSquare size={15} />} label={t("HI Chat")} onClick={() => setHiOpen(true)} disabled={noPo} accent />
                  <QuickAction icon={<Sparkles size={15} />} label={t("HI Reply")} onClick={() => void handleAiReply()} disabled={noPo} accent />
                  <QuickAction icon={<Send size={15} />} label={t("Send Draft")} onClick={() => void handleSendMailNow()} disabled={noPo} />
                  <QuickAction icon={<AlertTriangle size={15} />} label={t("Escalate")} onClick={() => void handleEscalate()} disabled={noPo} danger />
                  <QuickAction icon={<UserPlus size={15} />} label={t("Assign")} onClick={seedAssign} disabled={!activeSupplier} />
                  <QuickAction icon={<Bell size={15} />} label={t("Reminder")} onClick={seedReminder} disabled={!activeSupplier} />
                  <QuickAction icon={<Mail size={15} />} label={t("PO Mail")} onClick={onPoMail} disabled={noPo} />
                </div>
              </div>

              {/* AI summary */}
              {activePo && (
                <div>
                  <SectionTitle>{t("Harmony Intelligent summary")}</SectionTitle>
                  <div className="space-y-1.5 rounded-xl bg-subtle p-3.5 text-[13px] leading-relaxed text-brand-dark">
                    <p>
                      {t("Conversation around {material} — {drafts} draft / {sent} sent.", {
                        material: activePo.material_name || t("this PO"),
                        drafts: draftCount,
                        sent: sentCount,
                      })}
                    </p>
                    <p>
                      <span className="font-semibold text-brand-dark">{t("Latest:")}</span> {lastMessage?.subject ?? "—"}
                    </p>
                    <p>
                      <span className="font-semibold text-brand-dark">{t("Suggested:")}</span>{" "}
                      {threadSignal === "BLACK"
                        ? t("Escalate to leadership immediately.")
                        : threadSignal === "RED"
                          ? t("Send strong follow-up and create P0 task.")
                          : threadSignal === "YELLOW"
                            ? t("Send reminder and confirm commitment date.")
                            : t("Monitor — no action required.")}
                    </p>
                  </div>
                </div>
              )}

              {/* Materials */}
              {activePo && (activePo.materials?.length ?? 0) > 0 && (
                <div>
                  <button
                    onClick={() => setShowMaterials((v) => !v)}
                    aria-expanded={showMaterials}
                    className="flex w-full items-center gap-1.5 text-[13px] font-semibold text-brand-muted hover:text-brand-dark"
                  >
                    <ChevronDown size={14} className={`transition-transform duration-300 ease-spring ${showMaterials ? "rotate-180" : ""}`} />
                    {t("Materials ({n})", { n: activePo.material_count ?? activePo.materials?.length })}
                    {commitments.length > 0 && (
                      <span className="ml-auto rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700">
                        {t(commitments.length === 1 ? "{n} commit" : "{n} commits", { n: commitments.length })}
                      </span>
                    )}
                  </button>
                  {showMaterials && (
                    <div className="hub-scroll mt-2 overflow-x-auto rounded-lg border border-brand-border">
                      <table className="min-w-full text-xs">
                        <thead className="bg-subtle">
                          <tr>
                            {["CRM", "Material", "Ordered", "Inward", "Pending", "Due", "Status", "Commit"].map((h, i) => (
                              <th key={i} className="whitespace-nowrap px-2 py-1.5 text-left font-semibold text-brand-muted">
                                {t(h)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {(activePo.materials ?? []).map((m: PoFollowupMaterial) => {
                            const commit =
                              commitments.find(
                                (c) => c.material_name?.toUpperCase() === m.material_name?.toUpperCase(),
                              ) ?? m.commitment ?? null;
                            return (
                              <tr key={m.procurement_record_id} className={`border-t border-brand-border ${m.closed ? "opacity-60" : ""}`}>
                                <td className="whitespace-nowrap px-2 py-1.5 tabular">{m.crm_no}</td>
                                <td className="max-w-[120px] truncate px-2 py-1.5" title={m.material_name}>
                                  {m.closed && (
                                    <span
                                      className="mr-1 rounded bg-subtle px-1 py-0.5 text-[10px] font-semibold text-brand-muted"
                                      title={t("Closed / received in the CRM — hidden from the supplier's open lines")}
                                    >
                                      {t("Closed")}
                                    </span>
                                  )}
                                  {m.material_name}
                                </td>
                                {/* Same ordered / inward / pending definitions as the supplier portal. */}
                                <td className="whitespace-nowrap px-2 py-1.5">{m.ordered_qty ?? m.po_qty ?? "-"}</td>
                                <td className="whitespace-nowrap px-2 py-1.5">{m.inward_qty ?? "-"}</td>
                                <td className="whitespace-nowrap px-2 py-1.5">{m.pending_qty ?? "-"}</td>
                                <td className="whitespace-nowrap px-2 py-1.5">{m.due_date ?? "-"}</td>
                                <td className="whitespace-nowrap px-2 py-1.5">
                                  <span className={`rounded-full px-1.5 py-0.5 text-[11px] ${SIGNAL_CHIP[(commit?.supplier_status || m.current_status || m.signal) as string] ?? "bg-subtle text-brand-dark"}`}>
                                    {commit?.supplier_status || m.current_status || m.signal}
                                  </span>
                                </td>
                                <td className="whitespace-nowrap px-2 py-1.5">{commit?.commitment_date ?? "-"}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}

              {/* Open tasks */}
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <SectionTitle className="mb-0">{t("Open tasks ({n})", { n: openTaskCount })}</SectionTitle>
                  <button
                    onClick={seedAssign}
                    className="grid h-8 w-8 place-items-center rounded-full text-signal-red hover:bg-red-50 active:scale-[0.97]"
                    aria-label={t("New task")}
                    title={t("New task")}
                  >
                    <Plus size={16} />
                  </button>
                </div>
                {contextTasks.length === 0 ? (
                  <EmptyState icon={<CheckCircle2 size={18} />}>{t("No tasks yet.")}</EmptyState>
                ) : (
                  <div className="space-y-2">
                    {contextTasks.map((task) => (
                      <TaskCard key={task.id} task={task} onToggleDone={() => void handleToggleDone(task)} />
                    ))}
                  </div>
                )}
              </div>
            </div>
          </aside>
        )}
      </div>

      {/* Create Task (shared form) */}
      {assignOpen && (
        <TaskCreateForm
          assignees={taskAssignees}
          seed={assignSeed}
          suppliers={supplierList.map((s) => s.supplier_name)}
          onCancel={() => setAssignOpen(false)}
          onSave={handleCreateTask}
        />
      )}

      {/* Toasts */}
      <div className="fixed bottom-6 left-1/2 z-50 flex -translate-x-1/2 flex-col items-center gap-2" aria-live="polite">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className={`hub-toast rounded-full px-4 py-2 text-sm font-medium text-white shadow-float ${
              toast.tone === "ok" ? "bg-ink" : "bg-signal-red"
            }`}
          >
            {toast.msg}
          </div>
        ))}
      </div>
    </div>
  );
}

function initialsOf(name: string): string {
  const words = name
    .replace(/^M\/S\.?\s+/i, "")
    .replace(/[^A-Za-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  return ((words[0]?.[0] ?? "?") + (words[1]?.[0] ?? "")).toUpperCase();
}

// Initials avatar with the signal as a small badge (colour + title, never colour alone).
function Avatar({ name, signal, size = 44 }: { name: string; signal: TaskSignal; size?: number }) {
  const { t } = useT();
  return (
    <span className="relative shrink-0" style={{ width: size, height: size }}>
      <span
        className="grid h-full w-full place-items-center rounded-full bg-subtle font-semibold text-brand-dark ring-1 ring-brand-border"
        style={{ fontSize: Math.round(size * 0.33) }}
      >
        {initialsOf(name)}
      </span>
      <span
        role="img"
        aria-label={SIGNAL_LABEL[signal] ? t(SIGNAL_LABEL[signal]) : signal}
        title={SIGNAL_LABEL[signal] ? t(SIGNAL_LABEL[signal]) : signal}
        className={`absolute -bottom-0.5 -right-0.5 h-3.5 w-3.5 rounded-full ring-2 ring-card ${SIGNAL_DOT[signal] ?? "bg-subtle"}`}
      />
    </span>
  );
}

// Spring-height dropdown (0fr → 1fr). Folded content is inert, so keyboard
// focus skips it (React 18 has no `inert` prop, hence the ref).
function Fold({ open, children }: { open: boolean; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open) el.removeAttribute("inert");
    else el.setAttribute("inert", "");
  }, [open]);
  return (
    <div
      aria-hidden={!open}
      className="grid transition-[grid-template-rows] duration-500 ease-spring"
      style={{ gridTemplateRows: open ? "1fr" : "0fr" }}
    >
      <div ref={ref} className="min-h-0 overflow-hidden">
        {children}
      </div>
    </div>
  );
}

function HeaderIcon({
  children,
  label,
  onClick,
  pressed,
  disabled,
  accent,
  badge,
  className = "grid",
}: {
  children: React.ReactNode;
  label: string;
  onClick: () => void;
  pressed?: boolean;
  disabled?: boolean;
  accent?: boolean;
  badge?: number;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      className={`relative ${className} h-9 w-9 place-items-center rounded-[10px] sm:h-10 sm:w-10 active:scale-[0.97] disabled:pointer-events-none disabled:opacity-30 ${
        pressed
          ? "bg-red-50 text-signal-red"
          : accent
            ? "text-signal-red hover:bg-card"
            : "text-brand-dark hover:bg-card"
      }`}
    >
      {children}
      {badge ? (
        <span className="absolute right-1 top-1 min-w-[16px] rounded-full bg-signal-red px-1 text-[10px] font-bold leading-4 text-white">
          {badge}
        </span>
      ) : null}
    </button>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// List rows
// ─────────────────────────────────────────────────────────────────────────────
const rowBase =
  "flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left transition-colors active:scale-[0.99]";

function UnreadPill({ n }: { n: number }) {
  return (
    <span className="shrink-0 rounded-full bg-emerald-500 px-1.5 text-[11px] font-bold leading-5 text-white">
      {n > 99 ? "99+" : n}
    </span>
  );
}

function SupplierRow({ s, active, expanded, onClick }: { s: CommHubSupplier; active: boolean; expanded: boolean; onClick: () => void }) {
  const { t } = useT();
  const sig = (s.highest_signal || "GREEN") as TaskSignal;
  const unread = s.unread_inbound ?? 0;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      aria-expanded={expanded}
      className={`${rowBase} ${expanded ? "" : active ? "bg-subtle" : "hover:bg-subtle/70"}`}
    >
      <Avatar name={s.supplier_name} signal={sig} />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <span className={`truncate text-[15px] text-brand-dark ${unread ? "font-bold" : "font-semibold"}`}>{s.supplier_name}</span>
          <span className={`shrink-0 text-xs ${unread ? "font-semibold text-emerald-600" : "text-brand-muted"}`}>
            {relTime(s.last_activity_at, t)}
          </span>
        </span>
        <span className="mt-0.5 flex items-center justify-between gap-2">
          <span className={`truncate text-[13px] ${unread ? "text-brand-dark" : "text-brand-muted"}`}>
            {s.last_subject ?? t("No subject")}
          </span>
          {unread > 0 && <UnreadPill n={unread} />}
        </span>
        {(s.draft_mail_count > 0 || s.task_count > 0) && (
          <span className="mt-1 flex items-center gap-1.5">
            {s.draft_mail_count > 0 && (
              <span className="rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-semibold text-signal-red">
                {t("{n} new", { n: s.draft_mail_count })}
              </span>
            )}
            {s.task_count > 0 && (
              <span className="rounded-full bg-subtle px-2 py-0.5 text-[11px] font-semibold text-brand-dark">
                {t(s.task_count === 1 ? "{n} task" : "{n} tasks", { n: s.task_count })}
              </span>
            )}
          </span>
        )}
      </span>
    </button>
  );
}

function PoRow({ p, active, onClick }: { p: CommHubPO; active: boolean; onClick: () => void }) {
  const { t } = useT();
  const sig = (p.signal || "GREEN") as TaskSignal;
  const materialCount = p.material_count ?? p.materials?.length ?? 0;
  const unread = p.unread_inbound ?? 0;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left active:scale-[0.99] ${
        active ? "bg-card shadow-card ring-1 ring-brand-border" : "hover:bg-card"
      }`}
    >
      <span
        role="img"
        aria-label={SIGNAL_LABEL[sig] ? t(SIGNAL_LABEL[sig]) : sig}
        title={SIGNAL_LABEL[sig] ? t(SIGNAL_LABEL[sig]) : sig}
        className={`h-2.5 w-2.5 shrink-0 rounded-full ${SIGNAL_DOT[sig] ?? "bg-subtle"}`}
      />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <span className={`truncate text-sm text-brand-dark ${unread ? "font-bold" : "font-semibold"}`}>
            {p.po_ref ?? `#${p.supplier_po_no}`}
          </span>
          <span className="shrink-0 text-xs text-brand-muted">{relTime(p.last_activity_at, t)}</span>
        </span>
        <span className="flex items-center gap-2 text-xs text-brand-muted">
          <span className="truncate">
            {t(materialCount === 1 ? "{n} mat" : "{n} mats", { n: materialCount })},{" "}
            {t(p.mail_count === 1 ? "{n} mail" : "{n} mails", { n: p.mail_count })}
            {p.task_count > 0 && <>, {t(p.task_count === 1 ? "{n} task" : "{n} tasks", { n: p.task_count })}</>}
          </span>
          {unread > 0 && <span className="ml-auto"><UnreadPill n={unread} /></span>}
        </span>
      </span>
    </button>
  );
}

function OtherMailRow({ t: th, active, onClick }: { t: OtherMailThread; active: boolean; onClick: () => void }) {
  const { t } = useT();
  const unread = th.unread_inbound ?? 0;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left active:scale-[0.99] ${
        active ? "bg-card shadow-card ring-1 ring-brand-border" : "hover:bg-card"
      }`}
    >
      <Mail size={14} className="shrink-0 text-brand-muted" />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-2">
          <span className={`truncate text-sm text-brand-dark ${unread ? "font-bold" : "font-semibold"}`}>
            {th.subject || t("(no subject)")}
          </span>
          <span className="shrink-0 text-xs text-brand-muted">{relTime(th.last_activity_at, t)}</span>
        </span>
        <span className="flex items-center justify-between gap-2 text-xs text-brand-muted">
          <span>{t(th.message_count === 1 ? "{n} mail" : "{n} mails", { n: th.message_count })}</span>
          {unread > 0 && <UnreadPill n={unread} />}
        </span>
      </span>
    </button>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Shared bits
// ─────────────────────────────────────────────────────────────────────────────
function SectionTitle({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <div className={`mb-2 text-[13px] font-semibold text-brand-muted ${className}`}>{children}</div>;
}

function QuickAction({
  icon,
  label,
  onClick,
  disabled,
  accent,
  danger,
}: {
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
  disabled?: boolean;
  accent?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex h-11 items-center justify-center gap-1.5 rounded-[10px] px-2.5 text-[13px] font-semibold active:scale-[0.97] disabled:pointer-events-none disabled:opacity-40 ${
        danger
          ? "bg-ink text-white hover:opacity-90"
          : accent
            ? "bg-red-50 text-signal-red hover:bg-red-100"
            : "border border-brand-border bg-card text-brand-dark hover:bg-subtle"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}

function SearchBox({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
}) {
  const { t } = useT();
  return (
    <label className="relative block">
      <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="h-10 w-full rounded-[10px] bg-subtle pl-9 pr-8 text-[15px] text-brand-dark outline-none placeholder:text-brand-muted focus:ring-2 focus:ring-signal-red/20"
      />
      {value && (
        <button
          type="button"
          onClick={() => onChange("")}
          className="absolute right-2.5 top-1/2 -translate-y-1/2 text-brand-muted hover:text-brand-dark"
          aria-label={t("Clear")}
          title={t("Clear")}
        >
          <X size={14} />
        </button>
      )}
    </label>
  );
}

function EmptyState({ children, icon }: { children: React.ReactNode; icon?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-10 text-center text-sm text-brand-muted">
      {icon}
      <div>{children}</div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Mail bubble
// Plain-text parts written by Gmail/Outlook mark bold as *text* and repeat each
// link as "<tel:…>" / "<mailto:…>" / "<https://…>" after the visible text.
// Older mails stored only that part, so show it the way it read in the mailbox.
function formatPlainMail(text: string): React.ReactNode[] {
  const cleaned = text.replace(/[ \t]*<(?:mailto:|tel:|https?:\/\/|\+)[^>\s]*>/g, "");
  const out: React.ReactNode[] = [];
  const re = /\*([^*\n]*[^*\s][^*\n]*)\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(cleaned)) !== null) {
    if (m.index > last) out.push(cleaned.slice(last, m.index));
    out.push(<strong key={m.index}>{m[1].trim()}</strong>);
    last = m.index + m[0].length;
  }
  out.push(cleaned.slice(last));
  return out;
}

// ─────────────────────────────────────────────────────────────────────────────
function MailBubble({
  mail,
  onAssign,
  attachmentEndpoint,
  onToggleRead,
  onSetFlags,
}: {
  mail: CommHubMessage;
  onAssign: () => void;
  attachmentEndpoint: (id: number) => string;
  /** Read / Unread toggle for this one supplier mail (this user only). */
  onToggleRead?: () => void;
  /** Important / Pin for this one mail (this user only). */
  onSetFlags?: (flags: { important?: boolean; pinned?: boolean }) => void;
}) {
  const { t } = useT();
  const [menuOpen, setMenuOpen] = useState(false);
  const canRead = isIncomingMail(mail) && mail.unread != null && !!onToggleRead;
  const hasMenu = canRead || !!onSetFlags;
  const isIncoming = mail.direction === "INCOMING";
  const isDraft = !isIncoming && mail.sent_status === "DRAFT";
  const tableRows = mail.table_rows ?? [];
  const bodyText = stripTableText(mail.body);
  // Older plain-text mails with a pipe table the backend did not structure:
  // render that table instead of dropping/showing it raw.
  const pipeTableBody = !mail.body_html && tableRows.length === 0 && hasPipeTable(mail.body);
  const statusChip = messageStatusChip(mail.sent_status);
  const kindChip = messageKindChip(mail.mail_type || mail.source || "MAIL");

  return (
    <div className={`flex flex-col ${isIncoming ? "items-start" : "items-end"}`}>
      <div
        className={`group relative min-w-0 rounded-[18px] px-3 py-3 sm:px-4 ${
          // An HTML mail is laid out by its own width, so give it the room up front
          // (an iframe alone would size the bubble to the default 300px).
          mail.body_html ? "w-full lg:w-[88%]" : "max-w-[92%] sm:max-w-[78%]"
        } ${
          isIncoming
            ? `rounded-bl-md bg-card shadow-card ${mail.unread ? "ring-2 ring-sky-500/70" : ""}`
            : isDraft
              ? "rounded-br-md border-[1.5px] border-dashed border-brand-muted/50 bg-card/70"
              : "bubble-me rounded-br-md"
        }`}
      >
        <div className="mb-1 flex items-center justify-between gap-3">
          <span className="flex min-w-0 items-center gap-1.5">
            {mail.pinned && (
              <span title={t("Pinned")} className="shrink-0 text-signal-red">
                <Pin size={12} className="fill-current" />
              </span>
            )}
            <span className="truncate text-xs font-semibold text-brand-dark">{mail.subject || t("(no subject)")}</span>
            {mail.important && (
              <span title={t("Important")} className="shrink-0 text-amber-500">
                <Star size={13} className="fill-current" />
              </span>
            )}
          </span>
          {mail.sent_status && (
            <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${statusChip.cls}`}>
              {t(statusChip.label)}
            </span>
          )}
        </div>
        {mail.table_format && (
          <div className="mb-2">
            <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] font-semibold uppercase text-brand-dark">
              {mail.table_format === "PO_MATERIALS" ? t("PO Material Table") : t("Supplier Reply Table")}
            </span>
          </div>
        )}
        {mail.body_html ? (
          // The real email (includes its own material table).
          <EmailHtmlView html={mail.body_html} />
        ) : pipeTableBody ? (
          <PlainTextWithTables
            text={cutQuotedReply(mail.body)}
            className="text-sm leading-relaxed text-brand-dark"
          />
        ) : (
          <>
            {bodyText && (
              <p className="whitespace-pre-wrap text-sm leading-relaxed text-brand-dark">
                {formatPlainMail(truncate(bodyText, tableRows.length > 0 ? 1200 : 600))}
              </p>
            )}
            {tableRows.length > 0 && <ThreadMessageTable rows={tableRows} />}
          </>
        )}
        <AttachmentChips items={mail.attachments} endpointFor={attachmentEndpoint} />
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-brand-muted">
          <span>{fmtTime(mail.sent_at ?? mail.received_at ?? mail.created_at)}</span>
          <span>·</span>
          <span className={`rounded px-1.5 py-0.5 font-semibold ${kindChip.cls}`}>{t(kindChip.label)}</span>
          <span>·</span>
          <span>{isIncoming ? (mail.sender_email || mail.supplier_name || t("Supplier")) : (mail.supplier_name ?? t("You"))}</span>
          {canRead && (
            <button
              type="button"
              onClick={onToggleRead}
              title={mail.unread ? t("Click to mark as read") : t("Click to mark as unread")}
              aria-label={mail.unread ? t("Mark as read") : t("Mark as unread")}
              aria-pressed={!mail.unread}
              className={`ml-auto inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold active:scale-[0.97] ${
                mail.unread
                  ? "border-sky-500/60 bg-sky-500/10 text-sky-600 hover:bg-sky-500/20"
                  : "border-brand-border bg-subtle text-brand-muted hover:text-brand-dark"
              }`}
            >
              {mail.unread ? (
                <span className="h-2 w-2 rounded-full bg-sky-500" />
              ) : (
                <Check size={12} />
              )}
              {mail.unread ? t("Unread") : t("Read")}
            </button>
          )}
          {hasMenu && (
            <div className={`relative ${canRead ? "" : "ml-auto"}`}>
              <button
                type="button"
                onClick={() => setMenuOpen((v) => !v)}
                aria-label={t("Mail options")}
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                title={t("Mail options")}
                className="grid h-6 w-6 place-items-center rounded-full text-brand-muted hover:bg-subtle hover:text-brand-dark"
              >
                <MoreHorizontal size={14} />
              </button>
              {menuOpen && (
                <>
                  <div className="fixed inset-0 z-30" onClick={() => setMenuOpen(false)} aria-hidden />
                  <div
                    role="menu"
                    className={`absolute bottom-7 z-40 w-48 overflow-hidden rounded-xl border border-brand-border bg-card py-1 text-xs text-brand-dark shadow-lg ${
                      isIncoming ? "left-0" : "right-0"
                    }`}
                  >
                    {canRead && (
                      <MailMenuItem
                        icon={mail.unread ? <MailCheck size={14} /> : <Mail size={14} />}
                        label={mail.unread ? t("Mark as read") : t("Mark as unread")}
                        onClick={() => {
                          setMenuOpen(false);
                          onToggleRead?.();
                        }}
                      />
                    )}
                    {onSetFlags && (
                      <>
                        <MailMenuItem
                          icon={<Star size={14} className={mail.important ? "fill-amber-500 text-amber-500" : ""} />}
                          label={mail.important ? t("Remove from important") : t("Mark as important")}
                          onClick={() => {
                            setMenuOpen(false);
                            onSetFlags({ important: !mail.important });
                          }}
                        />
                        <MailMenuItem
                          icon={<Pin size={14} className={mail.pinned ? "fill-signal-red text-signal-red" : ""} />}
                          label={mail.pinned ? t("Unpin email") : t("Pin email")}
                          onClick={() => {
                            setMenuOpen(false);
                            onSetFlags({ pinned: !mail.pinned });
                          }}
                        />
                      </>
                    )}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
        <button
          onClick={onAssign}
          className="absolute -left-9 top-2 rounded-full border border-brand-border bg-card p-1.5 text-brand-muted opacity-0 shadow transition-opacity hover:text-signal-red group-hover:opacity-100"
          title={t("Assign task from this mail")}
        >
          <UserPlus size={12} />
        </button>
      </div>
    </div>
  );
}

function isIncomingMail(mail: CommHubMessage): boolean {
  return mail.direction === "INCOMING";
}

function MailMenuItem({ icon, label, onClick }: { icon: React.ReactNode; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      role="menuitem"
      onClick={onClick}
      className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-subtle"
    >
      <span className="text-brand-muted">{icon}</span>
      {label}
    </button>
  );
}

function ThreadMessageTable({ rows }: { rows: ThreadTableRow[] }) {
  const { t } = useT();
  return (
    <div className="hub-scroll mt-3 overflow-x-auto rounded border border-brand-border bg-card">
      <table className="min-w-full text-xs">
        <thead className="bg-subtle">
          <tr>
            {["CRM No", "Material Name", "Qty", "UOM", "Due Date", "Status", "Commitment Date", "Remark"].map((header) => (
              <th
                key={header}
                className="whitespace-nowrap border-b border-brand-border px-2 py-1.5 text-left font-semibold text-brand-dark"
              >
                {t(header)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.crm_no || row.material_name || "row"}-${index}`} className="border-t border-brand-border">
              <td className="whitespace-nowrap px-2 py-1.5 font-mono">{row.crm_no || "-"}</td>
              <td className="max-w-[280px] truncate px-2 py-1.5" title={row.material_name || ""}>
                {row.material_name || "-"}
              </td>
              <td className="whitespace-nowrap px-2 py-1.5">{fmtTableQty(row.qty)}</td>
              <td className="whitespace-nowrap px-2 py-1.5">{row.uom || "-"}</td>
              <td className="whitespace-nowrap px-2 py-1.5">{fmtTableDate(row.due_date)}</td>
              <td className="whitespace-nowrap px-2 py-1.5">{row.status || "-"}</td>
              <td className="whitespace-nowrap px-2 py-1.5">{fmtTableDate(row.commitment_date)}</td>
              <td className="max-w-[220px] truncate px-2 py-1.5" title={row.remark || ""}>
                {row.remark || "-"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Task card
// ─────────────────────────────────────────────────────────────────────────────
function TaskCard({ task, onToggleDone }: { task: CommunicationTask; onToggleDone: () => void }) {
  const { t } = useT();
  const due = fmtDueDate(task.due_date, t);
  const done = task.status === "DONE";
  const sig = (task.signal || "YELLOW") as TaskSignal;
  return (
    <div
      className={`rounded-lg border bg-card p-3 transition-colors hover:border-signal-red/30 ${done ? "opacity-60" : ""} ${
        sig === "BLACK" ? "border-gray-900/40" : sig === "RED" ? "border-red-200" : "border-brand-border"
      }`}
    >
      <div className="mb-2 flex items-start gap-2">
        <button
          onClick={onToggleDone}
          className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center rounded-full border-2 ${
            done ? "border-emerald-500 bg-emerald-500" : "border-brand-border hover:border-signal-red"
          }`}
          title={done ? t("Reopen") : t("Mark done")}
        >
          {done && <CheckCircle2 size={10} className="text-white" />}
        </button>
        <div className="min-w-0 flex-1">
          <p className={`text-xs font-semibold leading-snug ${done ? "text-brand-muted line-through" : "text-brand-dark"}`}>
            {task.title}
          </p>
          {(task.supplier_po_no || task.supplier_name) && (
            <p className="mt-0.5 truncate text-[10px] text-brand-muted">
              {task.supplier_po_no && <>#{task.supplier_po_no} · </>}
              {task.supplier_name}
            </p>
          )}
        </div>
        <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${SIGNAL_DOT[sig] ?? "bg-subtle"}`} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className={`rounded px-1.5 py-0.5 text-[9px] font-bold ${PRIORITY_CHIP[task.priority as TaskPriority] ?? "bg-subtle text-brand-muted"}`}>
            {t(task.priority)}
          </span>
          {task.assigned_to && (
            <span className="max-w-[100px] truncate text-[10px] text-brand-muted">@{task.assigned_to}</span>
          )}
        </div>
        <div className="flex items-center gap-2 text-[10px] text-brand-muted">
          {task.linked_mail_id && <MessagesSquare size={11} />}
          {task.comments_count > 0 && <span>{t("{n}c", { n: task.comments_count })}</span>}
          <span className={due.overdue && !done ? "font-semibold text-signal-red" : ""}>{due.text}</span>
        </div>
      </div>
    </div>
  );
}
