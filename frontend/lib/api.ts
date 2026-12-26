// Centralized API client and typed helpers.
// Calls go through Next.js rewrites (/api/* → backend /api/*).
import type {
  PoAckStatus,
  MailLogResponse,
  AttachmentMeta,
  SentFeedItem,
  ProcurementRecord,
  ProcurementListResponse,
  DashboardKpis,
  SupplierMaster,
  SupplierAssignmentRow,
  AssignableUser,
  SupplierEmail,
  SupplierEmailAudit,
  MailDraft,
  MailDraftPo,
  MailHistory,
  MailHistoryFilters,
  OutlookComposeRequest,
  OutlookComposeResult,
  ProcurementFilters,
  ProcurementBreakdown,
  ProcurementSyncSummary,
  CommunicationTask,
  CommunicationTaskCreate,
  CommunicationTaskUpdate,
  CommunicationTaskFilters,
  TaskComment,
  TaskActivity,
  TaskAssignee,
  TaskAnalytics,
  WorkloadReport,
  WorkloadSupplierDetail,
  WorkloadUserDetail,
  WorkloadCustomerDetail,
  WorkloadSignalQty,
  WorkloadSignalDetail,
  PoCancelRequestRow,
  CancelRequestResult,
  CommunicationDashboard,
  PortalTaskDashboard,
  CommHubDashboard,
  CommHubSupplier,
  CommHubPO,
  CommHubThread,
  CommHubTasksGrouped,
  CommHubTaskFilters,
  HiAgentHistory,
  HiAgentResponse,
  OtherMailThread,
  PoFollowupGroup,
  PoFollowupListResponse,
  SupplierMaterialCommitment,
  MailEngineSnapshot,
  MailEngineHealth,
  MailConfig,
  SmtpConfigInput,
  ImapConfigInput,
  DraftRule,
  CronJobRow,
  CronJobLog,
  CronJobRunResult,
  CustomerMail,
  CustomerMailListResponse,
  CustomerMailAssignPayload,
  CustomerMailTaskPayload,
  CustomerMailMetaOptions,
  CustomerReply,
  CustomerDraftReply,
  OutboxDraft,
  ChatMessage,
  AiChatResponse,
  AiHealth,
  DelayRiskResponse,
  SupplierScorecard,
  AiMemoryStats,
  BlackFollowupResponse,
  FollowupHistoryResponse,
  BlackFollowupCommandResult,
  AiPromptsMap,
  AiFeedbackInput,
  AuthUser,
  LoginResponse,
  CompanyBrief,
  UserCreatePayload,
  UserUpdatePayload,
  SupplierLogin,
  Asn,
  AsnListResponse,
  AsnSummary,
  AsnCreatePayload,
  AsnEventPayload,
  PortalSummary,
  PortalPoListResponse,
  PortalPoMaterial,
  CommitmentRequestList,
  CommitmentDecisionResult,
  PoReleaseList,
  PoReleaseResult,
  PortalCommitmentItem,
  PortalTask,
  PortalMessage,
  PortalOutlookCompose,
  PortalMe,
  EmployeeSummary,
  EmployeePo,
  EmployeePoListResponse,
  EmployeePoMaterial,
  OrderLine,
  PoDetail,
  EmployeeProvisionResult,
  EmployeeCreatePayload,
  CrmIngestLog,
  AppNotification,
  AdminDigestConfig,
  MailSendWindow,
  TaskBoardColumn,
  TaskAttachment,
  TaskSourceMessage,
  CallDetail,
  CallListResponse,
  CallOwner,
  CallView,
  PaymentRequestDetail,
  PaymentRequestRow,
  PaymentRequestInput,
  PaymentRequestPage,
  PaymentPoOption,
  PaymentDocKind,
  AccountWorkloadSummary,
  AccountWorkloadFilters,
} from "./types";
import { getToken, setToken, LOGIN_PATH } from "./auth-token";

const API = ""; // same-origin, rewritten by next.config.mjs

export type MailLogParams = {
  status?: string; mail_type?: string; search?: string;
  date_from?: string; date_to?: string; page?: number; size?: number;
};

