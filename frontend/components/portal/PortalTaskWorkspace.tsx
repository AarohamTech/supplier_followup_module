"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";
import {
  Flame,
  Search,
  RefreshCcw,
  Plus,
  X,
  MessageSquare,
  Link2,
  ArrowUpCircle,
  Loader2,
  Lock,
  Paperclip,
  PanelRightClose,
  PanelRightOpen,
} from "@/components/icons";

import { AttachButton, AttachmentDropArea } from "@/components/attachments/Attachments";
import { AssigneePicker } from "@/components/tasks/AssigneePicker";
import SourceMailBlock from "@/components/tasks/SourceMailBlock";
import TaskCallBlock, { ReviewBadge, sourceLabel } from "@/components/calls/TaskCallBlock";
import { ExportButton } from "@/components/reports/WorkloadShared";
import {
  AssignedByMePanel,
  CommentComposer,
  QuickFilterChips,
  TaskAttachmentsSection,
  columnDot,
  groupTasks,
  matchesQuickFilter,
  useBoardColumns,
  type QuickFilter,
  type TaskAttachmentAdapter,
} from "@/components/tasks/board";
import { useAuth } from "@/lib/auth";
import { fmtDate as fmtDateIn, fmtDateTime as fmtDateTimeIn } from "@/lib/format";
import { LanguageToggle, type Lang, useErrorText, useT } from "@/lib/i18n";
import type {
  CommunicationTask,
  CommunicationTaskCreate,
  CommunicationTaskUpdate,
  PortalTaskDashboard,
  TaskAssignee,
  TaskBoardColumn,
  TaskComment,
  TaskSource,
  TaskSourceMessage,
  TaskStatus,
} from "@/lib/types";

// ─── Constants (mirror the admin Task Manager) ──────────────────────────────
const SOURCE_OPTIONS: { value: TaskSource | ""; label: string }[] = [
  { value: "", label: "All sources" },
  { value: "SUPPLIER", label: "Supplier" },
  { value: "CUSTOMER", label: "Customer" },
  { value: "INTERNAL", label: "Internal" },
  { value: "ESCALATION", label: "Escalation" },
  { value: "CALL", label: "From calls (AI)" },
];

const PRIORITY_OPTS = ["LOW", "MEDIUM", "HIGH"];

const PRIORITY_BADGE: Record<string, string> = {
  HIGH: "bg-red-50 text-signal-red",
  MEDIUM: "bg-amber-50 text-amber-700",
  LOW: "bg-subtle text-brand-muted",
};

// Escalation reads as BLACK, like the follow-up signals; the rest stay quiet.
const SOURCE_BADGE: Record<string, string> = {
  SUPPLIER: "bg-subtle text-brand-dark",
  CUSTOMER: "bg-subtle text-brand-dark",
  INTERNAL: "bg-subtle text-brand-muted",
  ESCALATION: "bg-ink text-white",
  CALL: "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300",
};

const PANEL_KEY = "eportal-tasks-assigned-panel";

type TaskView = "agenda" | "kanban" | "table";

function signalDot(signal?: string | null) {
  switch ((signal || "").toUpperCase()) {
    case "BLACK":
      return "bg-signal-black";
    case "RED":
      return "bg-signal-red";
    case "YELLOW":
      return "bg-signal-yellow";
    case "GREEN":
      return "bg-signal-green";
    default:
      return "bg-subtle";
  }
}

// English keeps the browser's own date style; Marathi uses Marathi month names.
function fmtDate(value: string | null | undefined, lang: Lang) {
  if (!value) return "—";
  if (lang === "mr") return fmtDateIn(value, "mr");
  try {
    return new Date(value).toLocaleDateString();
  } catch {
    return value;
  }
}

function fmtDateTime(value: string | null | undefined, lang: Lang) {
  if (!value) return "";
  if (lang === "mr") return fmtDateTimeIn(value, "mr");
  try {
    return new Date(value).toLocaleString();
  } catch {
    return value;
  }
}

function ageingDays(value?: string | null) {
  if (!value) return null;
  const created = new Date(value).getTime();
  if (Number.isNaN(created)) return null;
  return Math.max(0, Math.floor((Date.now() - created) / 86400000));
}

function isOverdue(t: CommunicationTask) {
  if (!t.due_date || t.status === "DONE") return false;
  return new Date(t.due_date).getTime() < Date.now();
}

// ─── Adapter + permission contract ──────────────────────────────────────────
export interface PortalTaskAdapter {
  listTasks: (filters?: {
    status?: string;
    task_source?: string;
    supplier_po_no?: string;
    overdue?: boolean;
  }) => Promise<CommunicationTask[]>;
  dashboard: () => Promise<PortalTaskDashboard>;
  boardColumns?: () => Promise<{ columns: TaskBoardColumn[]; colors: string[] }>;
  updateTask?: (id: number, patch: CommunicationTaskUpdate) => Promise<CommunicationTask>;
  createTask?: (payload: CommunicationTaskCreate) => Promise<CommunicationTask>;
  deleteTask?: (id: number) => Promise<void>;
  listAssignees?: () => Promise<TaskAssignee[]>;
  listComments?: (id: number) => Promise<TaskComment[]>;
  addComment?: (id: number, comment: string) => Promise<TaskComment>;
  attachments?: TaskAttachmentAdapter;
  /** "My tasks" .xlsx download URL (shows an Export button when set). */
  exportMineUrl?: string;
  /** Source mail block (mail the task was assigned from) on the detail view. */
  sourceMessage?: (id: number) => Promise<{ source: TaskSourceMessage | null }>;
  /** Calls page of this portal: shows the "From call" block on CALL tasks. */
  callsHref?: string;
}

export interface PortalTaskPermissions {
  canCreate: boolean;
  canEdit: boolean;
  canAssign: boolean;
  canDelete: boolean;
  canComment: boolean;
  readOnly: boolean;
}

function Kpi({
  label,
  value,
  mark,
  valueClass = "",
}: {
  label: string;
  value: number | string | undefined;
  /** Small marker before the label (signal colour). */
  mark?: string;
  valueClass?: string;
}) {
  return (
    <div className="bg-card px-4 py-3">
      <div className="flex items-center gap-1.5 text-[13px] text-brand-muted">
        {mark && <span aria-hidden className={`h-2 w-2 rounded-full ${mark}`} />}
        {label}
      </div>
      <div className={`kpi-num mt-0.5 text-[28px] ${valueClass}`}>{value ?? "—"}</div>
    </div>
  );
}

