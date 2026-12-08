"use client";

// Supplier Portal dashboard panels. The page answers one question first:
// "what does the buyer need from me today?" — then shows when deliveries fall
// due, how the orders stand, shipments in flight and the buyer's open tasks.
// Colour follows the signal tokens; every signal also carries a shape + label.
import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, CheckCircle2, ChevronRight, MessageSquare, Truck } from "@/components/icons";

import { Meter, Panel, PanelLink, SegmentedBar, SignalShape } from "@/components/dashboard/viz";
import { Countdown } from "@/components/portal/CriticalPos";
import { fmtDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { AsnSummary, CommunicationTask, PortalPo, PortalTaskDashboard } from "@/lib/types";

const DAY = 86_400_000;

function startOfToday() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

/** Whole days from today to `iso` (negative = past). */
export function daysFromToday(iso?: string | null): number | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  d.setHours(0, 0, 0, 0);
  return Math.round((d.getTime() - startOfToday()) / DAY);
}

const openTask = (t: CommunicationTask) => t.status !== "DONE";
const overdueTask = (t: CommunicationTask) => openTask(t) && (daysFromToday(t.due_date) ?? 1) < 0;
const waitingOnSupplier = (t: CommunicationTask) => t.status === "WAITING_SUPPLIER";

/** "Due in 3 days" / "2 days overdue" / "Due today", translated. */
function useDueText() {
  const { t } = useT();
  return (n: number | null) =>
    n == null
      ? t("No due date")
      : n < 0
        ? t(n === -1 ? "{n} day overdue" : "{n} days overdue", { n: -n })
        : n === 0
          ? t("Due today")
          : t(n === 1 ? "Due in {n} day" : "Due in {n} days", { n });
}

// ─── Needs your attention ───────────────────────────────────────────────────
type Reason = { key: string; label: string; strong?: boolean };
type Item = {
  id: string;
  href: string;
  rank: number; // lower = more urgent
  signal?: string;
  title: string;
  sub: string;
  reasons: Reason[];
  countdownAt?: number;
  task?: boolean;
};