function mailLogQuery(params: MailLogParams): string {
  const q = new URLSearchParams();
  (Object.keys(params) as (keyof MailLogParams)[]).forEach((k) => {
    const v = params[k];
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  return q.toString();
}

/** FastAPI `detail` as readable text: a string, a validation-error list, or
 * `{message, lines: [{MaterialName, PoNo, reason}]}` (PO cancel requests). */
function errorDetailText(detail: unknown): string {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d))).join("; ");
  }
  if (typeof detail === "object") {
    const d = detail as { message?: string; lines?: { PoNo?: string; MaterialName?: string; LineId?: number; reason?: string }[] };
    const lines = (d.lines || [])
      .map((l) => `${l.PoNo ? `PO ${l.PoNo} ` : ""}${l.MaterialName || `line ${l.LineId}`}: ${l.reason}`)
      .join("; ");
    return [d.message, lines].filter(Boolean).join(" — ");
  }
  return String(detail);
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const token = getToken();
  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${API}${path}`, { ...init, headers, cache: "no-store" });

  if (res.status === 401) {
    // Session expired or missing → drop token and bounce to login.
    setToken(null);
    if (
      typeof window !== "undefined" &&
      window.location.pathname !== LOGIN_PATH &&
      // Open pages (PO acknowledgement link) must never bounce to sign-in.
      !window.location.pathname.startsWith("/po-ack/")
    ) {
      window.location.href = LOGIN_PATH;
      // Suppress the error toast while the redirect navigation is in flight.
      return new Promise<T>(() => {});
    }
  }
  if (!res.ok) {
    let detail = "";
    try { detail = errorDetailText((await res.json()).detail); } catch { /* ignore */ }
    throw new Error(`${res.status} ${res.statusText} ${detail}`.trim());
  }
  if (res.status === 204) return undefined as unknown as T;
  return (await res.json()) as T;
}

export const api = {
  dashboard: (filters: { owner_emp_code?: string } = {}) => {
    const q = new URLSearchParams();
    if (filters.owner_emp_code) q.append("owner_emp_code", filters.owner_emp_code);
    const qs = q.toString();
    return http<DashboardKpis>(`/api/procurement/dashboard${qs ? `?${qs}` : ""}`);
  },

  listProcurement: (filters: ProcurementFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<ProcurementListResponse>(`/api/procurement${qs ? `?${qs}` : ""}`);
  },

  procurementBreakdown: (filters: ProcurementFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (k === "page" || k === "size") return; // pagination is irrelevant to aggregates
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<ProcurementBreakdown>(`/api/procurement/breakdown${qs ? `?${qs}` : ""}`);
  },

  getProcurement: (id: number) => http<ProcurementRecord>(`/api/procurement/${id}`),

  updateProcurement: (id: number, body: Partial<ProcurementRecord>) =>
    http<ProcurementRecord>(`/api/procurement/${id}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  syncProcurement: (rows: any[]) =>
    http<ProcurementSyncSummary>(
      "/api/procurement/sync",
      { method: "POST", body: JSON.stringify(rows) },
    ),

  // Manually trigger a live CRM ingestion run (manager+).
  crmSyncNow: () =>
    http<{ ok?: boolean; status?: string; created?: number; updated?: number; skipped?: number; errors?: number; fetched?: number; generated?: number }>(
      "/api/procurement/crm-sync",
      { method: "POST" },
    ),

  // Admin-only CRM fetch history (added/changed per fetch).
  crmIngestionLogs: (limit = 50) =>
    http<CrmIngestLog[]>(`/api/procurement/crm-ingestion-logs?limit=${limit}`),

  // Mail Log: every outgoing message with recipients, status and hold state.
  mailLog: (params: MailLogParams = {}) => {
    const qs = mailLogQuery(params);
    return http<MailLogResponse>(`/api/mail-log${qs ? `?${qs}` : ""}`);
  },
  mailLogExportUrl: (params: MailLogParams = {}) => {
    const qs = mailLogQuery({ ...params, page: undefined, size: undefined });
    return `/api/mail-log/export${qs ? `?${qs}` : ""}`;
  },

  // Admin-only: every PO line with a cancellation request (+ Excel export URL).
  poViewCancelRequests: () =>
    http<{ items: PoCancelRequestRow[]; total: number }>("/api/po-view/cancel-requests"),
  poViewCancelRequestsExportUrl: () => "/api/po-view/cancel-requests/export",

  // Admin-only live check of Hariom's newer quantity API (PoQty/GrnQty/PendQty),
  // run from the server — the only host the CRM accepts calls from.
  crmQtyApiProbe: () =>
    http<{ result: string; live: boolean }>("/api/procurement/crm-quantity-api-probe"),

  listSuppliers: () => http<SupplierMaster[]>("/api/suppliers"),
  getSupplier: (id: number) => http<SupplierMaster>(`/api/suppliers/${id}`),
  updateSupplier: (id: number, body: Partial<SupplierMaster>) =>
    http<SupplierMaster>(`/api/suppliers/${id}`, { method: "PUT", body: JSON.stringify(body) }),

  // Supplier -> people assignment
  listSupplierAssignments: (params: { search?: string; page?: number; size?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.search) q.set("search", params.search);
    if (params.page) q.set("page", String(params.page));
    if (params.size) q.set("size", String(params.size));
    const qs = q.toString();
    return http<{ suppliers: SupplierAssignmentRow[]; total: number; page: number; size: number }>(
      `/api/supplier-assignments${qs ? `?${qs}` : ""}`,
    );
  },
  assignableUsers: () =>
    http<{ users: AssignableUser[] }>("/api/supplier-assignments/assignable-users"),
  setSupplierAssignees: (supplierId: number, user_ids: number[]) =>
    http<SupplierAssignmentRow>(`/api/supplier-assignments/${supplierId}`, {
      method: "PUT",
      body: JSON.stringify({ user_ids }),
    }),

  // Admin Purchase Orders view (all POs + detail + whole-PO cancel)
  poViewList: (params: { search?: string; page?: number; size?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.search) q.set("search", params.search);
    if (params.page) q.set("page", String(params.page));
    if (params.size) q.set("size", String(params.size));
    const qs = q.toString();
    return http<{ items: EmployeePo[]; total: number; page: number; size: number }>(
      `/api/po-view/pos${qs ? `?${qs}` : ""}`,
    );
  },
  poViewDetail: (supplierPoNo: string, supplierName?: string) =>
    http<PoDetail>(
      `/api/po-view/pos/${encodeURIComponent(supplierPoNo)}/detail${
        supplierName ? `?supplier_name=${encodeURIComponent(supplierName)}` : ""
      }`,
    ),
  // Material-wise Orders view
  poViewLines: (params: {
    search?: string; owner?: string; signal?: string; po_status?: string;
    date_from?: string; date_to?: string; include_closed?: boolean;
    page?: number; size?: number;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== false) q.set(k, String(v));
    });
    const qs = q.toString();
    return http<{ items: OrderLine[]; total: number; page: number; size: number }>(
      `/api/po-view/lines${qs ? `?${qs}` : ""}`,
    );
  },
  poViewLineOwners: () =>
    http<{ owners: { emp_code: string; name: string }[] }>(`/api/po-view/line-owners`),
  poViewLineCancel: (recordId: number, remark?: string) =>
    http<{ procurement_record_id: number; cancellation_status: string }>(
      `/api/po-view/lines/${recordId}/request-cancel`,
      { method: "POST", body: JSON.stringify({ remark: remark || null }) },
    ),

  /** One ERP cancel request for any set of material lines, across POs. */
  poViewCreateCancelRequest: (lineIds: number[], remark: string) =>
    http<CancelRequestResult>(`/api/po-view/cancel-requests`, {
      method: "POST",
      body: JSON.stringify({ line_ids: lineIds, remark }),
    }),
  poViewResendUnsentCancelRequests: () =>
    http<{ requests: number; sent: number; failed: number;
           results: { request_id: string; raised: boolean; reason?: string | null; erp_request_no?: string | null }[] }>(
      `/api/po-view/cancel-requests/resend-unsent`,
      { method: "POST" },
    ),
  poViewResendCancelRequest: (requestId: string) =>
    http<{ request_id: string; external: CancelRequestResult["external"] }>(
      `/api/po-view/cancel-requests/${encodeURIComponent(requestId)}/resend`,
      { method: "POST" },
    ),

  poViewRequestCancel: (supplierPoNo: string, supplierName?: string, remark?: string) =>
    http<{ supplier_po_no: string; cancellation_status: string; records_updated: number }>(
      `/api/po-view/pos/${encodeURIComponent(supplierPoNo)}/request-cancel${
        supplierName ? `?supplier_name=${encodeURIComponent(supplierName)}` : ""
      }`,
      { method: "POST", body: JSON.stringify({ remark: remark || null }) },
    ),

  listSupplierEmails: () => http<SupplierEmail[]>("/api/supplier-emails"),
  createSupplierEmail: (body: Partial<SupplierEmail>) =>
    http<SupplierEmail>("/api/supplier-emails", { method: "POST", body: JSON.stringify(body) }),
  updateSupplierEmail: (id: number, body: Partial<SupplierEmail>) =>
    http<SupplierEmail>(`/api/supplier-emails/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteSupplierEmail: (id: number) =>
    http<void>(`/api/supplier-emails/${id}`, { method: "DELETE" }),
  supplierEmailAudit: (limit = 200) =>
    http<SupplierEmailAudit[]>(`/api/supplier-emails/audit?limit=${limit}`),

  generateMailDraft: (procurement_record_id: number) =>
    http<MailDraft>("/api/mail-drafts/generate", {
      method: "POST",
      body: JSON.stringify({ procurement_record_id }),
    }),

  generatePoMailDraft: (
    body: { supplier_name: string; supplier_po_no: string; mail_type?: string; force_new?: boolean },
  ) =>
    http<MailDraftPo>("/api/mail-drafts/generate-po", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listPoGroups: (params: {
    signal?: string;
    supplier_name?: string;
    supplier_po_no?: string;
    search?: string;
    page?: number;
    size?: number;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<PoFollowupListResponse>(`/api/po-followups/groups${qs ? `?${qs}` : ""}`);
  },

  getPoGroup: (supplier_name: string, supplier_po_no: string) => {
    const q = new URLSearchParams({ supplier_name, supplier_po_no });
    return http<PoFollowupGroup>(`/api/po-followups/groups/by-key?${q.toString()}`);
  },

  listCommitments: (params: { supplier_po_no?: string; supplier_po_nos?: string; supplier_name?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<SupplierMaterialCommitment[]>(`/api/po-followups/commitments${qs ? `?${qs}` : ""}`);
  },

  listMailHistory: (filters: MailHistoryFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<MailHistory[]>(`/api/mail-history${qs ? `?${qs}` : ""}`);
  },

  getMailHistory: (id: number) => http<MailHistory>(`/api/mail-history/${id}`),
  listMailHistoryByRecord: (id: number) => http<MailHistory[]>(`/api/mail-history/by-record/${id}`),
  listMailHistoryBySubject: (subject: string) =>
    http<MailHistory[]>(`/api/mail-history/by-subject?subject=${encodeURIComponent(subject)}`),
  updateMailHistoryStatus: (id: number, sent_status: string, remarks?: string) =>
    http<MailHistory>(`/api/mail-history/${id}/status`, {
      method: "PUT",
      body: JSON.stringify({ sent_status, remarks }),
    }),

  openOutlookDraft: (body: OutlookComposeRequest) =>
    http<OutlookComposeResult>("/api/mail-drafts/open-outlook", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // ─── Communication Tasks ───────────────────────────────────────────────
  commDashboard: () => http<CommunicationDashboard>("/api/communication/dashboard"),

  listTasks: (filters: CommunicationTaskFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommunicationTask[]>(`/api/communication/tasks${qs ? `?${qs}` : ""}`);
  },

  // One task by id (404 when the caller may not see it).
  getTask: (id: number) => http<CommunicationTask>(`/api/communication/tasks/${id}`),

  createTask: (body: CommunicationTaskCreate) =>
    http<CommunicationTask>("/api/communication/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  updateTask: (id: number, body: CommunicationTaskUpdate) =>
    http<CommunicationTask>(`/api/communication/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  deleteTask: (id: number) =>
    http<void>(`/api/communication/tasks/${id}`, { method: "DELETE" }),

  // ─── Communication Hub (real-data aggregation layer) ──────────────────────
  hubDashboard: () =>
    http<CommHubDashboard>("/api/communication-hub/dashboard"),

  // Recently-sent feed — powers the global "mail sent" toasts.
  sentFeed: (since?: string) =>
    http<{ items: SentFeedItem[]; server_time: string }>(
      `/api/communication-hub/sent-feed${since ? `?since=${encodeURIComponent(since)}` : ""}`,
    ),

  hubSuppliers: () =>
    http<CommHubSupplier[]>("/api/communication-hub/suppliers"),

  hubPosById: (supplierId: number) =>
    http<CommHubPO[]>(`/api/communication-hub/suppliers/${supplierId}/purchase-orders`),

  hubPosByName: (supplierName: string) =>
    http<CommHubPO[]>(
      `/api/communication-hub/purchase-orders?supplier_name=${encodeURIComponent(supplierName)}`,
    ),

  hubOtherMails: (params: { supplier_id?: number | null; supplier_name?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<OtherMailThread[]>(`/api/communication-hub/other-mails?${q.toString()}`);
  },

  hubThread: (params: { supplier_id?: number | null; procurement_record_id?: number | null; supplier_po_no?: string | null; supplier_name?: string | null; non_po_subject?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null) q.append(k, String(v));
    });
    return http<CommHubThread>(`/api/communication-hub/thread?${q.toString()}`);
  },

  hubMarkThreadRead: (params: { supplier_po_no?: string | null; procurement_record_id?: number | null; supplier_id?: number | null; supplier_name?: string | null; non_po_subject?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<{ marked: number; at: string }>(
      `/api/communication-hub/thread/mark-read?${q.toString()}`,
      { method: "POST" },
    );
  },

  // Mark ONE supplier mail read / unread for the caller only.
  hubSetMessageRead: (messageId: number, read: boolean) =>
    http<{ message_id: number; unread: boolean; changed: number }>(
      `/api/communication-hub/messages/${messageId}/read-state?read=${read ? "true" : "false"}`,
      { method: "POST" },
    ),

  // Star (Important) / Pin ONE mail for the caller only.
  hubSetMessageFlags: (messageId: number, flags: { important?: boolean; pinned?: boolean }) => {
    const q = new URLSearchParams();
    if (flags.important !== undefined) q.set("important", String(flags.important));
    if (flags.pinned !== undefined) q.set("pinned", String(flags.pinned));
    return http<{ message_id: number; important: boolean; pinned: boolean }>(
      `/api/communication-hub/messages/${messageId}/flags?${q.toString()}`,
      { method: "POST" },
    );
  },
  hubImportantSuppliers: () =>
    http<{ supplier_name: string; important: number }[]>("/api/communication-hub/important-suppliers"),

  // Gmail-style "Mark as unread" for the caller only (the thread's latest
  // supplier mail gets the unread badge back; other users are not affected).
  hubMarkThreadUnread: (params: { supplier_po_no?: string | null; procurement_record_id?: number | null; supplier_id?: number | null; supplier_name?: string | null; non_po_subject?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<{ marked: number; message_id: number; at: string }>(
      `/api/communication-hub/thread/mark-unread?${q.toString()}`,
      { method: "POST" },
    );
  },

  hubTasks: (params: CommHubTaskFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null) q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommHubTasksGrouped>(`/api/communication-hub/tasks${qs ? `?${qs}` : ""}`);
  },

  hubCreateTask: (body: CommunicationTaskCreate) =>
    http<CommunicationTask>("/api/communication-hub/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  hubUpdateTask: (id: number, body: CommunicationTaskUpdate) =>
    http<CommunicationTask>(`/api/communication-hub/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  hubAiReply: (procurementRecordId: number) =>
    http<{ subject: string; body: string; mail_type: string }>(
      `/api/communication-hub/ai-reply?procurement_record_id=${procurementRecordId}`,
      { method: "POST" },
    ),

  hubReply: (body: {
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    supplier_id?: number | null;
    supplier_name?: string | null;
    subject?: string;
    non_po_subject?: string | null;
    body: string;
    send_email: boolean;
    attachment_ids?: number[];
  }) =>
    http<{ ok: boolean; message_id: number; channel: "email" | "portal"; sent: boolean; emailed_to: string[]; no_email_on_file: boolean }>(
      "/api/communication-hub/reply",
      { method: "POST", body: JSON.stringify(body) },
    ),

  // "Send by Outlook": log the reply + get to/cc/subject/body for a mailto compose.
  hubReplyOutlook: (body: {
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    supplier_id?: number | null;
    supplier_name?: string | null;
    subject?: string;
    non_po_subject?: string | null;
    body: string;
    send_email?: boolean;
    attachment_ids?: number[];
  }) =>
    http<{ ok: boolean; message_id: number; to: string[]; cc: string[]; subject: string; body: string; no_email_on_file: boolean }>(
      "/api/communication-hub/reply-outlook",
      { method: "POST", body: JSON.stringify(body) },
    ),

  // Staff chat-file upload (bind the returned id to a message on send).
  uploadAttachment: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<AttachmentMeta>("/api/attachments/upload", { method: "POST", body });
  },

  hubEscalate: (procurementRecordId: number) =>
    http<{ message: string; mail_draft_id: number; task_id: number; subject: string }>(
      `/api/communication-hub/escalate?procurement_record_id=${procurementRecordId}`,
      { method: "POST" },
    ),

  // Compose — standalone mail to arbitrary supplier/customer recipients.
  hubCompose: (body: {
    audience: "supplier" | "customer";
    to_emails: string[];
    cc_emails?: string[];
    bcc_emails?: string[];
    subject: string;
    body: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    procurement_record_id?: number | null;
    customer_mail_id?: number | null;
    send: boolean;
  }) =>
    http<{ ok: boolean; message_id: number; sent: boolean; status: string; emailed_to?: string[] }>(
      "/api/communication-hub/compose",
      { method: "POST", body: JSON.stringify(body) },
    ),

  hubComposeDraft: (body: {
    audience: "supplier" | "customer";
    instruction: string;
    subject?: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    recipient_name?: string | null;
  }) =>
    http<{ body: string; source: "ai" | "template" }>(
      "/api/communication-hub/compose/draft",
      { method: "POST", body: JSON.stringify(body) },
    ),

  hubAgent: (body: {
    message: string;
    supplier_id?: number | null;
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    customer_mail_id?: number | null;
  }) =>
    http<HiAgentResponse>("/api/communication-hub/agent", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  hubAgentHistory: (procurementRecordId: number) =>
    http<HiAgentHistory>(
      `/api/communication-hub/agent/history?procurement_record_id=${procurementRecordId}`,
    ),

  hubAgentDismissAction: (body: {
    chat_message_id: number;
    action_type: "draft" | "subscription";
    id: number;
  }) =>
    http<{ ok: boolean }>("/api/communication-hub/agent/history/dismiss", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  hubAgentConfirm: (body: { action_type: "draft" | "subscription"; id: number }) =>
    http<{ ok: boolean; status?: string; sent?: boolean }>(
      "/api/communication-hub/agent/confirm",
      { method: "POST", body: JSON.stringify(body) },
    ),

  getSchedulerSettings: () =>
    http<{
      scheduler_intervals_minutes: Record<string, number>;
      followup_intervals_hours: Record<string, number>;
    }>(`/api/settings/scheduler`),

  updateSchedulerIntervals: (values: Record<string, number>) =>
    http<{ scheduler_intervals_minutes: Record<string, number> }>(
      `/api/settings/scheduler`,
      { method: "PUT", body: JSON.stringify(values) },
    ),

  updateFollowupIntervals: (intervals: Record<string, number>) =>
    http<{ followup_intervals_hours: Record<string, number> }>(
      `/api/settings/followup`,
      { method: "PUT", body: JSON.stringify({ intervals }) },
    ),

  getAdminDigest: () =>
    http<{ admin_digest: AdminDigestConfig }>("/api/settings/admin-digest"),

  updateAdminDigest: (values: Partial<AdminDigestConfig>) =>
    http<{ admin_digest: AdminDigestConfig }>("/api/settings/admin-digest", {
      method: "PUT",
      body: JSON.stringify(values),
    }),

  sendAdminDigestTest: () =>
    http<{ sent: boolean; recipients: number; reason?: string }>(
      "/api/settings/admin-digest/test",
      { method: "POST" },
    ),

  getMailWindow: () =>
    http<{ mail_window: MailSendWindow }>("/api/settings/mail-window"),

  updateMailWindow: (
    values: Partial<
      Pick<
        MailSendWindow,
        "enabled" | "timezone" | "start_hour" | "end_hour" | "per_minute_limit" | "send_interval_minutes"
      >
    >,
  ) =>
    http<{ mail_window: MailSendWindow }>("/api/settings/mail-window", {
      method: "PUT",
      body: JSON.stringify(values),
    }),

  listDraftRules: () =>
    http<{ rules: DraftRule[]; followup_intervals_hours: Record<string, number> }>(
      `/api/settings/draft-rules`,
    ),

  updateDraftRule: (
    id: number,
    body: {
      subject_template?: string;
      body_template?: string;
      active?: boolean;
      interval_hours?: number;
    },
  ) =>
    http<{ rule: DraftRule }>(
      `/api/settings/draft-rules/${id}`,
      { method: "PUT", body: JSON.stringify(body) },
    ),

  // ─── Mail Engine (SMTP/IMAP/Cron/Health) ───────────────────────────────
  getMailEngineSnapshot: () =>
    http<MailEngineSnapshot>(`/api/settings/mail-engine`),

  testSmtp: () =>
    http<MailEngineHealth["smtp"]>(`/api/settings/test-smtp`, { method: "POST" }),

  testImap: () =>
    http<MailEngineHealth["imap"]>(`/api/settings/test-imap`, { method: "POST" }),

  // ─── Main mailbox credentials (admin-only edit) ──────────────────────────
  getMailConfig: () => http<MailConfig>(`/api/settings/mail-config`),
  putSmtpConfig: (body: SmtpConfigInput) =>
    http<{ smtp: MailConfig["smtp"] }>(`/api/settings/mail-config/smtp`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  putImapConfig: (body: ImapConfigInput) =>
    http<{ imap: MailConfig["imap"] }>(`/api/settings/mail-config/imap`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  listCronJobs: () =>
    http<{ jobs: CronJobRow[] }>(`/api/settings/cron-jobs`),

  updateCronJob: (job_name: string, body: { enabled?: boolean; interval_minutes?: number }) =>
    http<{ job_name: string; enabled: boolean; interval_minutes: number }>(
      `/api/settings/cron-jobs/${encodeURIComponent(job_name)}`,
      { method: "PUT", body: JSON.stringify(body) },
    ),

  runCronJobNow: (job_name: string) =>
    http<CronJobRunResult>(
      `/api/settings/cron-jobs/${encodeURIComponent(job_name)}/run`,
      { method: "POST" },
    ),

  runAllCronJobs: () =>
    http<{ ran: number; results: CronJobRunResult[] }>(
      `/api/settings/cron-jobs/run-all`,
      { method: "POST" },
    ),

  getCronJobLogs: (params: { job_name?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<{ logs: CronJobLog[] }>(`/api/settings/cron-jobs/logs${qs ? `?${qs}` : ""}`);
  },

  startEngine: () =>
    http<{ ok: boolean; running: boolean; jobs: string[] }>(
      `/api/settings/engine/start`,
      { method: "POST" },
    ),
  stopEngine: () =>
    http<{ ok: boolean; running: boolean; stopped_at: string }>(
      `/api/settings/engine/stop`,
      { method: "POST" },
    ),
  restartEngine: () =>
    http<{ ok: boolean; jobs?: string[]; started_at?: string; reason?: string }>(
      `/api/settings/engine/restart`,
      { method: "POST" },
    ),
  getEngineHealth: () =>
    http<MailEngineHealth>(`/api/settings/engine/health`),

  // ─── Customer Mail Inbox ───────────────────────────────────────────────
  listCustomerMails: (params: {
    status?: string;
    mail_type?: string;
    assigned_to?: string;
    search?: string;
    scope?: "customer" | "other";
    limit?: number;
    offset?: number;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CustomerMailListResponse>(`/api/customer-mails${qs ? `?${qs}` : ""}`);
  },
  getCustomerMail: (id: number) =>
    http<CustomerMail>(`/api/customer-mails/${id}`),
  assignCustomerMail: (id: number, body: CustomerMailAssignPayload) =>
    http<CustomerMail>(`/api/customer-mails/${id}/assign`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  resolveCustomerMail: (id: number, resolution_note?: string) =>
    http<CustomerMail>(`/api/customer-mails/${id}/resolve`, {
      method: "POST",
      body: JSON.stringify({ resolution_note }),
    }),
  createTaskForCustomerMail: (id: number, body: CustomerMailTaskPayload) =>
    http<{ ok: boolean; task_id: number; customer_mail_id: number; linked_task_id: number }>(
      `/api/customer-mails/${id}/create-task`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  getCustomerMailMeta: () =>
    http<CustomerMailMetaOptions>(`/api/customer-mails/meta/options`),

  // Customer reply (Phase 1) + smart draft (Phase 2)
  replyToCustomerMail: (id: number, body: string, subject?: string) =>
    http<{ ok: boolean; message_id: number; status: string; mail_status: string; queued: boolean; sent: boolean }>(
      `/api/customer-mails/${id}/reply`,
      { method: "POST", body: JSON.stringify({ body, subject }) },
    ),
  getCustomerMailReplies: (id: number) =>
    http<CustomerReply[]>(`/api/customer-mails/${id}/replies`),
  // `instruction` is the agent's typed notes, used as the AI prompt when ai=true.
  draftCustomerReply: (id: number, ai = false, instruction?: string) =>
    http<CustomerDraftReply>(
      `/api/customer-mails/${id}/draft-reply${ai ? "?ai=true" : ""}`,
      { method: "POST", body: JSON.stringify({ instruction }) },
    ),

  // Outbound draft approvals (e.g. auto-reply acknowledgements)
  listOutboxDrafts: () => http<OutboxDraft[]>(`/api/communication-hub/drafts`),
  approveMessage: (id: number) =>
    http<{ ok: boolean; message_id: number; status: string }>(
      `/api/communication-hub/messages/${id}/approve`,
      { method: "POST" },
    ),
  discardMessage: (id: number) =>
    http<{ ok: boolean; discarded_id: number }>(
      `/api/communication-hub/messages/${id}/discard`,
      { method: "POST" },
    ),

  // ─── Recorded calls (Call Recording Sync) ─────────────────────────────
  // Everyone sees only their own calls (admins included).
  listCalls: (params: {
    view?: CallView;
    owner_user_id?: number | null;
    q?: string;
    days?: number | null;
    limit?: number;
    offset?: number;
  } = {}) => {
    const q = new URLSearchParams();
    if (params.view && params.view !== "all") q.append("view", params.view);
    if (params.owner_user_id) q.append("owner_user_id", String(params.owner_user_id));
    if (params.q?.trim()) q.append("q", params.q.trim());
    if (params.days) q.append("days", String(params.days));
    if (params.limit) q.append("limit", String(params.limit));
    if (params.offset) q.append("offset", String(params.offset));
    const qs = q.toString();
    return http<CallListResponse>(`/api/calls${qs ? `?${qs}` : ""}`);
  },
  getCall: (id: number) => http<CallDetail>(`/api/calls/${id}`),
  callOwners: () => http<CallOwner[]>(`/api/calls/owners`),
  // Owner or admin. Also deletes the tasks the call created.
  deleteCall: (id: number) =>
    http<{ ok: boolean; id: number; tasks_deleted: number }>(`/api/calls/${id}`, { method: "DELETE" }),

  // ─── Unified Tasks ────────────────────────────────────────────────────
  getTasksDashboard: () =>
    http<CommunicationDashboard & {
      due_today?: number;
      supplier_tasks?: number;
      customer_tasks?: number;
      internal_tasks?: number;
      escalation_tasks?: number;
      call_tasks?: number;
    }>(`/api/tasks/dashboard`),

  listUnifiedTasks: (params: {
    task_source?: string;
    status?: string;
    assigned_to?: string;
    supplier_name?: string;
    supplier_po_no?: string;
    customer_mail_id?: number;
    overdue?: boolean;
    limit?: number;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== false) q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommunicationTask[]>(`/api/tasks${qs ? `?${qs}` : ""}`);
  },

  hubSendMail: (mail_history_id: number) =>
    http<{ mail_history_id: number; send_result: any }>(
      `/api/communication-hub/send-mail?mail_history_id=${mail_history_id}`,
      { method: "POST" },
    ),

  // ─── Task collaboration ──────────────────────────────────────────────
  listTaskComments: (taskId: number) =>
    http<TaskComment[]>(`/api/tasks/${taskId}/comments`),

  addTaskComment: (taskId: number, comment: string, created_by?: string) =>
    http<TaskComment>(`/api/tasks/${taskId}/comments`, {
      method: "POST",
      body: JSON.stringify({ comment, created_by }),
    }),

  listTaskActivity: (taskId: number) =>
    http<TaskActivity[]>(`/api/tasks/${taskId}/activity`),

  // Board columns (admin edits; every user type reads its own scoped route).
  taskBoardColumns: () =>
    http<{ columns: TaskBoardColumn[]; colors: string[] }>("/api/tasks/board-columns"),
  saveTaskBoardColumns: (columns: Partial<TaskBoardColumn>[]) =>
    http<{ columns: TaskBoardColumn[]; colors: string[] }>("/api/tasks/board-columns", {
      method: "PUT",
      body: JSON.stringify({ columns }),
    }),

  // Files attached to a task.
  listTaskAttachments: (taskId: number) =>
    http<TaskAttachment[]>(`/api/tasks/${taskId}/attachments`),
  uploadTaskAttachment: (taskId: number, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<TaskAttachment>(`/api/tasks/${taskId}/attachments`, { method: "POST", body });
  },
  deleteTaskAttachment: (taskId: number, attachmentId: number) =>
    http<void>(`/api/tasks/${taskId}/attachments/${attachmentId}`, { method: "DELETE" }),

  listAssignees: () => http<TaskAssignee[]>("/api/communication/assignees"),

  // Mention candidates for /hi: assignable users + recent customers.
  // NOT for assignee/watcher pickers (use listAssignees for those).
  listMentionTargets: () => http<TaskAssignee[]>("/api/communication/mention-targets"),

  generateTaskAiSummary: (taskId: number) =>
    http<CommunicationTask>(`/api/tasks/${taskId}/ai-summary`, { method: "POST" }),

  taskAnalytics: () => http<TaskAnalytics>("/api/communication/analytics"),

  taskAnalyticsExportUrl: () => `/api/communication/analytics/export`,
  // "My tasks" .xlsx (tasks the caller created / is assigned / watches).
  myTasksExportUrl: () => "/api/tasks/export/mine",
  // Source mail block (subject/sender/date/excerpt + attachments) on a task.
  taskSourceMessage: (taskId: number) =>
    http<{ source: TaskSourceMessage | null }>(`/api/tasks/${taskId}/source-message`),

  // ─── Auth ─────────────────────────────────────────────────────────────
  login: (identifier: string, password: string, company?: string) => {
    // Staff/suppliers sign in by email; employees by username (no '@').
    const base = identifier.includes("@")
      ? { email: identifier, password }
      : { username: identifier, password };
    const body = company ? { ...base, company } : base;
    return http<LoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },

  listCompanies: () => http<CompanyBrief[]>("/api/auth/companies"),

  switchCompany: (company: string) =>
    http<LoginResponse>("/api/auth/switch-company", {
      method: "POST",
      body: JSON.stringify({ company }),
    }),

  me: () => http<AuthUser>("/api/auth/me"),

  changePassword: (current_password: string, new_password: string) =>
    http<{ ok: boolean }>("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),

  // ─── User management (admin) ──────────────────────────────────────────
  listUsers: (params: { role?: string; is_active?: boolean; search?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<AuthUser[]>(`/api/users${qs ? `?${qs}` : ""}`);
  },

  createUser: (body: UserCreatePayload) =>
    http<AuthUser>("/api/users", { method: "POST", body: JSON.stringify(body) }),

  updateUser: (id: number, body: UserUpdatePayload) =>
    http<AuthUser>(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }),

  resetUserPassword: (id: number, new_password: string) =>
    http<{ ok: boolean; user_id: number }>(`/api/users/${id}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ new_password }),
    }),

  deleteUser: (id: number) =>
    http<{ ok: boolean; deleted_id: number }>(`/api/users/${id}`, { method: "DELETE" }),

  listRoles: () => http<{ roles: string[] }>("/api/users/meta/roles"),

  // ─── AI assistant ─────────────────────────────────────────────────────
  aiChat: (messages: ChatMessage[], use_tools?: boolean) =>
    http<AiChatResponse>("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify({ messages, use_tools }),
    }),
  aiHealth: () => http<AiHealth>("/api/ai/health"),
  aiTools: () => http<{ agent_enabled: boolean; tools: string[] }>("/api/ai/tools"),

  // Triage + summarize a customer mail
  triageCustomerMail: (id: number) =>
    http<{ ok: boolean; mail_id: number; category: string; urgency: string; action: string; summary: string }>(
      `/api/ai/triage/customer-mail/${id}`,
      { method: "POST" },
    ),
  summarizeCustomerMail: (id: number) =>
    http<{ ok: boolean; mail_id: number; summary: string }>(
      `/api/ai/summary/customer-mail/${id}`,
      { method: "POST" },
    ),

  // Semantic memory (RAG)
  aiMemoryStats: () => http<AiMemoryStats>("/api/ai/memory/stats"),
  aiMemoryBackfill: (limit = 500) =>
    http<{ enabled: boolean; indexed: number; skipped: number }>(
      `/api/ai/memory/backfill?limit=${limit}`,
      { method: "POST" },
    ),

  // ─── AI insights: delay risk + supplier scorecards ────────────────────
  getDelayRisk: (params: { band?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<DelayRiskResponse>(`/api/ai/insights/delay-risk${qs ? `?${qs}` : ""}`);
  },
  rescoreDelayRisk: () =>
    http<{ updated: number; by_band: Record<string, number>; ran_at: string }>(
      "/api/ai/insights/delay-risk/rescore",
      { method: "POST" },
    ),
  getSupplierScorecards: (limit = 100) =>
    http<{ count: number; items: SupplierScorecard[] }>(
      `/api/ai/insights/suppliers?limit=${limit}`,
    ),
  getSupplierScorecard: (name: string) =>
    http<SupplierScorecard>(`/api/ai/insights/suppliers/${encodeURIComponent(name)}`),
  getBlackFollowups: (limit = 100) =>
    http<BlackFollowupResponse>(`/api/ai/insights/black-followups?limit=${limit}`),
  getFollowupHistory: (params: { signal?: string; outcome?: string; supplier_po_no?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<FollowupHistoryResponse>(`/api/ai/insights/followup-history${qs ? `?${qs}` : ""}`);
  },
  // Editable system prompts (manager)
  getAiPrompts: () => http<{ prompts: AiPromptsMap }>("/api/ai/prompts"),
  saveAiPrompts: (prompts: Record<string, string | null>) =>
    http<{ prompts: AiPromptsMap }>("/api/ai/prompts", {
      method: "PUT",
      body: JSON.stringify({ prompts }),
    }),
  // AI feedback capture (tuning dataset)
  submitAiFeedback: (f: AiFeedbackInput) =>
    http<{ ok: boolean; id: number }>("/api/ai/feedback", {
      method: "POST",
      body: JSON.stringify(f),
    }),
  // Tell the AI what to follow up on for a PO. send=false → preview only;
  // send=true → queue + send to the supplier (manager only).
  blackFollowupCommand: (supplier_po_no: string, instruction: string, send = false) =>
    http<BlackFollowupCommandResult>("/api/ai/insights/black-followups/command", {
      method: "POST",
      body: JSON.stringify({ supplier_po_no, instruction, send }),
    }),

  // Employee-scoped Black Follow-ups — mirror of the three admin endpoints above,
  // restricted to the employee's owned POs (byte-identical response shapes). The
  // employee may send on their own PO (ownership is the authorization).
  eportalGetBlackFollowups: (limit = 100) =>
    http<BlackFollowupResponse>(`/api/eportal/ai/insights/black-followups?limit=${limit}`),
  eportalGetFollowupHistory: (params: { signal?: string; outcome?: string; supplier_po_no?: string; limit?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<FollowupHistoryResponse>(`/api/eportal/ai/insights/followup-history${qs ? `?${qs}` : ""}`);
  },
  eportalBlackFollowupCommand: (supplier_po_no: string, instruction: string, send = false) =>
    http<BlackFollowupCommandResult>("/api/eportal/ai/insights/black-followups/command", {
      method: "POST",
      body: JSON.stringify({ supplier_po_no, instruction, send }),
    }),

  // ─── Supplier login management (admin) ────────────────────────────────
  listSupplierLogins: (supplierId?: number) =>
    http<SupplierLogin[]>(
      `/api/supplier-accounts${supplierId != null ? `?supplier_id=${supplierId}` : ""}`,
    ),
  resetSupplierLogin: (userId: number) =>
    http<{ ok: boolean; email: string; temp_password: string; emailed: boolean }>(
      `/api/supplier-accounts/${userId}/reset-password`,
      { method: "POST" },
    ),
  activateSupplierLogin: (userId: number) =>
    http<SupplierLogin>(`/api/supplier-accounts/${userId}/activate`, { method: "POST" }),
  deactivateSupplierLogin: (userId: number) =>
    http<SupplierLogin>(`/api/supplier-accounts/${userId}/deactivate`, { method: "POST" }),

  // ─── Internal ASN view (staff) ────────────────────────────────────────
  listAsns: (params: { tab?: string; status?: string; search?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<AsnListResponse>(`/api/asns${qs ? `?${qs}` : ""}`);
  },
  asnSummary: () => http<AsnSummary>("/api/asns/summary"),
  getAsn: (id: number) => http<Asn>(`/api/asns/${id}`),
  updateAsn: (id: number, body: Partial<AsnCreatePayload> & { alert?: boolean; alert_reason?: string; submit?: boolean }) =>
    http<Asn>(`/api/asns/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  addAsnEvent: (id: number, body: AsnEventPayload) =>
    http<Asn>(`/api/asns/${id}/events`, { method: "POST", body: JSON.stringify(body) }),
  // Pull fresh courier checkpoints on demand (drawer open). Fail-safe server-side.
  refreshAsnTracking: (id: number) =>
    http<Asn>(`/api/asns/${id}/refresh-tracking`, { method: "POST" }),

  // ─── Admin workload report ─────────────────────────────────────────────
  workloadReport: () => http<WorkloadReport>("/api/reports/workload"),
  workloadUserDetail: (userId: number) =>
    http<WorkloadUserDetail>(`/api/reports/workload/users/${userId}`),
  workloadSupplierDetail: (supplierId: number) =>
    http<WorkloadSupplierDetail>(`/api/reports/workload/suppliers/${supplierId}`),
  workloadCustomerDetail: (name: string, signal?: string) =>
    http<WorkloadCustomerDetail>(
      `/api/reports/workload/customer-detail?name=${encodeURIComponent(name)}${signal ? `&signal=${encodeURIComponent(signal)}` : ""}`,
    ),
  workloadCustomerSignalLines: (name: string, signal: string) =>
    http<WorkloadSignalQty>(
      `/api/reports/workload/customer-detail/signal-lines?name=${encodeURIComponent(name)}&signal=${encodeURIComponent(signal)}`,
    ),
  workloadSignalDetail: (signal: string) =>
    http<WorkloadSignalDetail>(`/api/reports/workload/signal-detail?signal=${encodeURIComponent(signal)}`),
  workloadSignalLines: (signal: string) =>
    http<WorkloadSignalQty>(`/api/reports/workload/signal-detail/lines?signal=${encodeURIComponent(signal)}`),
  workloadSignalExportUrl: (signal: string) =>
    `/api/reports/workload/signal-detail/export?signal=${encodeURIComponent(signal)}`,
  workloadExportUrl: () => `/api/reports/workload/export`,
  workloadUserExportUrl: (userId: number) => `/api/reports/workload/users/${userId}/export`,
  workloadSupplierExportUrl: (supplierId: number) =>
    `/api/reports/workload/suppliers/${supplierId}/export`,
  workloadCustomerExportUrl: (name: string, signal?: string) =>
    `/api/reports/workload/customer-detail/export?name=${encodeURIComponent(name)}${signal ? `&signal=${encodeURIComponent(signal)}` : ""}`,

  // ─── Commitment-date approvals (staff + employee portal) ───────────────
  commitmentApprovals: (params: { status?: string; mine?: boolean; search?: string } = {}, scope: "staff" | "employee" = "staff") => {
    const q = new URLSearchParams();
    if (params.status) q.append("status", params.status);
    if (params.mine && scope === "staff") q.append("mine", "true");
    if (params.search) q.append("search", params.search);
    const base = scope === "employee" ? "/api/eportal/commitment-approvals" : "/api/commitment-approvals";
    const qs = q.toString();
    return http<CommitmentRequestList>(`${base}${qs ? `?${qs}` : ""}`);
  },
  approveCommitments: (ids: number[], scope: "staff" | "employee" = "staff") =>
    http<CommitmentDecisionResult>(
      `${scope === "employee" ? "/api/eportal" : "/api"}/commitment-approvals/approve`,
      { method: "POST", body: JSON.stringify({ ids }) },
    ),
  rejectCommitment: (id: number, reason: string, scope: "staff" | "employee" = "staff", askedDate?: string | null) =>
    http<CommitmentDecisionResult>(
      `${scope === "employee" ? "/api/eportal" : "/api"}/commitment-approvals/${id}/reject`,
      { method: "POST", body: JSON.stringify({ reason, asked_date: askedDate || null }) },
    ),

  // PO release gate (staff app or employee portal).
  poApprovals: (params: { status?: string; mine?: boolean; search?: string } = {}, scope: "staff" | "employee" = "staff") => {
    const q = new URLSearchParams();
    if (params.status) q.append("status", params.status);
    if (params.mine && scope === "staff") q.append("mine", "true");
    if (params.search) q.append("search", params.search);
    const base = scope === "employee" ? "/api/eportal/po-approvals" : "/api/po-approvals";
    const qs = q.toString();
    return http<PoReleaseList>(`${base}${qs ? `?${qs}` : ""}`);
  },
  releasePos: (keys: string[], scope: "staff" | "employee" = "staff") =>
    http<PoReleaseResult>(
      `${scope === "employee" ? "/api/eportal" : "/api"}/po-approvals/release`,
      { method: "POST", body: JSON.stringify({ keys }) },
    ),
  holdPo: (key: string, reason: string, scope: "staff" | "employee" = "staff") =>
    http<PoReleaseResult>(
      `${scope === "employee" ? "/api/eportal" : "/api"}/po-approvals/hold`,
      { method: "POST", body: JSON.stringify({ key, reason }) },
    ),

  // ─── Supplier portal (supplier accounts only) ─────────────────────────
  portalMe: () => http<PortalMe>("/api/portal/me"),
  portalSummary: () => http<PortalSummary>("/api/portal/summary"),
  portalPos: () => http<PortalPoListResponse>("/api/portal/pos"),
  portalPoMaterials: (supplierPoNo: string) =>
    http<PortalPoMaterial[]>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/materials`),
  submitPortalCommitments: (supplierPoNo: string, items: PortalCommitmentItem[]) =>
    http<PortalPoMaterial[]>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/commitments`, {
      method: "POST",
      body: JSON.stringify({ items }),
    }),
  portalPoTasks: (supplierPoNo: string) =>
    http<PortalTask[]>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/tasks`),
  // PO acknowledgement from the supplier portal PO page (same service as the mail link).
  portalPoAckStatus: (supplierPoNo: string) =>
    http<PoAckStatus>(`/api/portal/po-ack/${encodeURIComponent(supplierPoNo)}`),
  portalPoAck: (supplierPoNo: string) =>
    http<PoAckStatus>(`/api/portal/po-ack/${encodeURIComponent(supplierPoNo)}`, { method: "POST" }),
  portalEscalate: (supplierPoNo: string, reason?: string | null) =>
    http<{ ok: boolean; already_escalated: boolean; task_id: number }>(
      `/api/portal/pos/${encodeURIComponent(supplierPoNo)}/escalate`,
      { method: "POST", body: JSON.stringify({ reason: reason || null }) },
    ),
  // Supplier-raised issue → task for the buyer team.
  portalRaiseIssue: (body: { subject: string; description?: string; supplier_po_no?: string | null }) =>
    http<{ ok: boolean; task_id: number }>("/api/portal/issues", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  // Read-only Task Manager view (backend nulls internal fields server-side).
  portalTasks: () => http<CommunicationTask[]>("/api/portal/tasks"),
  portalTaskBoardColumns: () =>
    http<{ columns: TaskBoardColumn[]; colors: string[] }>("/api/portal/tasks/board-columns"),
  portalTasksDashboard: () => http<PortalTaskDashboard>("/api/portal/tasks/dashboard"),
  portalPoMessages: (supplierPoNo: string) =>
    http<PortalMessage[]>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/messages`),
  sendPortalPoMessage: (supplierPoNo: string, body: string, subject?: string, attachmentIds?: number[]) =>
    http<PortalMessage>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/messages`, {
      method: "POST",
      body: JSON.stringify({ body, subject, attachment_ids: attachmentIds ?? [] }),
    }),
  // Addressing for the supplier's "Open in Outlook" mail (company inbox + PO subject).
  portalPoOutlook: (supplierPoNo: string) =>
    http<PortalOutlookCompose>(`/api/portal/pos/${encodeURIComponent(supplierPoNo)}/outlook`),
  // Supplier chat-file upload (bind the returned id to a message on send).
  portalUploadAttachment: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<AttachmentMeta>("/api/portal/attachments/upload", { method: "POST", body });
  },
  // Clear the unread-inbound badge for a supplier's PO thread.
  portalMarkPoRead: (supplierPoNo: string) =>
    http<{ marked: number }>(
      `/api/portal/pos/${encodeURIComponent(supplierPoNo)}/messages/mark-read`,
      { method: "POST" },
    ),
  portalAsnSummary: () => http<AsnSummary>("/api/portal/asns/summary"),
  portalAsns: (params: { tab?: string; search?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<AsnListResponse>(`/api/portal/asns${qs ? `?${qs}` : ""}`);
  },
  getPortalAsn: (id: number) => http<Asn>(`/api/portal/asns/${id}`),
  createPortalAsn: (body: AsnCreatePayload) =>
    http<Asn>("/api/portal/asns", { method: "POST", body: JSON.stringify(body) }),
  updatePortalAsn: (id: number, body: Partial<AsnCreatePayload> & { alert?: boolean; alert_reason?: string; submit?: boolean }) =>
    http<Asn>(`/api/portal/asns/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  addPortalAsnEvent: (id: number, body: AsnEventPayload) =>
    http<Asn>(`/api/portal/asns/${id}/events`, { method: "POST", body: JSON.stringify(body) }),
  refreshPortalAsnTracking: (id: number) =>
    http<Asn>(`/api/portal/asns/${id}/refresh-tracking`, { method: "POST" }),

  // ─── Employee portal (employee accounts only) ─────────────────────────
  eportalMe: () =>
    http<{ id: number; username: string | null; full_name: string | null; emp_code: string | null; must_change_password: boolean }>(
      "/api/eportal/me",
    ),
  eportalSummary: () => http<EmployeeSummary>("/api/eportal/summary"),

  // Employee-scoped shipments + customer mails (own POs / allocated-to-me only).
  eportalAsnSummary: () => http<AsnSummary>("/api/eportal/asns/summary"),
  eportalListAsns: (params: { tab?: string; status?: string; search?: string } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<AsnListResponse>(`/api/eportal/asns${qs ? `?${qs}` : ""}`);
  },
  eportalGetAsn: (id: number) => http<Asn>(`/api/eportal/asns/${id}`),
  eportalRefreshAsnTracking: (id: number) =>
    http<Asn>(`/api/eportal/asns/${id}/refresh-tracking`, { method: "POST" }),
  eportalListMails: (params: { search?: string; status?: string; limit?: number; scope?: "customer" | "other" } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<{ items: CustomerMail[]; total: number }>(`/api/eportal/mails${qs ? `?${qs}` : ""}`);
  },
  eportalGetMailReplies: (id: number) =>
    http<CustomerReply[]>(`/api/eportal/mails/${id}/replies`),
  eportalReplyToMail: (id: number, body: string) =>
    http<{ ok: boolean; message_id: number; queued: boolean; mail_status: string }>(
      `/api/eportal/mails/${id}/reply`,
      { method: "POST", body: JSON.stringify({ body }) },
    ),
  eportalDraftMailReply: (id: number, ai = false) =>
    http<CustomerDraftReply>(
      `/api/eportal/mails/${id}/draft-reply${ai ? "?ai=true" : ""}`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  // PO Follow-ups (mirrors the staff /api/procurement endpoints, scoped to the
  // employee's owned records — IDENTICAL response shapes + query building so the
  // staff store/components can be reused verbatim).
  eportalDashboard: () => http<DashboardKpis>("/api/eportal/procurement/dashboard"),
  eportalProcurement: (filters: ProcurementFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<ProcurementListResponse>(`/api/eportal/procurement${qs ? `?${qs}` : ""}`);
  },
  eportalBreakdown: (filters: ProcurementFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (k === "page" || k === "size") return;
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<ProcurementBreakdown>(`/api/eportal/procurement/breakdown${qs ? `?${qs}` : ""}`);
  },

  eportalPos: () => http<EmployeePoListResponse>("/api/eportal/pos"),
  eportalPoMaterials: (supplierPoNo: string, supplierName?: string) =>
    http<EmployeePoMaterial[]>(
      `/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/materials${
        supplierName ? `?supplier_name=${encodeURIComponent(supplierName)}` : ""
      }`,
    ),
  eportalPoDetail: (supplierPoNo: string, supplierName?: string) =>
    http<PoDetail>(
      `/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/detail${
        supplierName ? `?supplier_name=${encodeURIComponent(supplierName)}` : ""
      }`,
    ),
  eportalRequestPoCancel: (supplierPoNo: string, supplierName?: string, remark?: string) =>
    http<{ supplier_po_no: string; cancellation_status: string; records_updated: number }>(
      `/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/request-cancel${
        supplierName ? `?supplier_name=${encodeURIComponent(supplierName)}` : ""
      }`,
      { method: "POST", body: JSON.stringify({ remark: remark || null }) },
    ),
  // Employee "My Workload" — the admin per-user workload detail, for the caller.
  eportalWorkload: () => http<WorkloadUserDetail>("/api/eportal/workload"),
  eportalWorkloadExportUrl: () => "/api/eportal/workload/export",
  // Staff "My Workload": the same per-user report, always for the logged-in user.
  myWorkload: () => http<WorkloadUserDetail>("/api/me/workload"),
  myWorkloadExportUrl: () => "/api/me/workload/export",

  // Employee "My Orders" — admin Orders shape, hard-scoped server-side.
  eportalOrders: (params: {
    search?: string;
    signal?: string;
    po_status?: string;
    date_from?: string;
    date_to?: string;
    include_closed?: boolean;
    page?: number;
    size?: number;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<{ items: OrderLine[]; total: number; page: number; size: number }>(
      `/api/eportal/orders${qs ? `?${qs}` : ""}`,
    );
  },
  eportalCreateCancelRequest: (lineIds: number[], remark: string) =>
    http<CancelRequestResult>(`/api/eportal/cancel-requests`, {
      method: "POST",
      body: JSON.stringify({ line_ids: lineIds, remark }),
    }),
  eportalOrderLineCancel: (recordId: number, remark?: string) =>
    http<{ ok?: boolean }>(`/api/eportal/orders/${recordId}/request-cancel`, {
      method: "POST",
      body: JSON.stringify({ remark: remark || null }),
    }),

  eportalPoMessages: (supplierPoNo: string) =>
    http<PortalMessage[]>(`/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/messages`),
  eportalSendMessage: (supplierPoNo: string, body: string, subject?: string, attachmentIds?: number[]) =>
    http<PortalMessage>(`/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/messages`, {
      method: "POST",
      body: JSON.stringify({ body, subject, attachment_ids: attachmentIds ?? [] }),
    }),
  // Clear the unread-inbound badge for an employee's PO thread.
  eportalMarkPoRead: (supplierPoNo: string) =>
    http<{ marked: number }>(
      `/api/eportal/pos/${encodeURIComponent(supplierPoNo)}/messages/mark-read`,
      { method: "POST" },
    ),

  // Full-parity Task Manager (scoped to the employee's owned POs).
  eportalTasks: (filters: {
    status?: string;
    task_source?: string;
    supplier_po_no?: string;
    overdue?: boolean;
  } = {}) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "" && v !== false) q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommunicationTask[]>(`/api/eportal/tasks${qs ? `?${qs}` : ""}`);
  },
  eportalTasksDashboard: () => http<PortalTaskDashboard>("/api/eportal/tasks/dashboard"),
  eportalAssignees: () => http<TaskAssignee[]>("/api/eportal/assignees"),
  eportalCreateTask: (body: CommunicationTaskCreate) =>
    http<CommunicationTask>("/api/eportal/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  eportalUpdateTask: (id: number, patch: CommunicationTaskUpdate) =>
    http<CommunicationTask>(`/api/eportal/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  eportalDeleteTask: (id: number) =>
    http<void>(`/api/eportal/tasks/${id}`, { method: "DELETE" }),
  eportalTaskComments: (id: number) =>
    http<TaskComment[]>(`/api/eportal/tasks/${id}/comments`),
  eportalTaskBoardColumns: () =>
    http<{ columns: TaskBoardColumn[]; colors: string[] }>("/api/eportal/tasks/board-columns"),
  eportalTaskAttachments: (id: number) =>
    http<TaskAttachment[]>(`/api/eportal/tasks/${id}/attachments`),
  eportalUploadTaskAttachment: (id: number, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<TaskAttachment>(`/api/eportal/tasks/${id}/attachments`, { method: "POST", body });
  },
  eportalMyTasksExportUrl: () => "/api/eportal/tasks/export/mine",
  eportalTaskSourceMessage: (id: number) =>
    http<{ source: TaskSourceMessage | null }>(`/api/eportal/tasks/${id}/source-message`),
  eportalDeleteTaskAttachment: (id: number, attachmentId: number) =>
    http<void>(`/api/eportal/tasks/${id}/attachments/${attachmentId}`, { method: "DELETE" }),
  eportalAddTaskComment: (id: number, comment: string) =>
    http<TaskComment>(`/api/eportal/tasks/${id}/comments`, {
      method: "POST",
      body: JSON.stringify({ comment }),
    }),

  // ─── Employee Communication Hub (mirrors /api/communication-hub/*, ──────
  // scoped to the employee's owned POs — BYTE-IDENTICAL response shapes).
  eportalHubDashboard: () =>
    http<CommHubDashboard>("/api/eportal/hub/dashboard"),

  eportalHubSuppliers: () =>
    http<CommHubSupplier[]>("/api/eportal/hub/suppliers"),

  eportalHubPos: (params: { supplier_name?: string; supplier_id?: number } = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommHubPO[]>(`/api/eportal/hub/pos${qs ? `?${qs}` : ""}`);
  },

  eportalHubOtherMails: (params: { supplier_id?: number | null; supplier_name?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<OtherMailThread[]>(`/api/eportal/hub/other-mails?${q.toString()}`);
  },

  eportalHubThread: (params: { supplier_id?: number | null; procurement_record_id?: number | null; supplier_po_no?: string | null; supplier_name?: string | null; non_po_subject?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null) q.append(k, String(v));
    });
    return http<CommHubThread>(`/api/eportal/hub/thread?${q.toString()}`);
  },

  eportalHubMarkThreadRead: (params: { supplier_po_no?: string | null; procurement_record_id?: number | null; supplier_id?: number | null; supplier_name?: string | null; non_po_subject?: string | null }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<{ marked: number; at: string }>(
      `/api/eportal/hub/thread/mark-read?${q.toString()}`,
      { method: "POST" },
    );
  },

  eportalHubTasks: (params: CommHubTaskFilters = {}) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null) q.append(k, String(v));
    });
    const qs = q.toString();
    return http<CommHubTasksGrouped>(`/api/eportal/hub/tasks${qs ? `?${qs}` : ""}`);
  },

  eportalHubCreateTask: (body: CommunicationTaskCreate) =>
    http<CommunicationTask>("/api/eportal/hub/tasks", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  eportalHubUpdateTask: (id: number, body: CommunicationTaskUpdate) =>
    http<CommunicationTask>(`/api/eportal/hub/tasks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  eportalHubAiReply: (procurementRecordId: number) =>
    http<{ subject: string; body: string; mail_type: string }>(
      `/api/eportal/hub/ai-reply?procurement_record_id=${procurementRecordId}`,
      { method: "POST" },
    ),

  eportalHubReply: (body: {
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    supplier_id?: number | null;
    supplier_name?: string | null;
    subject?: string;
    non_po_subject?: string | null;
    body: string;
    send_email: boolean;
    attachment_ids?: number[];
  }) =>
    http<{ ok: boolean; message_id: number; channel: "email" | "portal"; sent: boolean; emailed_to: string[]; no_email_on_file: boolean }>(
      "/api/eportal/hub/reply",
      { method: "POST", body: JSON.stringify(body) },
    ),

  eportalHubReplyOutlook: (body: {
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    supplier_id?: number | null;
    supplier_name?: string | null;
    subject?: string;
    non_po_subject?: string | null;
    body: string;
    send_email?: boolean;
    attachment_ids?: number[];
  }) =>
    http<{ ok: boolean; message_id: number; to: string[]; cc: string[]; subject: string; body: string; no_email_on_file: boolean }>(
      "/api/eportal/hub/reply-outlook",
      { method: "POST", body: JSON.stringify(body) },
    ),

  // Employee chat-file upload (bind the returned id to a message on send).
  eportalUploadAttachment: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<AttachmentMeta>("/api/eportal/attachments/upload", { method: "POST", body });
  },

  eportalHubEscalate: (procurementRecordId: number) =>
    http<{ message: string; mail_draft_id: number; task_id: number; subject: string }>(
      `/api/eportal/hub/escalate?procurement_record_id=${procurementRecordId}`,
      { method: "POST" },
    ),

  eportalHubAgent: (body: {
    message: string;
    supplier_id?: number | null;
    procurement_record_id?: number | null;
    supplier_po_no?: string | null;
    customer_mail_id?: number | null;
  }) =>
    http<HiAgentResponse>("/api/eportal/hub/agent", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  eportalHubAgentHistory: (procurementRecordId: number) =>
    http<HiAgentHistory>(
      `/api/eportal/hub/agent/history?procurement_record_id=${procurementRecordId}`,
    ),

  eportalHubAgentDismissAction: (body: {
    chat_message_id: number;
    action_type: "draft" | "subscription";
    id: number;
  }) =>
    http<{ ok: boolean }>("/api/eportal/hub/agent/history/dismiss", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  eportalHubAgentConfirm: (body: { action_type: "draft" | "subscription"; id: number }) =>
    http<{ ok: boolean; status?: string; sent?: boolean }>(
      "/api/eportal/hub/agent/confirm",
      { method: "POST", body: JSON.stringify(body) },
    ),

  eportalHubSendMail: (mail_history_id: number) =>
    http<{ mail_history_id: number; send_result: any }>(
      `/api/eportal/hub/send-mail?mail_history_id=${mail_history_id}`,
      { method: "POST" },
    ),

  eportalHubAssignees: () => http<TaskAssignee[]>("/api/eportal/hub/assignees"),

  eportalHubMentionTargets: () => http<TaskAssignee[]>("/api/eportal/hub/mention-targets"),

  eportalHubCommitments: (params: { supplier_po_no: string; supplier_po_nos?: string; supplier_name?: string }) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
    });
    return http<SupplierMaterialCommitment[]>(`/api/eportal/hub/commitments?${q.toString()}`);
  },

  // Employee-scoped compose (own suppliers/POs only; no customer audience).
  eportalCompose: (body: {
    audience: "supplier" | "customer";
    to_emails: string[];
    cc_emails?: string[];
    bcc_emails?: string[];
    subject: string;
    body: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    procurement_record_id?: number | null;
    send: boolean;
  }) =>
    http<{ ok: boolean; message_id: number; sent: boolean; status: string; emailed_to?: string[] }>(
      "/api/eportal/hub/compose",
      { method: "POST", body: JSON.stringify(body) },
    ),

  eportalComposeDraft: (body: {
    audience: "supplier" | "customer";
    instruction: string;
    subject?: string;
    supplier_name?: string | null;
    supplier_po_no?: string | null;
    recipient_name?: string | null;
  }) =>
    http<{ body: string; source: "ai" | "template" }>(
      "/api/eportal/hub/compose/draft",
      { method: "POST", body: JSON.stringify(body) },
    ),

  eportalHubSupplierEmails: () =>
    http<{ supplier_name: string; to_emails: string[]; cc_emails: string[] }[]>(
      "/api/eportal/hub/supplier-emails",
    ),

  eportalHubApproveMessage: (id: number) =>
    http<{ ok: boolean; message_id: number; status: string }>(
      `/api/eportal/hub/messages/${id}/approve`,
      { method: "POST" },
    ),

  eportalHubDiscardMessage: (id: number) =>
    http<{ ok: boolean; discarded_id: number }>(
      `/api/eportal/hub/messages/${id}/discard`,
      { method: "POST" },
    ),

  // ─── Employee login management (admin) ────────────────────────────────
  listEmployeeLogins: () => http<AuthUser[]>("/api/employee-accounts"),
  importEmployeeSheet: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return http<EmployeeProvisionResult>("/api/employee-accounts/import-sheet", { method: "POST", body });
  },
  createEmployeeLogin: (body: EmployeeCreatePayload) =>
    http<{ ok: boolean; id: number; username: string; full_name?: string | null; emp_code?: string | null; temp_password: string }>(
      "/api/employee-accounts",
      { method: "POST", body: JSON.stringify(body) },
    ),
  updateEmployeeLogin: (
    userId: number,
    body: {
      email?: string;
      full_name?: string | null;
      can_manage_supplier_assignments?: boolean;
      can_manage_email_master?: boolean;
    },
  ) =>
    http<AuthUser>(`/api/employee-accounts/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // ── Employee portal: Supplier Assignment + Email Master (per-employee flags) ──
  eportalManageSupplierAssignments: (params: { search?: string; page?: number; size?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.search) q.set("search", params.search);
    if (params.page) q.set("page", String(params.page));
    if (params.size) q.set("size", String(params.size));
    const qs = q.toString();
    return http<{ suppliers: SupplierAssignmentRow[]; total: number; page: number; size: number }>(
      `/api/eportal/manage/supplier-assignments${qs ? `?${qs}` : ""}`,
    );
  },
  eportalManageAssignableUsers: () =>
    http<{ users: AssignableUser[] }>("/api/eportal/manage/supplier-assignments/assignable-users"),
  eportalManageSetAssignees: (supplierId: number, user_ids: number[]) =>
    http<SupplierAssignmentRow>(`/api/eportal/manage/supplier-assignments/${supplierId}`, {
      method: "PUT",
      body: JSON.stringify({ user_ids }),
    }),
  eportalManageSuppliers: () =>
    http<{ id: number; supplier_name: string; is_active: boolean }[]>("/api/eportal/manage/suppliers"),
  eportalManageSupplierEmails: () => http<SupplierEmail[]>("/api/eportal/manage/supplier-emails"),
  eportalManageCreateSupplierEmail: (body: Partial<SupplierEmail>) =>
    http<SupplierEmail>("/api/eportal/manage/supplier-emails", { method: "POST", body: JSON.stringify(body) }),
  eportalManageUpdateSupplierEmail: (id: number, body: Partial<SupplierEmail>) =>
    http<SupplierEmail>(`/api/eportal/manage/supplier-emails/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  resetEmployeeLogin: (userId: number) =>
    http<{
      ok: boolean;
      id: number;
      username: string | null;
      full_name: string | null;
      temp_password: string;
      email: string | null;
      emailed: boolean;
    }>(
      `/api/employee-accounts/${userId}/reset-password`,
      { method: "POST" },
    ),
  activateEmployeeLogin: (userId: number) =>
    http<AuthUser>(`/api/employee-accounts/${userId}/activate`, { method: "POST" }),
  deactivateEmployeeLogin: (userId: number) =>
    http<AuthUser>(`/api/employee-accounts/${userId}/deactivate`, { method: "POST" }),
  deleteEmployeeLogin: (userId: number) =>
    http<{ ok: boolean; deleted: number }>(`/api/employee-accounts/${userId}`, { method: "DELETE" }),
  downloadEmployeeCredentials: async (
    items: { full_name?: string | null; username?: string | null; temp_password?: string | null }[],
  ) => {
    const token = getToken();
    const res = await fetch("/api/employee-accounts/credentials.xlsx", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(items),
    });
    if (!res.ok) throw new Error("Could not download credentials");
    return res.blob();
  },

  // ─── Notifications (staff + supplier) ─────────────────────────────────
  listNotifications: (limit = 30) =>
    http<AppNotification[]>(`/api/notifications?limit=${limit}`),
  notificationsUnreadCount: () =>
    http<{ count: number }>("/api/notifications/unread-count"),
  markNotificationRead: (id: number) =>
    http<{ ok: boolean }>(`/api/notifications/${id}/read`, { method: "POST" }),
  markAllNotificationsRead: () =>
    http<{ ok: boolean; updated: number }>("/api/notifications/read-all", { method: "POST" }),
};

// ─── Payment requests (requester) ─────────────────────────────────────────
/** Staff requesters use /api/payment-requests; employee-portal logins use
 *  /api/eportal/payment-requests. Same endpoints, scoped to the caller. */
export type PaymentRequesterBase = "/api/payment-requests" | "/api/eportal/payment-requests";

function qs(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  const out = q.toString();
  return out ? `?${out}` : "";
}

export function paymentRequestApi(base: PaymentRequesterBase) {
  return {
    list: (p: { view?: string; q?: string; page?: number; size?: number } = {}) =>
      http<PaymentRequestPage>(`${base}${qs(p)}`),
    poOptions: (q?: string) => http<PaymentPoOption[]>(`${base}/po-options${qs({ q })}`),
    get: (id: number) => http<PaymentRequestDetail>(`${base}/${id}`),
    create: (body: PaymentRequestInput & { submit?: boolean }) =>
      http<PaymentRequestDetail>(base, { method: "POST", body: JSON.stringify(body) }),
    update: (id: number, body: PaymentRequestInput & { version?: number }) =>
      http<PaymentRequestDetail>(`${base}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    submit: (id: number, version?: number) =>
      http<PaymentRequestDetail>(`${base}/${id}/submit`, { method: "POST", body: JSON.stringify({ version }) }),
    remove: (id: number) => http<{ ok: boolean }>(`${base}/${id}`, { method: "DELETE" }),
    upload: (id: number, kind: PaymentDocKind, file: File) => {
      const body = new FormData();
      body.append("doc_kind", kind);
      body.append("file", file);
      return http<{ id: number; filename: string }>(`${base}/${id}/attachments`, { method: "POST", body });
    },
    downloadUrl: (id: number, attId: number) => `${base}/${id}/attachments/${attId}/download`,
  };
}

// ─── Account Workload Report (role `account` + admin) ─────────────────────
const AW = "/api/account-workload";

export const accountWorkloadApi = {
  summary: (f: AccountWorkloadFilters) => http<AccountWorkloadSummary>(`${AW}/summary${qs(f)}`),
  list: (f: AccountWorkloadFilters, p: { page?: number; size?: number; sort?: string } = {}) =>
    http<PaymentRequestPage>(`${AW}/requests${qs({ ...f, ...p })}`),
  changes: () => http<{ token: string }>(`${AW}/changes`),
  exportUrl: (f: AccountWorkloadFilters) => `${AW}/export${qs(f)}`,
  // The sheet lists every company; `company` (a row's company_key) sends a row
  // action to that row's company. Without it the logged-in company is used.
  get: (id: number, company?: string | null) =>
    http<PaymentRequestDetail>(`${AW}/requests/${id}${qs({ company_key: company ?? undefined })}`),
  /** Edit one sheet cell. `expected` = the value the user saw (409 if it changed since). */
  editCell: (id: number, field: string, value: unknown, expected: unknown, company?: string | null) =>
    http<PaymentRequestRow>(`${AW}/requests/${id}${qs({ company_key: company ?? undefined })}`, {
      method: "PATCH", body: JSON.stringify({ field, value, expected }),
    }),
  upload: (id: number, kind: PaymentDocKind, file: File, company?: string | null) => {
    const body = new FormData();
    body.append("doc_kind", kind);
    body.append("file", file);
    return http<{ id: number; filename: string }>(
      `${AW}/requests/${id}/attachments${qs({ company_key: company ?? undefined })}`, { method: "POST", body },
    );
  },
  downloadUrl: (id: number, attId: number, company?: string | null) =>
    `${AW}/requests/${id}/attachments/${attId}/download${qs({ company_key: company ?? undefined })}`,
};

/** Public PO acknowledgement (signed mail link, no login). Sent WITHOUT the
 *  session token so a logged-in browser can't change the tenant or trigger the
 *  401 → login bounce; the company comes from the signed token. */
export async function publicPoAck(token: string, method: "GET" | "POST" = "POST"): Promise<PoAckStatus> {
  const res = await fetch(`${API}/api/po-ack/${encodeURIComponent(token)}`, {
    method,
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail || ""; } catch { /* ignore */ }
    throw new Error(detail || `${res.status} ${res.statusText}`);
  }
  return (await res.json()) as PoAckStatus;
}

async function publicAckFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}/api/po-ack/${path}`, { cache: "no-store", ...init });
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json()).detail || ""; } catch { /* ignore */ }
    throw new Error(detail || `${res.status} ${res.statusText}`);
  }
  return (await res.json()) as T;
}

/** The PO's lines + commitment state, from the signed no-login link. */
export function publicPoAckMaterials(token: string): Promise<PortalPoMaterial[]> {
  return publicAckFetch<PortalPoMaterial[]>(`${encodeURIComponent(token)}/materials`);
}

/** YES to the date the buyer asked for on a rejection (approved at once). */
export function publicPoAckAcceptDate(token: string, procurementRecordId: number): Promise<PortalPoMaterial[]> {
  return publicAckFetch<PortalPoMaterial[]>(`${encodeURIComponent(token)}/accept-date`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ procurement_record_id: procurementRecordId }),
  });
}

/** Committed dispatch dates from the no-login link → buyer approval requests. */
export function publicPoAckCommit(token: string, items: PortalCommitmentItem[]): Promise<PortalPoMaterial[]> {
  return publicAckFetch<PortalPoMaterial[]>(`${encodeURIComponent(token)}/commitments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items }),
  });
}

export default api;