export default function PortalTaskWorkspace({
  adapter,
  permissions,
  scopeLabel,
  showCompleted = true,
}: {
  adapter: PortalTaskAdapter;
  permissions: PortalTaskPermissions;
  scopeLabel: string;
  /** Show the "Completed" KPI (false for non-admin audiences: completed tasks are admin-only). */
  showCompleted?: boolean;
}) {
  const { t, lang } = useT();
  const errorText = useErrorText();
  const searchParams = useSearchParams();
  const taskParam = searchParams.get("task");
  const { user } = useAuth();
  const board = useBoardColumns(adapter.boardColumns);

  const [dashboard, setDashboard] = useState<PortalTaskDashboard | null>(null);
  const [tasks, setTasks] = useState<CommunicationTask[]>([]);
  const [source, setSource] = useState<TaskSource | "">("");
  const [status, setStatus] = useState<TaskStatus | "">("");
  const [priority, setPriority] = useState("");
  const [search, setSearch] = useState("");
  const [quick, setQuick] = useState<QuickFilter>("all");
  const [view, setView] = useState<TaskView>(permissions.readOnly ? "agenda" : "kanban");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [selected, setSelected] = useState<CommunicationTask | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showPanel, setShowPanel] = useState(true);
  const [assignees, setAssignees] = useState<TaskAssignee[]>([]);

  const internal = !permissions.readOnly;

  useEffect(() => {
    try {
      if (window.localStorage.getItem(PANEL_KEY) === "closed") setShowPanel(false);
    } catch {
      /* per-device preference only */
    }
  }, []);

  const togglePanel = () => {
    setShowPanel((open) => {
      try {
        window.localStorage.setItem(PANEL_KEY, open ? "closed" : "open");
      } catch {
        /* ignore */
      }
      return !open;
    });
  };

  useEffect(() => {
    if (permissions.canAssign && adapter.listAssignees) {
      adapter.listAssignees().then(setAssignees).catch(() => setAssignees([]));
    }
  }, [permissions.canAssign, adapter]);

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      const [dash, list] = await Promise.all([
        adapter.dashboard().catch(() => null),
        adapter.listTasks({
          task_source: source || undefined,
          status: status || undefined,
        }),
      ]);
      if (dash) setDashboard(dash);
      setTasks(list);
    } catch (err) {
      setMessage((err as Error).message);
    } finally {
      setBusy(false);
    }
  }, [adapter, source, status]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Deep link from a task notification (?task=123): open it once loaded.
  const openedParam = useRef<string | null>(null);
  useEffect(() => {
    if (!taskParam || openedParam.current === taskParam) return;
    const hit = tasks.find((x) => String(x.id) === taskParam);
    if (hit) {
      openedParam.current = taskParam;
      setSelected(hit);
    }
  }, [taskParam, tasks]);

  const searched = useMemo(() => {
    return tasks.filter((task) => {
      if (priority && task.priority !== priority) return false;
      if (search) {
        const hay = `${task.title} ${task.description || ""} ${task.supplier_name || ""} ${task.supplier_po_no || ""} ${task.material_name || ""}`.toLowerCase();
        if (!hay.includes(search.toLowerCase())) return false;
      }
      return true;
    });
  }, [tasks, priority, search]);

  const filtered = useMemo(
    () => searched.filter((task) => matchesQuickFilter(task, quick, user)),
    [searched, quick, user],
  );

  // Client-side KPI fallback when the dashboard endpoint is unavailable.
  const kpiCounts = useMemo(() => {
    if (dashboard) return dashboard;
    const open = tasks.filter((task) => task.status !== "DONE");
    return {
      total_tasks: tasks.length,
      todo: tasks.filter((task) => task.status === "TODO").length,
      in_progress: tasks.filter((task) => task.status === "IN_PROGRESS").length,
      waiting: tasks.filter((task) => task.status === "WAITING_SUPPLIER" || task.status === "WAITING_CUSTOMER").length,
      done: tasks.filter((task) => task.status === "DONE").length,
      overdue: open.filter((task) => isOverdue(task)).length,
      due_today: 0,
      critical: tasks.filter((task) => task.priority === "HIGH").length,
      supplier_tasks: tasks.filter((task) => (task.task_source || "SUPPLIER") === "SUPPLIER").length,
      customer_tasks: tasks.filter((task) => task.task_source === "CUSTOMER").length,
      internal_tasks: tasks.filter((task) => task.task_source === "INTERNAL").length,
      escalation_tasks: tasks.filter((task) => task.task_source === "ESCALATION").length,
    } satisfies PortalTaskDashboard;
  }, [dashboard, tasks]);

  const grouped = useMemo(() => groupTasks(filtered, board.visible), [filtered, board.visible]);

  const moveStatus = useCallback(
    async (task: CommunicationTask, next: TaskStatus) => {
      if (!adapter.updateTask) return;
      setBusy(true);
      try {
        const updated = await adapter.updateTask(task.id, { status: next });
        setSelected((cur) => (cur && cur.id === task.id ? updated : cur));
        await refresh();
      } catch (err) {
        setMessage((err as Error).message);
      } finally {
        setBusy(false);
      }
    },
    [adapter, refresh],
  );

  return (
    <div className="page-stack">
      <PortalTaskHeader
        scopeLabel={scopeLabel}
        view={view}
        setView={setView}
        readOnly={permissions.readOnly}
        canCreate={permissions.canCreate && !!adapter.createTask}
        exportMineUrl={adapter.exportMineUrl}
        onCreate={() => setShowCreate(true)}
        onRefresh={refresh}
        busy={busy}
      />

      {message && (
        <div className="flex items-center justify-between rounded-lg bg-red-50 px-3 py-2 text-sm text-signal-red">
          <span>{errorText(message)}</span>
          <button onClick={() => setMessage(null)} aria-label={t("Close")} className="rounded-full p-1 hover:bg-red-100">
            <X size={13} />
          </button>
        </div>
      )}

      {/* KPI strip (supplier: a focused summary of what is on them) */}
      {permissions.readOnly ? (
        <SupplierTaskSummary tasks={tasks} dashboard={dashboard} onPick={setQuick} />
      ) : (
      <section
        aria-label={t(scopeLabel)}
        className={`grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-brand-border bg-brand-border sm:grid-cols-4 ${
          showCompleted ? "lg:grid-cols-8" : "lg:grid-cols-7"
        }`}
      >
        <Kpi label={t("Total")} value={kpiCounts.total_tasks} />
        <Kpi label={t("Open")} value={(kpiCounts.total_tasks ?? 0) - (kpiCounts.done ?? 0)} />
        <Kpi label={t("Overdue")} value={kpiCounts.overdue} mark="bg-signal-red" valueClass={kpiCounts.overdue ? "text-signal-red" : ""} />
        <Kpi label={t("Due Today")} value={kpiCounts.due_today} mark="bg-signal-yellow" />
        <Kpi label={t("Supplier")} value={kpiCounts.supplier_tasks} />
        <Kpi label={t("Customer")} value={kpiCounts.customer_tasks} />
        <Kpi label={t("Escalations")} value={kpiCounts.escalation_tasks} mark="bg-signal-black" />
        {showCompleted && <Kpi label={t("Completed")} value={kpiCounts.done} mark="bg-signal-green" />}
      </section>
      )}

      {/* Filter bar */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <label className="relative min-w-[200px] flex-1">
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("Search title, PO, material…")}
              aria-label={t("Search title, PO, material…")}
              className="input h-10 rounded-[10px] pl-9 text-[15px]"
            />
          </label>
          {internal && (
            <select value={source} onChange={(e) => setSource(e.target.value as TaskSource | "")} className="input h-10 w-auto rounded-[10px] pr-8">
              {SOURCE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{t(o.label)}</option>
              ))}
            </select>
          )}
          <select value={status} onChange={(e) => setStatus(e.target.value as TaskStatus | "")} className="input h-10 w-auto rounded-[10px] pr-8">
            <option value="">{t("All statuses")}</option>
            {board.columns.map((c) => (
              <option key={c.key} value={c.key}>{t(c.label)}</option>
            ))}
          </select>
          <select value={priority} onChange={(e) => setPriority(e.target.value)} className="input h-10 w-auto rounded-[10px] pr-8">
            <option value="">{t("All priority")}</option>
            {PRIORITY_OPTS.map((p) => (
              <option key={p} value={p}>{t(p)}</option>
            ))}
          </select>
          {internal && (
            <button
              type="button"
              onClick={togglePanel}
              className="btn-outline text-xs ml-auto"
              title={showPanel ? t("Hide “Assigned by you”") : t("Show “Assigned by you”")}
            >
              {showPanel ? <PanelRightClose size={13} /> : <PanelRightOpen size={13} />}
              <span className="hidden sm:inline">{t("Assigned by you")}</span>
            </button>
          )}
        </div>
        <QuickFilterChips value={quick} onChange={setQuick} tasks={searched} user={user} showInternal={internal} />
      </div>

      {/* Board / Table + "Assigned by you" */}
      <div className="flex flex-col gap-3 xl:flex-row xl:items-start">
        <div className="min-w-0 flex-1">
          {view === "agenda" ? (
            <TaskAgenda tasks={filtered} columns={board.byKey} onOpen={setSelected} />
          ) : view === "kanban" ? (
            <div className="flex gap-3 overflow-x-auto pb-3">
              {board.visible.map((col) => {
                const list = grouped.get(col.key) ?? [];
                return (
                  <div key={col.key} className="w-72 flex-shrink-0">
                    <div>
                      <div className="mb-2 flex items-center justify-between px-1">
                        <div className="flex items-center gap-2">
                          <span className={`h-2.5 w-2.5 rounded-full ${columnDot(col.color)}`} />
                          <span className="text-[15px] font-semibold text-brand-dark">{t(col.label)}</span>
                        </div>
                        <span className="tabular text-sm text-brand-muted">{list.length}</span>
                      </div>
                      <div className="min-h-[120px] max-h-[calc(100vh-360px)] space-y-2 overflow-y-auto rounded-xl bg-subtle p-2">
                        {list.map((task) => (
                          <PortalTaskCard
                            key={task.id}
                            task={task}
                            showAssignee={internal}
                            showSupplier={internal}
                            onOpen={() => setSelected(task)}
                          />
                        ))}
                        {list.length === 0 && (
                          <div className="rounded-lg border border-dashed border-brand-border py-6 text-center text-[13px] text-brand-muted">{t("No tasks")}</div>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="table-shell">
              <table className="w-full text-[13px]">
                <thead className="border-b border-brand-border bg-subtle/60">
                  <tr className="table-header text-left [&>th]:px-3 [&>th]:py-2.5">
                    <th className="py-2 pr-3">{t("Title")}</th>
                    <th className="py-2 pr-3">{t("Source")}</th>
                    <th className="py-2 pr-3">{t("Status")}</th>
                    <th className="py-2 pr-3">{t("Priority")}</th>
                    <th className="py-2 pr-3">{internal ? t("Supplier / PO") : t("PO")}</th>
                    {internal && <th className="py-2 pr-3">{t("Assignee")}</th>}
                    {internal && <th className="py-2 pr-3">{t("Assigned by")}</th>}
                    <th className="py-2 pr-3">{t("Due")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-brand-border">
                  {filtered.map((task) => {
                    const col = board.byKey.get(task.status);
                    return (
                      <tr key={task.id} className="cursor-pointer hover:bg-subtle/70 [&>td]:px-3" onClick={() => setSelected(task)}>
                        <td className="py-2 pr-3">
                          <div className="font-medium">{task.title}</div>
                          <div className="text-brand-muted truncate max-w-[280px]">{task.material_name}</div>
                        </td>
                        <td className="py-2 pr-3">
                          <span className={`text-[10px] px-1.5 py-0.5 rounded ${SOURCE_BADGE[task.task_source || "SUPPLIER"]}`}>
                            {sourceLabel(task.task_source, t)}
                          </span>
                        </td>
                        <td className="py-2 pr-3">
                          <span className="inline-flex items-center gap-1.5">
                            <span className={`h-2 w-2 rounded-full ${columnDot(col?.color)}`} />
                            {col ? t(col.label) : task.status}
                          </span>
                        </td>
                        <td className="py-2 pr-3">
                          <span className={`text-[10px] px-1.5 py-0.5 rounded ${PRIORITY_BADGE[task.priority] || ""}`}>{t(task.priority)}</span>
                        </td>
                        <td className="py-2 pr-3">
                          {internal && <div>{task.supplier_name || "—"}</div>}
                          <div className={internal ? "text-brand-muted" : ""}>{task.supplier_po_no || (internal ? "" : "—")}</div>
                        </td>
                        {internal && <td className="py-2 pr-3">{task.assigned_to || "—"}</td>}
                        {internal && <td className="py-2 pr-3">{task.assigned_by || "—"}</td>}
                        <td className={`py-2 pr-3 whitespace-nowrap ${isOverdue(task) ? "font-semibold text-signal-red" : ""}`}>
                          {fmtDate(task.due_date, lang)}
                        </td>
                      </tr>
                    );
                  })}
                  {filtered.length === 0 && (
                    <tr>
                      <td className="py-3 text-brand-muted" colSpan={internal ? 8 : 6}>{t("No tasks match these filters.")}</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {internal && showPanel && (
          <AssignedByMePanel tasks={tasks} user={user} columns={board.byKey} onOpen={setSelected} />
        )}
      </div>

      {selected && (
        <PortalTaskDrawer
          task={selected}
          adapter={adapter}
          permissions={permissions}
          assignees={assignees}
          columns={board.columns}
          onClose={() => setSelected(null)}
          onChanged={async (task) => {
            setSelected(task);
            await refresh();
          }}
          onDeleted={async () => {
            setSelected(null);
            await refresh();
          }}
          onMove={moveStatus}
        />
      )}

      {showCreate && permissions.canCreate && adapter.createTask && (
        <PortalTaskCreateForm
          assignees={permissions.canAssign ? assignees : []}
          canAssign={permissions.canAssign}
          statusOptions={board.visible}
          canAttach={!!adapter.attachments?.upload}
          onCancel={() => setShowCreate(false)}
          onSave={async (payload, files) => {
            const created = await adapter.createTask!(payload);
            // Optimistic: close at once and show the new card; files upload in
            // parallel in the background, then only that card + counters refresh.
            setShowCreate(false);
            setTasks((cur) => [created, ...cur.filter((x) => x.id !== created.id)]);
            adapter.dashboard().then(setDashboard).catch(() => {});
            const upload = adapter.attachments?.upload;
            if (upload && files.length) {
              void Promise.allSettled(files.map((f) => upload(created.id, f))).then((results) => {
                const failed = results.find((r): r is PromiseRejectedResult => r.status === "rejected");
                if (failed) {
                  setMessage(t("Task created, but some files failed to upload: {err}", { err: (failed.reason as Error)?.message || "" }));
                }
                const ok = results.filter((r) => r.status === "fulfilled").length;
                setTasks((cur) =>
                  cur.map((x) => (x.id === created.id ? { ...x, attachment_count: (x.attachment_count ?? 0) + ok } : x)),
                );
              });
            }
          }}
        />
      )}
    </div>
  );
}

function PortalTaskCard({
  task,
  showAssignee,
  showSupplier = true,
  onOpen,
}: {
  task: CommunicationTask;
  showAssignee: boolean;
  showSupplier?: boolean;
  onOpen: () => void;
}) {
  const { t, lang } = useT();
  const overdue = isOverdue(task);
  const age = ageingDays(task.created_at);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="w-full rounded-xl bg-card p-3 text-left shadow-card ring-1 ring-brand-border/70 transition-[transform,box-shadow] duration-200 hover:-translate-y-px hover:shadow-float active:scale-[0.98]"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="line-clamp-2 text-[15px] font-semibold leading-snug text-brand-dark">{task.title}</span>
        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${PRIORITY_BADGE[task.priority] || ""}`}>
          {t(task.priority)}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 mt-2">
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${SOURCE_BADGE[task.task_source || "SUPPLIER"]}`}>
          {sourceLabel(task.task_source, t)}
        </span>
        <ReviewBadge task={task} />
        <span className="inline-flex items-center gap-1 text-[11px] text-brand-muted">
          <span className={`h-2 w-2 rounded-full ${signalDot(task.signal)}`} /> {task.signal}
        </span>
        {(task.escalation_level ?? 0) > 0 && (
          <span className="inline-flex items-center gap-0.5 rounded-full bg-ink px-1.5 py-0.5 text-[11px] text-white">
            <Flame size={10} /> L{task.escalation_level}
          </span>
        )}
      </div>
      {showSupplier ? (
        (task.supplier_name || task.supplier_po_no) && (
          <div className="mt-2 truncate text-[13px] text-brand-muted">
            {task.supplier_name || "—"}
            {task.supplier_po_no ? ` · ${task.supplier_po_no}` : ""}
          </div>
        )
      ) : (
        task.supplier_po_no && <div className="mt-2 truncate text-[13px] text-brand-muted">{t("PO {po}", { po: task.supplier_po_no })}</div>
      )}
      {task.material_name && <div className="truncate text-[13px] text-brand-muted">{task.material_name}</div>}
      <div className="mt-2.5 flex items-center justify-between border-t border-brand-border/70 pt-2 text-xs text-brand-muted">
        <span className={overdue ? "font-semibold text-signal-red" : ""}>
          {overdue ? t("Overdue") : t("Due")} {fmtDate(task.due_date, lang)}
        </span>
        <span className="flex items-center gap-2">
          {(task.attachment_count ?? 0) > 0 && (
            <span className="flex items-center gap-0.5">
              <Paperclip size={11} /> {task.attachment_count}
            </span>
          )}
          {age != null && <span>{t("{n}d", { n: age })}</span>}
          {task.comments_count > 0 && (
            <span className="flex items-center gap-0.5">
              <MessageSquare size={11} /> {task.comments_count}
            </span>
          )}
        </span>
      </div>
      {showAssignee && task.assigned_to && (
        <div className="mt-1.5 flex items-center gap-1">
          <span className="h-5 w-5 rounded-full bg-ink text-white text-[9px] flex items-center justify-center">
            {task.assigned_to.slice(0, 2).toUpperCase()}
          </span>
          <span className="text-[11px] text-brand-muted truncate">{task.assigned_to}</span>
        </div>
      )}
    </button>
  );
}

// ─── Header ─────────────────────────────────────────────────────────────────
function PortalTaskHeader({
  scopeLabel,
  view,
  setView,
  readOnly,
  canCreate,
  exportMineUrl,
  onCreate,
  onRefresh,
  busy,
}: {
  scopeLabel: string;
  view: TaskView;
  setView: (v: TaskView) => void;
  readOnly: boolean;
  canCreate: boolean;
  exportMineUrl?: string;
  onCreate: () => void;
  onRefresh: () => void;
  busy: boolean;
}) {
  const { t } = useT();
  // The supplier also gets the agenda (default): tasks grouped by urgency.
  const views: { key: TaskView; label: string }[] = [
    ...(readOnly ? [{ key: "agenda" as const, label: "Agenda" }] : []),
    { key: "kanban", label: "Kanban" },
    { key: "table", label: "Table" },
  ];
  const at = Math.max(0, views.findIndex((v) => v.key === view));
  return (
    <div className="page-header">
      <div className="min-w-0">
        <h1 className="page-title min-w-0 truncate">{t(scopeLabel)}</h1>
        {readOnly && (
          <p className="page-subtitle">{t("What your buyer is tracking with you. Reply on the PO page to move a task forward.")}</p>
        )}
      </div>
      <div className="page-actions">
        <LanguageToggle />
        <div
          className="relative grid rounded-[10px] bg-subtle p-1 text-[13px] font-semibold"
          style={{ gridTemplateColumns: `repeat(${views.length}, minmax(0, 1fr))` }}
        >
          <span
            aria-hidden
            className="absolute inset-y-1 left-1 rounded-lg bg-card shadow-sm transition-transform duration-500 ease-spring"
            style={{ width: `calc(${100 / views.length}% - ${8 / views.length}px)`, transform: `translateX(${at * 100}%)` }}
          />
          {views.map((v) => (
            <button
              key={v.key}
              type="button"
              onClick={() => setView(v.key)}
              aria-pressed={view === v.key}
              className={`relative z-10 rounded-lg px-3.5 py-1.5 ${view === v.key ? "text-brand-dark" : "text-brand-muted hover:text-brand-dark"}`}
            >
              {t(v.label)}
            </button>
          ))}
        </div>
        {exportMineUrl && (
          <ExportButton
            url={exportMineUrl}
            filename={`my-tasks-${new Date().toISOString().slice(0, 10)}.xlsx`}
            label={t("Export my tasks")}
          />
        )}
        {canCreate && (
          <button type="button" onClick={onCreate} className="btn-primary">
            <Plus size={15} /> {t("Create Task")}
          </button>
        )}
        <button
          type="button"
          onClick={onRefresh}
          disabled={busy}
          aria-label={t("Refresh")}
          title={t("Refresh")}
          className="grid h-10 w-10 place-items-center rounded-full text-brand-muted hover:bg-subtle hover:text-brand-dark active:scale-[0.97] disabled:opacity-50"
        >
          <RefreshCcw size={17} className={busy ? "animate-spin" : ""} />
        </button>
      </div>
    </div>
  );
}

// ─── Detail drawer ──────────────────────────────────────────────────────────
function PortalTaskDrawer({
  task,
  adapter,
  permissions,
  assignees,
  columns,
  onClose,
  onChanged,
  onDeleted,
  onMove,
}: {
  task: CommunicationTask;
  adapter: PortalTaskAdapter;
  permissions: PortalTaskPermissions;
  assignees: TaskAssignee[];
  columns: TaskBoardColumn[];
  onClose: () => void;
  onChanged: (t: CommunicationTask) => void | Promise<void>;
  onDeleted: () => void | Promise<void>;
  onMove: (t: CommunicationTask, s: TaskStatus) => void | Promise<void>;
}) {
  const { t, lang } = useT();
  const { user } = useAuth();
  const [comments, setComments] = useState<TaskComment[]>([]);
  const [newComment, setNewComment] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const load = useCallback(async () => {
    if (!adapter.listComments) return;
    try {
      setComments(await adapter.listComments(task.id));
    } catch {
      /* ignore */
    }
  }, [adapter, task.id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function submitComment() {
    if (!newComment.trim() || !adapter.addComment) return;
    setBusy(true);
    try {
      await adapter.addComment(task.id, newComment.trim());
      setNewComment("");
      await load();
    } finally {
      setBusy(false);
    }
  }

  async function patch(body: CommunicationTaskUpdate) {
    if (!adapter.updateTask) return;
    setBusy(true);
    try {
      const updated = await adapter.updateTask(task.id, body);
      await onChanged(updated);
    } finally {
      setBusy(false);
    }
  }

  async function escalate() {
    await patch({
      escalation_level: (task.escalation_level ?? 0) + 1,
      priority: "HIGH",
      signal: "RED",
    });
  }

  async function remove() {
    if (!adapter.deleteTask) return;
    if (!confirm(t("Delete this task? This cannot be undone."))) return;
    setBusy(true);
    try {
      await adapter.deleteTask(task.id);
      await onDeleted();
    } finally {
      setBusy(false);
    }
  }

  const statusCol = columns.find((c) => c.key === task.status);
  const statusOptions = columns.filter((c) => !c.hidden || c.key === task.status);
  const sortedComments = [...comments].sort((a, b) => +new Date(a.created_at) - +new Date(b.created_at));
  const editable = permissions.canEdit && !permissions.readOnly && !!adapter.updateTask;

  const Field = ({ label, children }: { label: string; children: ReactNode }) => (
    <div>
      <div className="text-[11px] font-medium uppercase tracking-wide text-brand-muted mb-1">{label}</div>
      {children}
    </div>
  );

  return (
    // Edit modal: closes via X / Escape only, never on a backdrop click.
    <div className="modal-overlay fixed inset-0 z-50 grid place-items-center bg-black/40 p-2 backdrop-blur-[2px] sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        className="modal-panel relative flex h-[94vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-card shadow-2xl"
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-brand-border flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-brand-muted">
              <span className="font-mono">TASK-{task.id}</span>
              <span className="text-gray-300">•</span>
              <span className="inline-flex items-center gap-1">
                <span className={`h-2 w-2 rounded-full ${columnDot(statusCol?.color)}`} />
                {statusCol ? t(statusCol.label) : task.status}
              </span>
              {!permissions.readOnly && task.assigned_by && (
                <>
                  <span className="text-gray-300">•</span>
                  <span>{t("Assigned by {name}", { name: task.assigned_by })}</span>
                </>
              )}
              {permissions.readOnly && (
                <span className="inline-flex items-center gap-1 text-[10px] font-medium text-amber-700 bg-amber-50 px-1.5 py-0.5 rounded">
                  <Lock size={10} /> {t("Read only")}
                </span>
              )}
            </div>
            <h2 className="mt-0.5 font-display text-2xl font-semibold leading-tight tracking-[-0.015em] text-brand-dark">{task.title}</h2>
          </div>
          <button onClick={onClose} className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-brand-muted hover:bg-subtle active:scale-[0.97]" aria-label={t("Close")}>
            <X size={18} />
          </button>
        </div>

        {/* Body: main + sidebar, each scrolling on its own */}
        <div className="flex-1 min-h-0 grid md:grid-cols-[minmax(0,1fr)_340px]">
          {/* MAIN */}
          <div className="min-h-0 overflow-y-auto p-6 space-y-6 md:border-r border-brand-border">
            {task.description && (
              <div>
                <div className="text-[11px] font-medium uppercase tracking-wide text-brand-muted mb-1">{t("Description")}</div>
                <p className="text-sm whitespace-pre-wrap text-brand-dark">{task.description}</p>
              </div>
            )}

            {adapter.sourceMessage && adapter.attachments && (
              <SourceMailBlock
                task={task}
                load={adapter.sourceMessage}
                attachmentEndpoint={adapter.attachments.downloadUrl}
              />
            )}

            {/* Recorded call the task came from (CALL tasks; employee portal only) */}
            {adapter.callsHref && <TaskCallBlock task={task} callsHref={adapter.callsHref} />}

            {adapter.attachments && (
              <TaskAttachmentsSection
                taskId={task.id}
                adapter={adapter.attachments}
                canUpload={editable || permissions.canComment}
                canRemove={(a) => a.uploaded_by_id === user?.id}
              />
            )}

            {/* Comments */}
            {adapter.listComments && (
              <div>
                <div className="flex items-center gap-1.5 mb-2">
                  <MessageSquare size={14} className="text-brand-muted" />
                  <span className="text-sm font-semibold text-brand-dark">{t("Comments")}</span>
                  <span className="text-xs text-brand-muted">({sortedComments.length})</span>
                </div>

                {permissions.canComment && adapter.addComment && (
                  <CommentComposer value={newComment} onChange={setNewComment} onSubmit={submitComment} busy={busy} />
                )}

                <div className="space-y-2">
                  {sortedComments.length === 0 && <div className="text-xs text-brand-muted">{t("No comments yet.")}</div>}
                  {sortedComments.map((c) => (
                    <div key={c.id} className="rounded-lg border border-brand-border p-2.5">
                      <div className="flex items-center justify-between text-[11px] text-brand-muted">
                        <span className="font-medium text-brand-dark">{c.created_by || "system"}</span>
                        <span>{fmtDateTime(c.created_at, lang)}</span>
                      </div>
                      <p className="text-sm mt-1 whitespace-pre-wrap text-brand-dark">{c.comment}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* SIDEBAR — fields */}
          <aside className="min-h-0 overflow-y-auto p-5 space-y-4 bg-subtle">
            <Field label={t("Status")}>
              {editable ? (
                <select
                  value={task.status}
                  onChange={(e) => onMove(task, e.target.value as TaskStatus)}
                  className="border border-brand-border rounded-md px-2 py-1.5 text-sm w-full bg-card"
                >
                  {statusOptions.map((c) => (
                    <option key={c.key} value={c.key}>{t(c.label)}</option>
                  ))}
                </select>
              ) : (
                <div className="px-2 py-1.5 text-sm rounded-md border border-brand-border bg-card">
                  {statusCol ? t(statusCol.label) : task.status}
                </div>
              )}
            </Field>

            <div className="grid grid-cols-2 gap-3">
              <Field label={t("Priority")}>
                {editable ? (
                  <select
                    value={task.priority}
                    onChange={(e) => patch({ priority: e.target.value as CommunicationTask["priority"] })}
                    className="border border-brand-border rounded-md px-2 py-1.5 text-sm w-full bg-card"
                  >
                    {PRIORITY_OPTS.map((p) => (
                      <option key={p} value={p}>{t(p)}</option>
                    ))}
                  </select>
                ) : (
                  <div className="px-2 py-1.5 text-sm rounded-md border border-brand-border bg-card">{t(task.priority)}</div>
                )}
              </Field>
              <Field label={t("Signal")}>
                <div className="px-2 py-1.5 text-sm rounded-md border border-brand-border bg-card flex items-center gap-1.5">
                  <span className={`h-2 w-2 rounded-full ${signalDot(task.signal)}`} /> {task.signal}
                </div>
              </Field>
            </div>

            {!permissions.readOnly && (
              <Field label={t("Assignee")}>
                {permissions.canAssign && adapter.updateTask ? (
                  <AssigneePicker
                    value={task.assigned_to_user_id ?? null}
                    assignees={assignees}
                    placeholder={t("Unassigned")}
                    onChange={(id) => patch({ assigned_to_user_id: id })}
                  />
                ) : (
                  <div className="px-2 py-1.5 text-sm rounded-md border border-brand-border bg-card">{task.assigned_to || t("Unassigned")}</div>
                )}
              </Field>
            )}

            {/* Linked context */}
            <div className="rounded-lg border border-brand-border p-3 space-y-1.5 bg-card">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-brand-muted flex items-center gap-1">
                <Link2 size={12} /> {t("Linked context")}
              </div>
              <div className="text-xs flex flex-col gap-1 text-brand-dark">
                <span>{t("Source")}: <b>{sourceLabel(task.task_source, t)}</b></span>
                {task.supplier_name && <span>{t("Supplier")}: {task.supplier_name}</span>}
                {task.supplier_po_no && <span>{t("PO")}: {task.supplier_po_no}</span>}
                {task.material_name && <span>{t("Material")}: {task.material_name}</span>}
                <span>{t("Due")}: {fmtDate(task.due_date, lang)}</span>
                {!permissions.readOnly && task.assigned_by && <span>{t("Assigned by")}: {task.assigned_by}</span>}
              </div>
            </div>

            {editable && (
              <button
                type="button"
                onClick={escalate}
                disabled={busy}
                className="w-full text-sm px-3 py-1.5 rounded-md border border-rose-300 text-rose-700 bg-rose-50 hover:bg-rose-100 flex items-center justify-center gap-1 disabled:opacity-50"
              >
                <ArrowUpCircle size={14} /> {t("Escalate")} (L{(task.escalation_level ?? 0) + 1})
              </button>
            )}

            {permissions.canDelete && adapter.deleteTask && (
              <button
                type="button"
                onClick={remove}
                disabled={busy}
                className="w-full text-sm px-3 py-1.5 rounded-md border border-brand-border text-brand-muted hover:bg-subtle disabled:opacity-50"
              >
                {t("Delete task")}
              </button>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}

// ─── Create form (slim, reuses CommunicationTaskCreate) ─────────────────────
function PortalTaskCreateForm({
  assignees,
  canAssign,
  statusOptions,
  canAttach,
  onCancel,
  onSave,
}: {
  assignees: TaskAssignee[];
  canAssign: boolean;
  statusOptions: TaskBoardColumn[];
  canAttach: boolean;
  onCancel: () => void;
  onSave: (payload: CommunicationTaskCreate, files: File[]) => void | Promise<void>;
}) {
  const { t } = useT();
  const errorText = useErrorText();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [supplierPoNo, setSupplierPoNo] = useState("");
  const [priority, setPriority] = useState<CommunicationTask["priority"]>("MEDIUM");
  const [status, setStatus] = useState<TaskStatus>("TODO");
  const [signal, setSignal] = useState<CommunicationTask["signal"]>("YELLOW");
  const [assignedToUserId, setAssignedToUserId] = useState<number | null>(null);
  const [dueDate, setDueDate] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const inFlight = useRef(false); // sync double-submit guard

  const submit = async () => {
    if (!title.trim() || inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    setSaveError(null);
    try {
      await onSave(
        {
          title: title.trim(),
          description: description || undefined,
          supplier_po_no: supplierPoNo || null,
          priority,
          status,
          signal,
          assigned_to_user_id: canAssign ? assignedToUserId : null,
          due_date: dueDate ? new Date(dueDate).toISOString() : null,
        },
        files,
      );
    } catch (err) {
      // Keep the form (and everything typed) open; say why it failed.
      setSaveError((err as Error)?.message || t("Could not create the task. Please try again."));
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  };

  const label = "mb-1 block text-[11px] font-medium uppercase tracking-wide text-brand-muted";
  const input = "w-full rounded-md border border-brand-border px-2.5 py-2 text-sm";

  return (
    // Form modal: X / Cancel only — a backdrop click must not drop typed data.
    <div className="modal-overlay fixed inset-0 z-50 grid place-items-center bg-black/40 p-4">
      <div className="modal-panel w-full max-w-2xl rounded-xl bg-card shadow-2xl" role="dialog" aria-modal="true">
        <div className="flex items-center justify-between border-b border-brand-border px-5 py-3">
          <div className="flex items-center gap-2">
            <Plus size={16} className="text-signal-red" />
            <span className="font-semibold">{t("Create Task")}</span>
          </div>
          <button className="rounded p-1 hover:bg-subtle" onClick={onCancel}>
            <X size={18} />
          </button>
        </div>

        <div className="grid max-h-[70vh] grid-cols-2 gap-4 overflow-y-auto p-5">
          <div className="col-span-2">
            <label className={label}>{t("Task title")}</label>
            <input
              autoFocus
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className={input}
              placeholder={t("e.g. Confirm dispatch date")}
            />
          </div>
          <div className="col-span-2">
            <label className={label}>{t("Description")}</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={3}
              className={`${input} resize-none`}
              placeholder={t("Add context, expected outcome…")}
            />
          </div>
          <div>
            <label className={label}>{t("PO number")}</label>
            <input value={supplierPoNo} onChange={(e) => setSupplierPoNo(e.target.value)} className={input} placeholder="#45021" />
          </div>
          <div>
            <label className={label}>{t("Due date")}</label>
            <input type="datetime-local" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className={input} />
          </div>
          <div>
            <label className={label}>{t("Priority")}</label>
            <select value={priority} onChange={(e) => setPriority(e.target.value as CommunicationTask["priority"])} className={input}>
              {PRIORITY_OPTS.map((p) => (
                <option key={p} value={p}>{t(p)}</option>
              ))}
            </select>
          </div>
          <div>
            <label className={label}>{t("Signal")}</label>
            <select value={signal} onChange={(e) => setSignal(e.target.value as CommunicationTask["signal"])} className={input}>
              <option value="GREEN">{t("Green — On Track")}</option>
              <option value="YELLOW">{t("Yellow — Reminder")}</option>
              <option value="RED">{t("Red — Delayed")}</option>
              <option value="BLACK">{t("Black — Critical")}</option>
            </select>
          </div>
          <div>
            <label className={label}>{t("Status")}</label>
            <select value={status} onChange={(e) => setStatus(e.target.value as TaskStatus)} className={input}>
              {statusOptions.map((c) => (
                <option key={c.key} value={c.key}>{t(c.label)}</option>
              ))}
            </select>
          </div>
          {canAssign && (
            <div>
              <label className={label}>{t("Assigned to")}</label>
              <AssigneePicker value={assignedToUserId} assignees={assignees} onChange={setAssignedToUserId} placeholder={t("Unassigned")} />
            </div>
          )}
          {canAttach && (
            <div className="col-span-2">
              <AttachmentDropArea onFiles={(fs) => setFiles((cur) => [...cur, ...fs])}>
                <div className="rounded-lg border border-dashed border-brand-border p-3">
                  <div className="flex items-center justify-between">
                    <span className={label}>{t("Attachments")}</span>
                    <AttachButton
                      onFiles={(fs) => setFiles((cur) => [...cur, ...fs])}
                      className="inline-flex items-center gap-1 rounded-md border border-brand-border px-2 py-1 text-xs hover:bg-subtle"
                    />
                  </div>
                  {files.length === 0 ? (
                    <p className="text-xs text-brand-muted">{t("Drop files here or use the paperclip.")}</p>
                  ) : (
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {files.map((f, i) => (
                        <span
                          key={`${f.name}-${i}`}
                          className="inline-flex max-w-[240px] items-center gap-1.5 rounded-full border border-brand-border bg-subtle px-2.5 py-1 text-[11px]"
                        >
                          <Paperclip size={11} className="shrink-0 text-brand-muted" />
                          <span className="truncate">{f.name}</span>
                          <button
                            type="button"
                            onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}
                            className="shrink-0 text-brand-muted hover:text-signal-red"
                          >
                            <X size={11} />
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </AttachmentDropArea>
            </div>
          )}
        </div>

        {saveError && (
          <div className="mx-5 mb-1 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {errorText(saveError)}
          </div>
        )}
        <div className="flex justify-end gap-2 border-t border-brand-border px-5 py-3">
          <button className="btn-ghost" onClick={onCancel} disabled={submitting}>
            {t("Cancel")}
          </button>
          <button className="btn-primary" onClick={() => void submit()} disabled={submitting || !title.trim()}>
            {submitting ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
            <span className="ml-1.5">{t("Create Task")}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── Supplier mode: summary strip + agenda ──────────────────────────────────
function dayDiff(iso?: string | null): number | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  d.setHours(0, 0, 0, 0);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((d.getTime() - today.getTime()) / 86400000);
}

/** Four figures that matter to a supplier, each a shortcut to its filter. */
function SupplierTaskSummary({
  tasks,
  dashboard,
  onPick,
}: {
  tasks: CommunicationTask[];
  dashboard: PortalTaskDashboard | null;
  onPick: (f: QuickFilter) => void;
}) {
  const { t } = useT();
  const open = tasks.filter((x) => x.status !== "DONE");
  const waiting = open.filter((x) => x.status === "WAITING_SUPPLIER").length;
  const overdue = dashboard?.overdue ?? open.filter(isOverdue).length;
  const today = dashboard?.due_today ?? open.filter((x) => dayDiff(x.due_date) === 0).length;
  const done = tasks.length - open.length;
  const pct = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
  const cell = "flex min-w-0 flex-col items-start bg-card px-4 py-3 text-left";
  return (
    <section aria-label={t("Task summary")} className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-brand-border bg-brand-border lg:grid-cols-4">
      <button type="button" onClick={() => onPick("overdue")} className={`${cell} transition-colors hover:bg-subtle/60`}>
        <span className="flex items-center gap-1.5 text-[13px] text-brand-muted">
          <span aria-hidden className="h-0 w-0 border-x-[5px] border-b-[8px] border-x-transparent border-b-signal-red" />
          {t("Overdue")}
        </span>
        <span className={`kpi-num mt-0.5 text-[28px] ${overdue ? "text-signal-red" : ""}`}>{overdue}</span>
      </button>
      <div className={cell}>
        <span className="text-[13px] text-brand-muted">{t("Waiting on you")}</span>
        <span className={`kpi-num mt-0.5 text-[28px] ${waiting ? "text-signal-red" : ""}`}>{waiting}</span>
      </div>
      <button type="button" onClick={() => onPick("due_today")} className={`${cell} transition-colors hover:bg-subtle/60`}>
        <span className="flex items-center gap-1.5 text-[13px] text-brand-muted">
          <span aria-hidden className="h-2 w-2 rotate-45 rounded-[1px] bg-signal-yellow" />
          {t("Due Today")}
        </span>
        <span className="kpi-num mt-0.5 text-[28px]">{today}</span>
      </button>
      <div className={cell}>
        <span className="flex w-full items-baseline justify-between gap-2 text-[13px] text-brand-muted">
          {t("Completed")}
          <span className="tabular font-semibold text-brand-dark">{pct}%</span>
        </span>
        <span className="kpi-num mt-0.5 text-[28px]">
          {done}
          <span className="text-base font-medium text-brand-muted"> / {tasks.length}</span>
        </span>
        <span className="mt-1 block h-1.5 w-full overflow-hidden rounded-full bg-subtle">
          <span className="ck-growx block h-full rounded-full bg-signal-green" style={{ width: `${pct}%` }} />
        </span>
      </div>
    </section>
  );
}

/** Tasks grouped by what to do first. Each task sits in its first matching group. */
function TaskAgenda({
  tasks,
  columns,
  onOpen,
}: {
  tasks: CommunicationTask[];
  columns: Map<string, TaskBoardColumn>;
  onOpen: (task: CommunicationTask) => void;
}) {
  const { t, lang } = useT();
  const [showDone, setShowDone] = useState(false);

  const groups = useMemo(() => {
    const defs: { key: string; label: string; hint: string; hot?: boolean; items: CommunicationTask[] }[] = [
      { key: "late", label: t("Overdue"), hint: t("Past the due date"), hot: true, items: [] },
      { key: "wait", label: t("Waiting on you"), hint: t("The buyer needs your reply"), items: [] },
      { key: "week", label: t("This week"), hint: t("Due in the next 7 days"), items: [] },
      { key: "later", label: t("Later"), hint: t("Due later or no date"), items: [] },
      { key: "done", label: t("Done"), hint: "", items: [] },
    ];
    const by = Object.fromEntries(defs.map((d) => [d.key, d]));
    for (const task of tasks) {
      const d = dayDiff(task.due_date);
      if (task.status === "DONE") by.done.items.push(task);
      else if (d != null && d < 0) by.late.items.push(task);
      else if (task.status === "WAITING_SUPPLIER") by.wait.items.push(task);
      else if (d != null && d <= 7) by.week.items.push(task);
      else by.later.items.push(task);
    }
    const order = (a: CommunicationTask, b: CommunicationTask) =>
      (dayDiff(a.due_date) ?? 99999) - (dayDiff(b.due_date) ?? 99999);
    for (const g of defs) g.items.sort(order);
    return defs;
  }, [tasks, t]);

  const due = (task: CommunicationTask) => {
    const d = dayDiff(task.due_date);
    if (task.status === "DONE" || d == null) return fmtDate(task.due_date, lang);
    if (d < 0) return t(d === -1 ? "{n} day overdue" : "{n} days overdue", { n: -d });
    if (d === 0) return t("Due today");
    return t(d === 1 ? "Due in {n} day" : "Due in {n} days", { n: d });
  };

  if (!tasks.length) {
    return (
      <div className="rounded-xl border border-dashed border-brand-border bg-card px-6 py-12 text-center">
        <div className="font-semibold text-brand-dark">{t("No tasks here")}</div>
        <div className="mt-1 text-sm text-brand-muted">{t("When your buyer raises something for you, it shows up here.")}</div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {groups.map((g) => {
        if (!g.items.length) return null;
        const collapsed = g.key === "done" && !showDone;
        return (
          <section key={g.key} className="overflow-hidden rounded-xl border border-brand-border bg-card">
            <header className="flex items-baseline justify-between gap-3 border-b border-brand-border px-4 py-2.5">
              <span className="flex items-baseline gap-2">
                <span className={`font-semibold ${g.hot ? "text-signal-red" : "text-brand-dark"}`}>{g.label}</span>
                <span className="tabular text-sm text-brand-muted">{g.items.length}</span>
              </span>
              {g.key === "done" ? (
                <button type="button" onClick={() => setShowDone((v) => !v)} className="text-sm font-semibold text-brand-muted hover:text-brand-dark">
                  {showDone ? t("Hide") : t("Show")}
                </button>
              ) : (
                <span className="hidden text-xs text-brand-muted sm:inline">{g.hint}</span>
              )}
            </header>
            {!collapsed && (
              <ul className="divide-y divide-brand-border">
                {g.items.map((task) => {
                  const col = columns.get(task.status);
                  const d = dayDiff(task.due_date);
                  const late = task.status !== "DONE" && d != null && d < 0;
                  return (
                    <li key={task.id}>
                      <button
                        type="button"
                        onClick={() => onOpen(task)}
                        className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-subtle/60 active:bg-subtle"
                      >
                        <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${signalDot(task.signal)}`} />
                        <span className="min-w-0 flex-1">
                          <span className={`block truncate font-semibold ${task.status === "DONE" ? "text-brand-muted line-through decoration-brand-border" : "text-brand-dark"}`}>
                            {task.title}
                          </span>
                          <span className="block truncate text-[13px] text-brand-muted">
                            {[task.supplier_po_no && t("PO {po}", { po: task.supplier_po_no }), task.material_name].filter(Boolean).join(", ") || "—"}
                          </span>
                        </span>
                        <span className="hidden shrink-0 items-center gap-1.5 text-xs text-brand-muted md:inline-flex">
                          <span className={`h-2 w-2 rounded-full ${columnDot(col?.color)}`} />
                          {col ? t(col.label) : task.status}
                        </span>
                        {task.priority === "HIGH" && (
                          <span className={`hidden shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold sm:inline ${PRIORITY_BADGE.HIGH}`}>{t("HIGH")}</span>
                        )}
                        {task.comments_count > 0 && (
                          <span className="hidden shrink-0 items-center gap-0.5 text-xs text-brand-muted sm:inline-flex">
                            <MessageSquare size={12} /> {task.comments_count}
                          </span>
                        )}
                        <span className={`w-28 shrink-0 text-right text-xs ${late ? "font-semibold text-signal-red" : "text-brand-muted"}`}>{due(task)}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}