export function AttentionList({ pos, tasks, now }: { pos: PortalPo[]; tasks: CommunicationTask[]; now: number }) {
  const { t } = useT();
  const dueText = useDueText();

  const items = useMemo(() => {
    const out: Item[] = [];
    for (const p of pos) {
      if (p.completed) continue;
      const sig = (p.overall_signal || "").toUpperCase();
      const unread = p.unread_inbound ?? 0;
      const reasons: Reason[] = [];
      if (sig === "BLACK") reasons.push({ key: "black", label: t("Past the need date"), strong: true });
      else if (sig === "RED") reasons.push({ key: "red", label: t("Delivery at risk"), strong: true });
      if (unread > 0) reasons.push({ key: "msg", label: t(unread === 1 ? "{n} new message" : "{n} new messages", { n: unread }) });
      if (!reasons.length) continue;
      const due = daysFromToday(p.earliest_shipment_date);
      out.push({
        id: `po-${p.supplier_po_no}`,
        href: `/portal/pos/${encodeURIComponent(p.supplier_po_no)}`,
        rank: sig === "BLACK" ? 0 : sig === "RED" ? 1 : 3,
        signal: sig || undefined,
        title: t("PO {po}", { po: p.po_ref || p.supplier_po_no }),
        sub: `${t(p.material_count === 1 ? "{n} material" : "{n} materials", { n: p.material_count })}, ${dueText(due)}`,
        reasons,
        countdownAt: sig === "BLACK" && p.earliest_shipment_date ? new Date(p.earliest_shipment_date).getTime() : undefined,
      });
    }
    for (const task of tasks) {
      const late = overdueTask(task);
      const waiting = waitingOnSupplier(task);
      if (!late && !waiting) continue;
      const reasons: Reason[] = [];
      if (late) reasons.push({ key: "late", label: dueText(daysFromToday(task.due_date)), strong: true });
      if (waiting) reasons.push({ key: "wait", label: t("Buyer is waiting for you") });
      out.push({
        id: `task-${task.id}`,
        href: `/portal/tasks?task=${task.id}`,
        rank: late ? 2 : 4,
        title: task.title,
        sub: [task.supplier_po_no && t("PO {po}", { po: task.supplier_po_no }), task.material_name].filter(Boolean).join(", "),
        reasons,
        task: true,
      });
    }
    return out.sort((a, b) => a.rank - b.rank);
  }, [pos, tasks, t, dueText]);

  const shown = items.slice(0, 6);
  const more = items.length - shown.length;

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          {t("Needs your attention")}
          {items.length > 0 && <span className="tabular rounded-full bg-signal-red px-2 py-0.5 text-xs font-semibold text-white">{items.length}</span>}
        </span>
      }
      action={<PanelLink href="/portal/pos">{t("All orders")}</PanelLink>}
    >
      {items.length === 0 ? (
        <div className="flex items-center gap-3 rounded-xl bg-subtle/60 px-4 py-5">
          <CheckCircle2 size={22} className="shrink-0 text-signal-green" aria-hidden />
          <div>
            <div className="font-semibold text-brand-dark">{t("Nothing needs you right now")}</div>
            <div className="text-sm text-brand-muted">{t("No late orders, unread messages or overdue tasks.")}</div>
          </div>
        </div>
      ) : (
        <ul className="-mx-2 divide-y divide-brand-border">
          {shown.map((it) => (
            <li key={it.id}>
              <Link
                href={it.href}
                className="group flex items-center gap-3 rounded-lg px-2 py-3 transition-colors hover:bg-subtle/60 active:scale-[0.995]"
              >
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-subtle">
                  {it.task ? (
                    <MessageSquare size={16} className="text-brand-muted" aria-hidden />
                  ) : it.signal ? (
                    <SignalShape signal={it.signal} />
                  ) : (
                    <MessageSquare size={16} className="text-brand-muted" aria-hidden />
                  )}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-semibold text-brand-dark">{it.title}</span>
                  {it.sub && <span className="block truncate text-[13px] text-brand-muted">{it.sub}</span>}
                </span>
                <span className="hidden shrink-0 flex-wrap justify-end gap-1.5 sm:flex">
                  {it.reasons.map((r) => (
                    <span
                      key={r.key}
                      className={`rounded-full px-2.5 py-1 text-xs font-semibold ${r.strong ? "bg-signal-red/10 text-signal-red" : "bg-subtle text-brand-dark"}`}
                    >
                      {r.label}
                    </span>
                  ))}
                </span>
                {it.countdownAt != null && (
                  <span className="hidden shrink-0 lg:block">
                    <Countdown due={it.countdownAt} now={now} />
                  </span>
                )}
                <ChevronRight size={16} className="shrink-0 text-brand-muted transition-transform group-hover:translate-x-0.5" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      )}
      {more > 0 && (
        <p className="mt-2 text-sm text-brand-muted">
          {t("{n} more need attention.", { n: more })}{" "}
          <Link href="/portal/pos" className="font-semibold text-brand-dark underline-offset-2 hover:underline">
            {t("See all orders")}
          </Link>
        </p>
      )}
    </Panel>
  );
}

// ─── Delivery calendar ──────────────────────────────────────────────────────
type Bucket = { key: string; label: string; sub: string; late?: boolean; pos: PortalPo[] };

export function DeliveryCalendar({ pos }: { pos: PortalPo[] }) {
  const { t, lang } = useT();
  const dueText = useDueText();

  const buckets = useMemo(() => {
    const today = startOfToday();
    const short = (ms: number) => fmtDate(new Date(ms).toISOString(), lang).replace(/\s?\d{4}$/, "");
    const list: Bucket[] = [{ key: "late", label: t("Overdue"), sub: t("Past due"), late: true, pos: [] }];
    for (let w = 0; w < 6; w++) {
      const from = today + w * 7 * DAY;
      list.push({ key: `w${w}`, label: w === 0 ? t("This week") : short(from), sub: w === 0 ? t("Next 7 days") : t("Week of {d}", { d: short(from) }), pos: [] });
    }
    list.push({ key: "later", label: t("Later"), sub: t("After 6 weeks"), pos: [] });
    for (const p of pos) {
      if (p.completed) continue;
      const d = daysFromToday(p.earliest_shipment_date);
      if (d == null) continue;
      const b = d < 0 ? list[0] : d >= 42 ? list[list.length - 1] : list[1 + Math.floor(d / 7)];
      b.pos.push(p);
    }
    for (const b of list) b.pos.sort((a, c) => (a.earliest_shipment_date || "").localeCompare(c.earliest_shipment_date || ""));
    return list;
  }, [pos, t, lang]);

  const max = Math.max(1, ...buckets.map((b) => b.pos.length));
  const firstFilled = buckets.find((b) => b.pos.length)?.key ?? "w0";
  const [picked, setPicked] = useState<string | null>(null);
  const active = buckets.find((b) => b.key === (picked ?? firstFilled)) ?? buckets[1];
  const total = buckets.reduce((a, b) => a + b.pos.length, 0);

  return (
    <Panel title={t("When deliveries fall due")} action={<PanelLink href="/portal/pos">{t("My Purchase Orders")}</PanelLink>}>
      <p className="-mt-2 mb-4 text-sm text-brand-muted">{t("Open orders by their earliest need date. Pick a week to see its orders.")}</p>
      {total === 0 ? (
        <div className="rounded-xl bg-subtle/60 px-4 py-8 text-center text-sm text-brand-muted">{t("No open orders with a need date.")}</div>
      ) : (
        <>
          <div role="group" aria-label={t("When deliveries fall due")} className="grid grid-cols-8 items-end gap-1.5 sm:gap-2.5">
            {buckets.map((b, i) => {
              const h = b.pos.length ? Math.max(8, (b.pos.length / max) * 120) : 3;
              const on = b.key === active.key;
              return (
                <button
                  key={b.key}
                  type="button"
                  onClick={() => setPicked(b.key)}
                  aria-pressed={on}
                  aria-label={`${b.label}: ${b.pos.length}`}
                  className={`group flex min-w-0 flex-col items-center gap-1.5 rounded-lg px-0.5 pb-1.5 pt-2 transition-colors ${on ? "bg-subtle" : "hover:bg-subtle/60"}`}
                >
                  <span className={`tabular text-sm font-semibold ${b.late && b.pos.length ? "text-signal-red" : "text-brand-dark"}`}>
                    {b.pos.length || ""}
                  </span>
                  <span className="flex h-[124px] w-full items-end justify-center">
                    <span
                      className="ck-bars block w-full max-w-[34px] rounded-t-[4px]"
                      style={{
                        height: h,
                        animationDelay: `${i * 40}ms`,
                        background: !b.pos.length
                          ? "rgb(var(--brand-border))"
                          : b.late
                            ? "rgb(var(--signal-red))"
                            : on
                              ? "rgb(var(--brand-dark))"
                              : "rgb(var(--brand-dark) / 0.55)",
                      }}
                    />
                  </span>
                  <span className={`flex max-w-full items-center gap-1 truncate text-xs ${on ? "font-semibold text-brand-dark" : "text-brand-muted"}`}>
                    {b.late && b.pos.length > 0 && <SignalShape signal="RED" className="scale-75" />}
                    <span className="truncate">{b.label}</span>
                  </span>
                </button>
              );
            })}
          </div>
          <div className="mt-4 rounded-xl border border-brand-border">
            <div className="flex items-baseline justify-between gap-3 border-b border-brand-border px-4 py-2.5">
              <span className="font-semibold text-brand-dark">{active.sub}</span>
              <span className="tabular text-sm text-brand-muted">
                {t(active.pos.length === 1 ? "{n} order" : "{n} orders", { n: active.pos.length })}
              </span>
            </div>
            {active.pos.length === 0 ? (
              <div className="px-4 py-4 text-sm text-brand-muted">{t("Nothing falls due here.")}</div>
            ) : (
              <ul className="max-h-56 divide-y divide-brand-border overflow-y-auto">
                {active.pos.map((p) => {
                  const d = daysFromToday(p.earliest_shipment_date);
                  return (
                    <li key={p.supplier_po_no}>
                      <Link href={`/portal/pos/${encodeURIComponent(p.supplier_po_no)}`} className="flex items-center gap-3 px-4 py-2.5 text-sm transition-colors hover:bg-subtle/60">
                        <span className="grid w-3 place-items-center">
                          <SignalShape signal={(p.overall_signal || "GREEN").toUpperCase()} />
                        </span>
                        <span className="min-w-0 flex-1 truncate font-medium text-brand-dark">{t("PO {po}", { po: p.po_ref || p.supplier_po_no })}</span>
                        <span className="hidden text-brand-muted sm:inline">{t(p.material_count === 1 ? "{n} material" : "{n} materials", { n: p.material_count })}</span>
                        <span className={`tabular whitespace-nowrap ${d != null && d < 0 ? "font-semibold text-signal-red" : "text-brand-dark"}`}>
                          {fmtDate(p.earliest_shipment_date, lang)}
                        </span>
                        <span className="hidden w-32 text-right text-xs text-brand-muted md:inline">{dueText(d)}</span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}
    </Panel>
  );
}

// ─── Order health ───────────────────────────────────────────────────────────
export function OrderHealth({ pos, total, completed }: { pos: PortalPo[]; total: number; completed: number }) {
  const { t } = useT();
  const open = pos.filter((p) => !p.completed);
  const count = (s: string) => open.filter((p) => (p.overall_signal || "").toUpperCase() === s).length;
  const parts = [
    { key: "GREEN", label: t("On track"), value: count("GREEN"), signal: "GREEN" },
    { key: "YELLOW", label: t("Watch"), value: count("YELLOW"), signal: "YELLOW" },
    { key: "RED", label: t("At risk"), value: count("RED"), signal: "RED" },
    { key: "BLACK", label: t("Critical"), value: count("BLACK"), signal: "BLACK" },
  ];
  return (
    <Panel title={t("Order health")}>
      <div className="mb-4 flex items-baseline gap-2">
        <span className="kpi-num font-display text-[40px] leading-none">{open.length}</span>
        <span className="text-sm text-brand-muted">{t(open.length === 1 ? "open order" : "open orders")}</span>
      </div>
      <SegmentedBar parts={parts} ariaLabel={t("Open orders by signal")} />
      <div className="mt-4 border-t border-brand-border pt-3">
        <Meter
          label={t("Delivered through ASN")}
          value={completed}
          max={Math.max(total, 1)}
          fill="rgb(var(--signal-green))"
          figure={`${completed.toLocaleString("en-IN")} / ${total.toLocaleString("en-IN")}`}
        />
      </div>
    </Panel>
  );
}

// ─── Shipments ──────────────────────────────────────────────────────────────
export function ShipmentFlow({ asn }: { asn: AsnSummary | null }) {
  const { t } = useT();
  const steps = [
    { key: "drafts", label: t("Drafts"), value: asn?.drafts ?? 0 },
    { key: "active", label: t("In transit"), value: asn?.active ?? 0 },
    { key: "pending", label: t("At customs / hub"), value: asn?.pending ?? 0 },
    { key: "finalized", label: t("Delivered (30d)"), value: asn?.finalized ?? 0 },
  ];
  const urgent = asn?.urgent ?? 0;
  return (
    <Panel title={t("Shipments")} action={<PanelLink href="/portal/asn">{t("ASN Portal")}</PanelLink>}>
      <ol className="grid grid-cols-4 gap-1">
        {steps.map((s, i) => (
          <li key={s.key} className="relative flex flex-col items-center text-center">
            {i > 0 && <span aria-hidden className="absolute right-1/2 top-[19px] h-px w-full bg-brand-border" />}
            <span
              className={`relative z-[1] grid h-10 w-10 place-items-center rounded-full text-[15px] font-semibold tabular ${
                s.value ? "bg-ink text-white" : "bg-subtle text-brand-muted"
              }`}
            >
              {s.value}
            </span>
            <span className="mt-2 text-xs leading-tight text-brand-muted">{s.label}</span>
          </li>
        ))}
      </ol>
      {urgent > 0 ? (
        <Link href="/portal/asn" className="mt-4 flex items-center gap-2 rounded-lg bg-signal-red/10 px-3 py-2 text-sm font-semibold text-signal-red">
          <SignalShape signal="RED" />
          {t(urgent === 1 ? "{n} shipment delayed or flagged" : "{n} shipments delayed or flagged", { n: urgent })}
          <ArrowRight size={14} className="ml-auto" aria-hidden />
        </Link>
      ) : (
        <Link href="/portal/asn" className="btn-outline mt-4 w-full justify-center">
          <Truck size={14} /> {t("Create an ASN")}
        </Link>
      )}
    </Panel>
  );
}

// ─── Tasks from the buyer ───────────────────────────────────────────────────
export function BuyerTasks({ dash, tasks }: { dash: PortalTaskDashboard | null; tasks: CommunicationTask[] }) {
  const { t } = useT();
  const dueText = useDueText();
  const open = tasks.filter(openTask);
  const waiting = open.filter(waitingOnSupplier).length;
  const overdue = dash?.overdue ?? open.filter(overdueTask).length;
  const openCount = dash ? dash.total_tasks - dash.done : open.length;
  const next = [...open]
    .sort((a, b) => (daysFromToday(a.due_date) ?? 9999) - (daysFromToday(b.due_date) ?? 9999))
    .slice(0, 3);

  const figures = [
    { key: "wait", label: t("Waiting on you"), value: waiting, hot: waiting > 0 },
    { key: "late", label: t("Overdue"), value: overdue, hot: overdue > 0 },
    { key: "today", label: t("Due Today"), value: dash?.due_today ?? 0 },
    { key: "open", label: t("Open"), value: openCount },
  ];
  return (
    <Panel title={t("Tasks from your buyer")} action={<PanelLink href="/portal/tasks">{t("All tasks")}</PanelLink>}>
      <div className="grid grid-cols-4 gap-2">
        {figures.map((f) => (
          <div key={f.key} className="min-w-0">
            <div className={`kpi-num font-display text-[26px] leading-none ${f.hot ? "text-signal-red" : ""}`}>{f.value}</div>
            <div className="mt-1 truncate text-xs text-brand-muted" title={f.label}>{f.label}</div>
          </div>
        ))}
      </div>
      {next.length > 0 && (
        <ul className="-mx-2 mt-4 border-t border-brand-border pt-2">
          {next.map((task) => {
            const d = daysFromToday(task.due_date);
            return (
              <li key={task.id}>
                <Link href={`/portal/tasks?task=${task.id}`} className="flex items-center gap-3 rounded-lg px-2 py-2 text-sm transition-colors hover:bg-subtle/60">
                  <span className="min-w-0 flex-1 truncate text-brand-dark">{task.title}</span>
                  <span className={`shrink-0 whitespace-nowrap text-xs ${d != null && d < 0 ? "font-semibold text-signal-red" : "text-brand-muted"}`}>
                    {dueText(d)}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
