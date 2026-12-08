"use client";

// Buyer cockpit: the animated "what to chase today" view at the top of the
// dashboard. Read-only over existing endpoints, except the row actions, which
// call the same hub endpoints the Communication Hub uses (reply / escalate).
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, Loader2, Search } from "@/components/icons";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useStore } from "@/lib/store";
import { useT } from "@/lib/i18n";
import type { Asn, ProcurementRecord } from "@/lib/types";

// ─────────────────────────────────────────────────────────────────────────────
// Dates
// ─────────────────────────────────────────────────────────────────────────────
const DAY = 86_400_000;
const startOfDay = (d: Date) => {
  const x = new Date(d);
  x.setHours(0, 0, 0, 0);
  return x;
};
function parseDay(s?: string | null): Date | null {
  if (!s) return null;
  const d = new Date(s.length === 10 ? `${s}T00:00:00` : s);
  return Number.isNaN(+d) ? null : startOfDay(d);
}
const diffDays = (a: Date, today: Date) => Math.round((+a - +today) / DAY);
const fmtDay = (d: Date) => d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
const fmtShort = (d: Date) => d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
const isoDay = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);

// ─────────────────────────────────────────────────────────────────────────────
// Orders: one row per supplier PO, grouped by what it means for the buyer
// ─────────────────────────────────────────────────────────────────────────────
type Group = "stop" | "reply" | "late";
const GROUP_LABEL: Record<Group, string> = {
  stop: "Can stop production",
  reply: "Waiting for your reply",
  late: "Running late",
};
const GROUP_ORDER: Group[] = ["stop", "reply", "late"];
const SIG_RANK: Record<string, number> = { BLACK: 3, RED: 2, YELLOW: 1, GREEN: 0 };

interface Order {
  key: string;
  id: number;
  group: Group;
  signal: string;
  supplier: string;
  poNo: string;
  poRef: string;
  item: string;
  need: Date | null;
  d: number | null; // days from today to the need date
  promise: Date | null;
  p: number | null; // days from today to the supplier's promise
  says: string;
  why: string;
  pending: string;
}

function buildOrders(items: ProcurementRecord[], today: Date): Order[] {
  const byPo = new Map<string, ProcurementRecord[]>();
  for (const r of items) {
    const k = `${r.supplier_name ?? ""}|${r.supplier_po_no}`;
    const list = byPo.get(k);
    if (list) list.push(r);
    else byPo.set(k, [r]);
  }
  const out: Order[] = [];
  byPo.forEach((lines, key) => {
    const sorted = [...lines].sort((a, b) => (+(parseDay(a.shipment_date) ?? Infinity)) - (+(parseDay(b.shipment_date) ?? Infinity)));
    const first = sorted[0];
    const signal = lines.reduce((w, r) => ((SIG_RANK[r.signal ?? ""] ?? 0) > (SIG_RANK[w] ?? 0) ? (r.signal as string) : w), "GREEN");
    const need = parseDay(first.shipment_date);
    const d = need ? diffDays(need, today) : null;
    const promises = lines.map((r) => parseDay(r.commitment_date)).filter((x): x is Date => !!x);
    const promise = promises.length ? new Date(Math.max(...promises.map((x) => +x))) : null;
    const p = promise ? diffDays(promise, today) : null;
    const reply = lines.map((r) => (r.last_supplier_reply ?? "").trim()).find(Boolean) ?? null;
    const delay = lines.map((r) => (r.delay_reason ?? "").trim()).find(Boolean) ?? null;
    const followups = Math.max(0, ...lines.map((r) => r.followup_count ?? 0));

    let group: Group | null = null;
    if (signal === "BLACK" || (signal === "RED" && d != null && d <= 3)) group = "stop";
    else if (reply) group = "reply";
    else if ((d != null && d < 0) || signal === "RED" || (p != null && d != null && p > d)) group = "late";
    if (!group) return;

    const qty = first.pending_qty ?? first.qty;
    const pending = qty != null ? `${Number(qty).toLocaleString("en-IN")}${first.uom ? ` ${first.uom}` : ""}` : "";
    const item = first.material_name + (lines.length > 1 ? ` +${lines.length - 1} more` : "");

    let says: string;
    if (promise && p != null) {
      says = p < 0 ? `Missed ${fmtShort(promise)}${followups ? ", no new date" : ""}` : d != null && p > d ? `Now ${fmtShort(promise)}` : `Promised ${fmtShort(promise)}`;
    } else if (reply) says = clip(reply, 70);
    else if (delay) says = clip(delay, 70);
    else if (followups > 0) says = `No reply to ${plural(followups, "reminder", "reminders")}`;
    else says = "Not chased yet";

    const why: string[] = [];
    if (d != null && d < 0) why.push(`${plural(-d, "day", "days")} past the need date.`);
    else if (d === 0) why.push("Needed today.");
    if (promise && p != null && p < 0) why.push(`Missed the ${fmtShort(promise)} promise.`);
    else if (promise && p != null && d != null && p > d) why.push(`Supplier's date is ${plural(p - d, "day", "days")} after you need it.`);
    if (pending) why.push(`${pending} still pending.`);
    if (delay) why.push(`Reason given: ${clip(delay, 120)}.`);
    if (reply) why.push(`Last reply: “${clip(reply, 160)}”`);
    else if (followups > 0) why.push(`No reply to ${plural(followups, "reminder", "reminders")}.`);

    out.push({
      key,
      id: first.id,
      group,
      signal,
      supplier: first.supplier_name || "Unknown supplier",
      poNo: first.supplier_po_no,
      poRef: first.po_short_ref || first.supplier_po_no,
      item,
      need,
      d,
      promise,
      p,
      says,
      why: why.join(" ") || "Needs a follow-up.",
      pending,
    });
  });
  return out.sort((a, b) => {
    const g = GROUP_ORDER.indexOf(a.group) - GROUP_ORDER.indexOf(b.group);
    if (g) return g;
    return (a.d ?? 1e9) - (b.d ?? 1e9);
  });
}

function riskText(d: number | null) {
  if (d == null) return "No need date";
  if (d < 0) return `${plural(-d, "day", "days")} late`;
  if (d === 0) return "Due today";
  if (d === 1) return "Due tomorrow";
  return `In ${d} days`;
}

// Signal shapes: colour plus a distinct shape, never colour alone.
function SignalMark({ signal, reply }: { signal: string; reply?: boolean }) {
  if (reply) return <span className="block h-2.5 w-[13px] rounded-[3px_3px_3px_0] bg-signal-green" />;
  if (signal === "BLACK") return <span className="block h-2.5 w-2.5 bg-signal-black ring-1 ring-brand-border" />;
  if (signal === "RED")
    return <span className="block h-0 w-0 border-x-[6px] border-b-[11px] border-x-transparent border-b-signal-red" />;
  if (signal === "YELLOW") return <span className="block h-2.5 w-2.5 rotate-45 rounded-[2px] bg-signal-yellow" />;
  return <span className="block h-2.5 w-2.5 rounded-full bg-signal-green" />;
}
const SIG_LABEL: Record<string, string> = { BLACK: "Black", RED: "Red", YELLOW: "Yellow", GREEN: "Green" };

// ─────────────────────────────────────────────────────────────────────────────
// Local, per-browser memory: done today and snoozed until tomorrow
// ─────────────────────────────────────────────────────────────────────────────
function readJson<T>(k: string, fallback: T): T {
  try {
    const v = localStorage.getItem(k);
    return v ? (JSON.parse(v) as T) : fallback;
  } catch {
    return fallback;
  }
}
function writeJson(k: string, v: unknown) {
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* storage full or blocked */
  }
}

type Draft = { status: "loading" | "ready" | "fallback"; subject: string; body: string };
type Toast = { text: string; undo?: string } | null;
type Metric = "overdue" | "due" | "black";

export default function BuyerCockpit() {
  const { t } = useT();
  const { user } = useAuth();
  const owner = useStore((s) => s.filters.owner_emp_code);

  const [now] = useState(() => new Date());
  const today = useMemo(() => startOfDay(now), [now]);
  const todayKey = isoDay(today);

  const [lines, setLines] = useState<ProcurementRecord[] | null>(null);
  const [asns, setAsns] = useState<Asn[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [done, setDone] = useState<string[]>([]);
  const [snoozed, setSnoozed] = useState<Record<string, string>>({});
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<string | null>(null);
  const [day, setDay] = useState<number | null>(null); // -1 = late bucket
  const [flip, setFlip] = useState(0);
  const [q, setQ] = useState("");
  const [toast, setToast] = useState<Toast>(null);
  const [metric, setMetric] = useState<Metric>("overdue");
  const [curve, setCurve] = useState<number[] | null>(null);
  const [week, setWeek] = useState(7);
  const [roll, setRoll] = useState(false); // trucks drive in after mount

  const toastTimer = useRef<ReturnType<typeof setTimeout>>();
  const actTimer = useRef<ReturnType<typeof setTimeout>>();
  const raf = useRef<number>(0);

  // ── Load ──────────────────────────────────────────────────────────────────
  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, asnRes] = await Promise.all([
        api.listProcurement({ size: 500, owner_emp_code: owner || undefined }),
        api.listAsns({ tab: "active" }).catch(() => ({ items: [] as Asn[] })),
      ]);
      setLines(list.items);
      setAsns((asnRes as { items: Asn[] }).items ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load orders");
      setLines([]);
    }
  }, [owner]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    setDone(readJson<string[]>(`cockpit:done:${todayKey}`, []));
    const sn = readJson<Record<string, string>>("cockpit:snooze", {});
    const live: Record<string, string> = {};
    Object.entries(sn).forEach(([k, until]) => {
      if (until > todayKey) live[k] = until;
    });
    setSnoozed(live);
    const id = requestAnimationFrame(() => setRoll(true));
    return () => cancelAnimationFrame(id);
  }, [todayKey]);

  useEffect(
    () => () => {
      clearTimeout(toastTimer.current);
      clearTimeout(actTimer.current);
      cancelAnimationFrame(raf.current);
    },
    [],
  );

  const showToast = useCallback((text: string, undo?: string) => {
    clearTimeout(toastTimer.current);
    setToast({ text, undo });
    toastTimer.current = setTimeout(() => setToast(null), 4000);
  }, []);

  // ── Derived ───────────────────────────────────────────────────────────────
  const orders = useMemo(() => (lines ? buildOrders(lines, today) : []), [lines, today]);
  const left = useMemo(() => orders.filter((o) => !done.includes(o.key) && !snoozed[o.key]), [orders, done, snoozed]);
  const term = q.trim().toLowerCase();
  const vis = useMemo(
    () =>
      left
        .filter((o) => day == null || (day === -1 ? o.d != null && o.d < 0 : o.d === day))
        .filter((o) => !term || `${o.supplier} ${o.poRef} ${o.poNo} ${o.item}`.toLowerCase().includes(term)),
    [left, day, term],
  );
  const shown = vis.slice(0, 12);

  // Open the first row once data lands.
  const opened = useRef(false);
  useEffect(() => {
    if (!opened.current && left.length) {
      opened.current = true;
      setOpenKey(left[0].key);
    }
  }, [left]);

  // HI draft for the open row, fetched lazily.
  useEffect(() => {
    if (!openKey || drafts[openKey]) return;
    const o = orders.find((x) => x.key === openKey);
    if (!o) return;
    const fallback = `PO ${o.poRef}: ${o.pending ? `${o.pending} of ` : ""}${o.item}${o.need ? `, needed ${fmtDay(o.need)}` : ""}. Please confirm the dispatch date and share the LR number once dispatched.`;
    setDrafts((p) => ({ ...p, [o.key]: { status: "loading", subject: `Follow-up: PO ${o.poRef}`, body: "" } }));
    api
      .hubAiReply(o.id)
      .then((r) =>
        setDrafts((p) => ({ ...p, [o.key]: { status: "ready", subject: r.subject || `Follow-up: PO ${o.poRef}`, body: r.body || fallback } })),
      )
      .catch(() => setDrafts((p) => ({ ...p, [o.key]: { status: "fallback", subject: `Follow-up: PO ${o.poRef}`, body: fallback } })));
  }, [openKey, orders, drafts]);

  // ── Actions ───────────────────────────────────────────────────────────────
  const finish = (o: Order, text: string) => {
    const i = vis.findIndex((v) => v.key === o.key);
    const next = vis[i + 1] || vis[i - 1];
    setLeaving(o.key);
    actTimer.current = setTimeout(() => {
      setDone((p) => {
        const n = [...p, o.key];
        writeJson(`cockpit:done:${todayKey}`, n);
        return n;
      });
      setLeaving(null);
      setSent(null);
      setOpenKey(next ? next.key : null);
      showToast(text);
    }, 240);
  };

  const act = async (o: Order, kind: "send" | "escalate") => {
    if (busy || sent || leaving) return;
    setBusy(o.key);
    try {
      let text: string;
      if (kind === "escalate") {
        await api.hubEscalate(o.id);
        text = `${o.supplier} escalated, task created`;
      } else {
        const dft = drafts[o.key];
        const body = dft?.body?.trim();
        if (!body) {
          showToast("Write a message first");
          setBusy(null);
          return;
        }
        const res = await api.hubReply({
          procurement_record_id: o.id,
          supplier_po_no: o.poNo,
          supplier_name: o.supplier,
          subject: dft.subject,
          body,
          send_email: true,
        });
        text = res.no_email_on_file ? `Posted to ${o.supplier}'s portal. No email on file` : `Reminder sent to ${o.supplier}`;
      }
      setBusy(null);
      setSent(o.key);
      actTimer.current = setTimeout(() => finish(o, text), 700);
    } catch (e) {
      setBusy(null);
      showToast(e instanceof Error ? clip(e.message, 90) : "That didn't go through. Try again");
    }
  };

  const snooze = (o: Order) => {
    if (leaving) return;
    const tomorrow = isoDay(new Date(+today + DAY));
    const i = vis.findIndex((v) => v.key === o.key);
    const next = vis[i + 1] || vis[i - 1];
    setLeaving(o.key);
    actTimer.current = setTimeout(() => {
      setSnoozed((p) => {
        const n = { ...p, [o.key]: tomorrow };
        writeJson("cockpit:snooze", n);
        return n;
      });
      setLeaving(null);
      setOpenKey(next ? next.key : null);
      showToast(`${o.supplier} snoozed to tomorrow`, o.key);
    }, 240);
  };

  const undo = () => {
    const k = toast?.undo;
    if (!k) return;
    clearTimeout(toastTimer.current);
    setSnoozed((p) => {
      const n = { ...p };
      delete n[k];
      writeJson("cockpit:snooze", n);
      return n;
    });
    setOpenKey(k);
    setToast(null);
  };

  // ── Header ────────────────────────────────────────────────────────────────
  const stops = left.filter((o) => o.group === "stop").length;
  const suppliersLeft = new Set(left.map((o) => o.supplier)).size;
  const headline =
    lines == null
      ? "Reading today's orders…"
      : stops > 0
        ? `${plural(stops, "order", "orders")} can stop production this week`
        : left.length > 0
          ? `Production is covered. ${plural(suppliersLeft, "supplier", "suppliers")} left`
          : "All clear for today";
  const hour = now.getHours();
  const hello = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const firstName = (user?.full_name || "").trim().split(/\s+/)[0];
  const dateLine = now.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const total = done.length + left.length;
  const ringFrac = total ? done.length / total : 0;
  const progressText = `${done.length} of ${total} done today${Object.keys(snoozed).length ? `, ${Object.keys(snoozed).length} snoozed` : ""}`;

  // ── Material due chart: late bucket + 14 days ─────────────────────────────
  const dayCols = useMemo(() => {
    const cols = Array.from({ length: 15 }, (_, i) => ({ idx: i - 1, due: 0, risk: 0 }));
    for (const r of lines ?? []) {
      const nd = parseDay(r.shipment_date);
      if (!nd) continue;
      const d = diffDays(nd, today);
      const col = d < 0 ? cols[0] : d <= 13 ? cols[d + 1] : null;
      if (!col) continue;
      col.due += 1;
      if (r.signal === "RED" || r.signal === "BLACK") col.risk += 1;
    }
    return cols;
  }, [lines, today]);
  const maxDue = Math.max(1, ...dayCols.map((c) => c.due));
  const colName = (idx: number) => {
    if (idx === -1) return "Late";
    if (idx === 0) return "Today";
    return fmtDay(new Date(+today + idx * DAY));
  };
  const countText = (c: { due: number; risk: number }) =>
    c.due ? `${plural(c.due, "line", "lines")} due, ${c.risk} at risk` : "nothing due";
  const pickedCol = day == null ? null : dayCols.find((c) => c.idx === day) ?? null;
  const dayText = pickedCol
    ? `${pickedCol.idx === -1 ? "Past the need date" : colName(pickedCol.idx)}: ${countText(pickedCol)}`
    : "Pick a day to see what to chase";
  const pickDay = (idx: number) => {
    setFlip((f) => f + 1);
    if (day === idx) {
      setDay(null);
      return;
    }
    setDay(idx);
    const first = left.find((o) => (idx === -1 ? o.d != null && o.d < 0 : o.d === idx));
    setOpenKey(first ? first.key : null);
  };

  // ── Your numbers: one line that morphs between three measures ────────────
  const metrics = useMemo(() => {
    const ds = (lines ?? []).map((r) => ({ d: (() => { const n = parseDay(r.shipment_date); return n ? diffDays(n, today) : null; })(), sig: r.signal }));
    const past = (pred: (x: { d: number; sig?: string | null }) => boolean, keepFuture: boolean) => {
      const v = Array(8).fill(0) as number[];
      for (const x of ds) {
        if (x.d == null || !pred(x as { d: number; sig?: string | null })) continue;
        if (x.d >= 0 && !keepFuture) continue;
        const wAgo = x.d >= 0 ? 0 : Math.floor((-x.d - 1) / 7);
        v[7 - Math.min(7, wAgo)] += 1;
      }
      return v;
    };
    const ahead = Array(8).fill(0) as number[];
    for (const x of ds) if (x.d != null && x.d >= 0 && x.d < 56) ahead[Math.floor(x.d / 7)] += 1;
    return {
      overdue: {
        label: "Overdue lines",
        value: ds.filter((x) => x.d != null && x.d < 0).length,
        vals: past(() => true, false),
        color: "rgb(var(--signal-red))",
        ago: (i: number) => (i === 7 ? "Needed in the past 7 days" : i === 0 ? "Needed 7+ weeks ago" : `Needed ${7 - i} weeks ago`),
        left: "7+ weeks ago",
        right: "Past 7 days",
      },
      due: {
        label: "Due this week",
        value: ahead[0],
        vals: ahead,
        color: "rgb(var(--brand-dark))",
        ago: (i: number) => (i === 0 ? "This week" : i === 1 ? "Next week" : `In ${i} weeks`),
        left: "This week",
        right: "In 7 weeks",
      },
      black: {
        label: "Black lines",
        value: ds.filter((x) => x.sig === "BLACK").length,
        vals: past((x) => x.sig === "BLACK", true),
        color: "rgb(var(--signal-black))",
        ago: (i: number) => (i === 7 ? "Due this week or later" : i === 0 ? "Needed 7+ weeks ago" : `Needed ${7 - i} weeks ago`),
        left: "7+ weeks ago",
        right: "This week",
      },
    } as const;
  }, [lines, today]);
  const norm = (v: readonly number[]) => {
    const mn = Math.min(...v);
    const mx = Math.max(...v);
    return v.map((n) => 84 - ((n - mn) / (mx - mn || 1)) * 58);
  };
  const m = metrics[metric];
  const line = curve ?? norm(m.vals);
  const px = (i: number) => ((i + 0.5) / 8) * 100;
  const pts = line.map((y, i) => `${px(i).toFixed(2)},${y.toFixed(2)}`).join(" ");
  const tween = (from: number[], to: number[]) => {
    cancelAnimationFrame(raf.current);
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setCurve(to);
      return;
    }
    const t0 = performance.now();
    const step = (n: number) => {
      const k = Math.min(1, Math.max(0, (n - t0) / 480));
      const e = 1 - Math.pow(1 - k, 3);
      setCurve(to.map((v, i) => from[i] + (v - from[i]) * e));
      if (k < 1) raf.current = requestAnimationFrame(step);
    };
    raf.current = requestAnimationFrame(step);
  };
  // Re-fit when the underlying numbers change (fresh data).
  useEffect(() => {
    setCurve(null);
  }, [metrics]);
  const pickMetric = (k: Metric) => {
    if (k === metric) return;
    const from = line;
    setMetric(k);
    setWeek(k === "due" ? 0 : 7);
    tween(from, norm(metrics[k].vals));
  };
  const restWeek = metric === "due" ? 0 : 7;

  // ── Render ────────────────────────────────────────────────────────────────
  const r = 31;
  const circ = 2 * Math.PI * r;

  return (
    <div className="ck flex flex-col gap-10 pb-4 pt-2">
      {/* Greeting, progress ring, headline */}
      <header className="flex flex-wrap items-end justify-between gap-6">
        <div className="flex min-w-0 flex-[1_1_420px] items-center gap-5">
          <div role="img" aria-label={progressText} title={progressText} className="relative h-[72px] w-[72px] shrink-0">
            <svg viewBox="0 0 72 72" width="72" height="72" aria-hidden="true" className="block -rotate-90">
              <circle cx="36" cy="36" r={r} fill="none" strokeWidth="6" style={{ stroke: "rgb(var(--brand-border))" }} />
              <circle
                className="ck-ring"
                cx="36"
                cy="36"
                r={r}
                fill="none"
                strokeWidth="6"
                strokeLinecap="round"
                style={{
                  stroke: "rgb(var(--signal-green))",
                  strokeDasharray: circ,
                  strokeDashoffset: circ * (1 - ringFrac),
                  opacity: done.length ? 1 : 0,
                }}
              />
            </svg>
            <span aria-hidden="true" className="tabular absolute inset-0 grid place-items-center font-display text-[22px] font-semibold text-brand-dark">
              {done.length}/{total}
            </span>
          </div>
          <div className="min-w-0">
            <p className="text-[15px] text-brand-muted">
              {hello}
              {firstName ? `, ${firstName}` : ""}. {dateLine}
            </p>
            <h1 className="mt-2 text-balance font-display text-[clamp(28px,2.2vw+16px,40px)] font-semibold leading-[1.1] tracking-[-0.02em] text-brand-dark">
              {headline}
            </h1>
          </div>
        </div>
        <label className="relative block min-w-[220px] flex-[0_1_288px] max-md:flex-[1_1_100%]">
          <Search size={18} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-brand-muted" />
          <input
            type="search"
            aria-label={t("Find a supplier, PO or item")}
            placeholder={t("Find supplier, PO or item")}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="h-11 w-full rounded-xl bg-subtle pl-11 pr-3.5 text-base text-brand-dark outline-none placeholder:text-brand-muted focus:ring-2 focus:ring-signal-red/20"
          />
        </label>
      </header>

      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-signal-red">{error}</p>}

      {/* Material due by day */}
      <section aria-label={t("Material due by day")}>
        <div className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1">
          <h2 className="font-display text-xl font-semibold text-brand-dark">{t("Material due")}</h2>
          <span aria-live="polite" className="text-base text-brand-muted">
            {dayText}
          </span>
          {day != null && (
            <button
              onClick={() => {
                setDay(null);
                setFlip((f) => f + 1);
              }}
              className="h-11 rounded-[10px] px-3.5 text-base font-semibold text-brand-dark transition-[transform,background-color] duration-100 hover:bg-subtle active:scale-[0.97]"
            >
              {t("Show all days")}
            </button>
          )}
          <span className="ml-auto flex gap-4 text-[15px] text-brand-muted">
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[3px] bg-brand-muted/40" />
              {t("On track")}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[3px] bg-signal-red" />
              {t("At risk")}
            </span>
          </span>
        </div>
        <div
          role="group"
          aria-label={t("Lines due per day")}
          data-sel={day != null ? "" : undefined}
          className="ck-days mt-2 grid grid-cols-8 gap-1 sm:grid-cols-[repeat(15,minmax(0,1fr))] sm:gap-2"
        >
          {dayCols.map((c, i) => {
            const on = day === c.idx;
            const h = (v: number) => Math.round((v / maxDue) * 120);
            const marks = left.filter((o) => (c.idx === -1 ? o.d != null && o.d < 0 : o.d === c.idx)).slice(0, 3);
            const label = c.idx === -1 ? "Late" : colName(c.idx);
            const [dow, dom] = c.idx <= 0 ? [label, c.idx === 0 ? String(today.getDate()) : " "] : [label.split(" ")[0], label.split(" ")[1]];
            return (
              <button
                key={c.idx}
                onClick={() => pickDay(c.idx)}
                aria-pressed={on}
                aria-label={`${c.idx === -1 ? "Past the need date" : label}, ${countText(c)}`}
                className={`ck-day flex h-[196px] flex-col items-stretch justify-end ${i >= 8 ? "max-sm:hidden" : ""}`}
              >
                <span
                  aria-hidden="true"
                  className={`ck-tip absolute -top-7 z-10 whitespace-nowrap rounded-lg bg-ink px-2.5 py-1 text-sm text-white max-sm:hidden ${i > 9 ? "right-0" : "left-0"}`}
                >
                  {countText(c)}
                </span>
                <span aria-hidden="true" className="ck-mk mb-0.5 flex h-5 items-center justify-center gap-[5px]">
                  {marks.map((o) => (
                    <span key={o.key} className="ck-pop flex">
                      <SignalMark signal={o.signal} reply={o.group === "reply"} />
                    </span>
                  ))}
                </span>
                <span className="ck-bars mx-auto flex w-3/5 flex-col gap-0.5" style={{ animationDelay: `${i * 35}ms` }}>
                  <span
                    className={`ck-seg block rounded ${c.due ? (on ? "bg-brand-muted/70" : "bg-brand-muted/40") : "bg-brand-border"}`}
                    style={{ height: Math.max(c.due ? 3 : 2, h(c.due - c.risk)) }}
                  />
                  {c.risk > 0 && <span className="ck-seg block rounded bg-signal-red" style={{ height: h(c.risk) }} />}
                </span>
                <span className={`mt-2 block text-center text-sm leading-[18px] ${on || c.idx === 0 ? "font-semibold text-brand-dark" : c.idx === -1 ? "font-semibold text-signal-red" : "text-brand-muted"}`}>
                  {dow}
                  <br />
                  {dom}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <div className="grid items-start gap-12 xl:grid-cols-[minmax(0,1fr)_300px] xl:gap-16">
        {/* Orders to handle */}
        <section aria-label={t("Orders to handle today")} className="-mx-4">
          {lines == null ? (
            <p className="flex items-center gap-2 px-4 py-6 text-base text-brand-muted">
              <Loader2 size={18} className="animate-spin" /> {t("Loading…")}
            </p>
          ) : (
            shown.map((o, i) => {
              const head = i === 0 || shown[i - 1].group !== o.group;
              const lastOfGroup = i === shown.length - 1 || shown[i + 1].group !== o.group;
              const isOpen = openKey === o.key;
              const dft = drafts[o.key];
              const isBlack = o.signal === "BLACK";
              const isSent = sent === o.key;
              const isBusy = busy === o.key;
              return (
                <div key={o.key} className={flip % 2 ? "ck-in1" : "ck-in0"} style={{ animationDelay: `${i * 45}ms` }}>
                  {head && (
                    <div className={`grid grid-cols-[minmax(0,1fr)_20px] items-center gap-x-5 px-4 pb-2 md:grid-cols-[minmax(0,1fr)_150px_200px_20px] ${i === 0 ? "" : "pt-8"}`}>
                      <h2 className="font-display text-xl font-semibold text-brand-dark">
                        {t(GROUP_LABEL[o.group])}{" "}
                        <span className="font-medium text-brand-muted">{shown.filter((v) => v.group === o.group).length}</span>
                      </h2>
                      {i === 0 && (
                        <>
                          <span className="hidden text-sm text-brand-muted md:block">{t("Needed")}</span>
                          <span className="hidden text-sm text-brand-muted md:block">{t("Supplier says")}</span>
                        </>
                      )}
                    </div>
                  )}
                  <article
                    className={`ck-order ${isOpen ? "rounded-[14px] bg-subtle/70" : ""} ${isOpen || lastOfGroup ? "" : "border-b border-brand-border"}`}
                    style={leaving === o.key ? { transform: "translateX(24px)", opacity: 0 } : undefined}
                  >
                    <button
                      onClick={() => setOpenKey((k) => (k === o.key ? null : o.key))}
                      aria-expanded={isOpen}
                      className="grid w-full grid-cols-[minmax(0,1fr)_20px] items-center gap-x-5 gap-y-1.5 rounded-[14px] px-4 py-[13px] text-left transition-colors duration-200 hover:bg-subtle/60 md:grid-cols-[minmax(0,1fr)_150px_200px_20px]"
                    >
                      <span className="flex min-w-0 items-start gap-4">
                        <span role="img" aria-label={o.group === "reply" ? "Supplier replied" : SIG_LABEL[o.signal] ?? o.signal} title={o.group === "reply" ? "Supplier replied" : SIG_LABEL[o.signal] ?? o.signal} className="grid h-6 w-4 shrink-0 place-items-center">
                          <SignalMark signal={o.signal} reply={o.group === "reply"} />
                        </span>
                        <span className="block min-w-0">
                          <span className="block truncate text-lg font-semibold leading-6 text-brand-dark">{o.supplier}</span>
                          <span className="block truncate text-[15px] leading-[21px] text-brand-muted">
                            {o.item}, {o.poRef}
                          </span>
                        </span>
                      </span>
                      <span className="col-start-1 block pl-8 md:col-start-auto md:pl-0">
                        <span className="mr-2 inline text-base font-semibold leading-6 text-brand-dark md:mr-0 md:block">{o.need ? fmtDay(o.need) : "–"}</span>
                        <span className={`inline text-[15px] leading-[21px] md:block ${o.group === "stop" ? "text-signal-red" : "text-brand-muted"}`}>{riskText(o.d)}</span>
                      </span>
                      <span className="col-start-1 block pl-8 text-base leading-[22px] text-brand-dark/80 md:col-start-auto md:pl-0">{o.says}</span>
                      <span
                        className="col-start-2 row-start-1 grid place-items-center text-brand-muted transition-transform duration-[260ms] ease-spring md:col-start-auto md:row-start-auto"
                        style={{ transform: `rotate(${isOpen ? 180 : 0}deg)` }}
                      >
                        <ChevronDown size={20} />
                      </span>
                    </button>

                    {isOpen && (
                      <div className="ck-rise flex flex-col gap-3 px-4 pb-[18px] pt-0.5 md:pl-12">
                        <p className="text-base leading-[1.45] text-brand-dark">{o.why}</p>
                        <DateTrack o={o} />
                        <label className="flex flex-col gap-1.5">
                          <span className="flex items-center gap-1.5 text-sm text-brand-muted">
                            {dft?.status === "loading" && <Loader2 size={13} className="animate-spin" />}
                            {dft?.status === "ready" ? t("Message, drafted by HI") : dft?.status === "loading" ? t("HI is drafting…") : t("Message")}
                          </span>
                          <textarea
                            rows={3}
                            value={dft?.body ?? ""}
                            disabled={dft?.status === "loading"}
                            onChange={(e) => {
                              const v = e.target.value;
                              setDrafts((p) => {
                                const cur = p[o.key];
                                return {
                                  ...p,
                                  [o.key]: { subject: cur?.subject ?? `Follow-up: PO ${o.poRef}`, status: cur && cur.status !== "loading" ? cur.status : "fallback", body: v },
                                };
                              });
                            }}
                            className="min-h-[96px] w-full resize-y rounded-[10px] border border-brand-border bg-card px-3.5 py-3 text-base leading-normal text-brand-dark outline-none focus:ring-2 focus:ring-signal-red/20 disabled:opacity-60 max-md:min-h-[128px]"
                          />
                        </label>
                        <div className="flex flex-wrap items-center gap-1">
                          <button
                            onClick={() => void act(o, isBlack ? "escalate" : "send")}
                            disabled={isBusy || (!isBlack && dft?.status === "loading")}
                            className={`mr-2 inline-flex h-11 items-center gap-2 rounded-[10px] px-5 text-base font-semibold text-white transition-[transform,background-color] duration-200 active:scale-[0.97] disabled:opacity-60 ${isSent ? "bg-signal-green" : "bg-signal-red hover:opacity-90"}`}
                          >
                            {isBusy && <Loader2 size={18} className="animate-spin" />}
                            {isSent && (
                              <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                                <path className="ck-check" d="M5 12.5l4.5 4.5L19 7.5" />
                              </svg>
                            )}
                            {isSent ? t("Done") : isBlack ? t("Escalate") : o.group === "reply" ? t("Send reply") : t("Send reminder")}
                          </button>
                          {isBlack && (
                            <button
                              onClick={() => void act(o, "send")}
                              disabled={isBusy || dft?.status === "loading"}
                              className="h-11 rounded-[10px] px-3.5 text-base font-medium text-brand-dark transition-[transform,background-color] duration-100 hover:bg-card active:scale-[0.97] disabled:opacity-50"
                            >
                              {t("Send reminder")}
                            </button>
                          )}
                          <button
                            onClick={() => snooze(o)}
                            className="h-11 rounded-[10px] px-3.5 text-base font-medium text-brand-dark transition-[transform,background-color] duration-100 hover:bg-card active:scale-[0.97]"
                          >
                            {t("Snooze to tomorrow")}
                          </button>
                          <Link
                            href="/mail-history"
                            className="inline-flex h-11 items-center rounded-[10px] px-3.5 text-base font-medium text-brand-dark transition-[transform,background-color] duration-100 hover:bg-card active:scale-[0.97]"
                          >
                            {t("Open chat")}
                          </Link>
                        </div>
                      </div>
                    )}
                  </article>
                </div>
              );
            })
          )}

          {lines != null && vis.length === 0 && (
            <p className="ck-rise px-4 py-6 text-lg text-brand-muted">
              {left.length === 0
                ? "Nothing left to chase today."
                : day != null && !term
                  ? `Nothing to chase for ${day === -1 ? "late lines" : day === 0 ? "today" : colName(day)}.`
                  : "No order here matches that search."}
            </p>
          )}

          <div className="flex flex-wrap justify-between gap-3 px-4 pt-5 text-[15px] text-brand-muted">
            <span>
              {progressText}
              {vis.length > shown.length ? `. Showing ${shown.length} of ${vis.length}` : ""}
            </span>
            <a href="#po-workspace" className="font-semibold text-brand-dark underline-offset-[3px] hover:underline">
              {t("See all open lines")}
            </a>
          </div>
        </section>

        {/* Side: on the way + your numbers */}
        <aside className="grid gap-12 sm:grid-cols-2 xl:flex xl:flex-col">
          <section aria-label={t("On the way")}>
            <div className="mb-2 flex items-baseline justify-between gap-3">
              <h2 className="font-display text-xl font-semibold text-brand-dark">{t("On the way")}</h2>
              <Link href="/asns" className="text-[15px] font-semibold text-brand-dark underline-offset-[3px] hover:underline">
                {t("All shipments")}
              </Link>
            </div>
            {asns.length === 0 ? (
              <p className="border-b border-brand-border py-3 text-[15px] text-brand-muted">{lines == null ? t("Loading…") : t("No shipments on the way.")}</p>
            ) : (
              asns.slice(0, 4).map((a) => {
                const arrived = a.status === "DELIVERED";
                const pos = arrived ? 100 : Math.max(0, Math.min(100, a.progress_percent || 0));
                const at = roll ? pos : 0;
                const it = a.items?.[0];
                const what = it ? `${it.material_name}${it.qty_shipped != null ? `, ${Number(it.qty_shipped).toLocaleString("en-IN")}` : ""}${a.items.length > 1 ? ` +${a.items.length - 1}` : ""}` : `PO ${a.supplier_po_no}`;
                const eta = parseDay(a.eta);
                const state = a.status_label || a.status.replace(/_/g, " ").toLowerCase();
                const tone = arrived ? "text-signal-green" : a.alert ? "text-signal-red" : "text-brand-dark";
                return (
                  <div key={a.id} className="border-b border-brand-border pb-3.5 pt-2.5">
                    <div className="flex min-h-11 items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="truncate text-base font-semibold leading-[22px] text-brand-dark">{a.supplier_name || a.asn_no}</div>
                        <div className="truncate text-[15px] leading-[21px] text-brand-muted">{what}</div>
                      </div>
                      <span className={`ck-fade shrink-0 whitespace-nowrap text-right text-[15px] ${a.alert ? "text-signal-red" : "text-brand-muted"}`}>
                        <span className="block first-letter:uppercase">{state}</span>
                        {eta && !arrived && <span className="block text-sm">ETA {fmtShort(eta)}</span>}
                      </span>
                    </div>
                    <div role="img" aria-label={`${state}, ${pos}% of the way`} className="relative mx-3.5 mt-1 h-[26px]">
                      <span className="absolute -left-3.5 -right-3.5 bottom-0.5 h-0.5 rounded-sm bg-brand-border" />
                      <span
                        className={`ck-road absolute -left-3.5 bottom-0.5 h-0.5 rounded-sm ${arrived ? "bg-signal-green" : a.alert ? "bg-signal-red" : "bg-brand-dark"}`}
                        style={{ width: arrived && roll ? "calc(100% + 28px)" : at ? `calc(${at}% + 14px)` : "0px" }}
                      />
                      <span className={`ck-truck absolute bottom-[3px] -ml-3.5 ${tone}`} style={{ left: `${at}%` }}>
                        <svg viewBox="0 0 28 20" width="28" height="20" aria-hidden="true" className="block" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M1.5 3.5h15v12h-15z" style={{ fill: "rgb(var(--card))" }} />
                          <path d="M16.5 7.5h5l4.5 4v4h-9.5z" style={{ fill: "rgb(var(--card))" }} />
                          <circle cx="7" cy="16" r="2.6" style={{ fill: "rgb(var(--card))" }} />
                          <circle cx="21" cy="16" r="2.6" style={{ fill: "rgb(var(--card))" }} />
                        </svg>
                      </span>
                    </div>
                  </div>
                );
              })
            )}
          </section>

          <section aria-label={t("Your numbers")}>
            <h2 className="mb-2 font-display text-xl font-semibold text-brand-dark">{t("Your numbers")}</h2>
            <div role="group" aria-label={t("Choose a number")} className="-mx-2.5 grid grid-cols-3 gap-1">
              {(Object.keys(metrics) as Metric[]).map((k) => {
                const on = metric === k;
                return (
                  <button
                    key={k}
                    onClick={() => pickMetric(k)}
                    aria-pressed={on}
                    className={`rounded-xl p-2.5 text-left transition-[transform,background-color] duration-200 active:scale-[0.97] ${on ? "bg-subtle" : "hover:bg-subtle/60"}`}
                  >
                    <span className="tabular block font-display text-[28px] font-semibold leading-[1.1] text-brand-dark">{metrics[k].value.toLocaleString("en-IN")}</span>
                    <span className="block text-sm leading-[18px] text-brand-muted">{t(metrics[k].label)}</span>
                  </button>
                );
              })}
            </div>
            <div className="relative mt-4 h-32" onMouseLeave={() => setWeek(restWeek)}>
              <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" className="absolute inset-0 h-full w-full overflow-visible">
                <polygon points={`${px(0)},100 ${pts} ${px(7)},100`} style={{ fill: m.color, opacity: 0.08 }} />
                <polyline points={pts} fill="none" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" style={{ stroke: m.color, vectorEffect: "non-scaling-stroke" }} />
              </svg>
              <span
                aria-hidden="true"
                className="pointer-events-none absolute -ml-1.5 -mt-1.5 h-3 w-3 rounded-full border-2 border-card transition-[left] duration-150 ease-out"
                style={{ left: `${px(week)}%`, top: `${line[week]}%`, background: m.color }}
              />
              <span
                aria-hidden="true"
                className="pointer-events-none absolute -mt-[34px] whitespace-nowrap text-sm font-semibold text-brand-dark transition-[left] duration-150 ease-out"
                style={{ left: `${px(week)}%`, top: `${line[week]}%`, transform: `translateX(-${px(week)}%)` }}
              >
                {m.ago(week)}: {m.vals[week]}
              </span>
              <div className="absolute inset-0 grid grid-cols-8">
                {m.vals.map((v, i) => (
                  <button key={i} onMouseEnter={() => setWeek(i)} onFocus={() => setWeek(i)} onClick={() => setWeek(i)} aria-label={`${m.ago(i)}: ${v}`} className="cursor-pointer" />
                ))}
              </div>
            </div>
            <div className="mt-1.5 flex justify-between border-t border-brand-border pt-1.5 text-sm text-brand-muted">
              <span>{m.left}</span>
              <span>{m.right}</span>
            </div>
          </section>
        </aside>
      </div>

      {/* Toast */}
      <div
        role="status"
        aria-live="polite"
        className="ck-toast fixed bottom-6 left-1/2 z-50 max-w-[calc(100%-40px)]"
        style={{
          transform: `translateX(-50%) translateY(${toast ? 0 : 16}px)`,
          opacity: toast ? 1 : 0,
          visibility: toast ? "visible" : "hidden",
          pointerEvents: toast ? "auto" : "none",
        }}
      >
        <div className="flex min-h-9 items-center gap-3.5 rounded-[26px] bg-ink py-2 pl-5 pr-2.5 text-base text-white shadow-float">
          <span className="pr-2.5">{toast?.text}</span>
          {toast?.undo && (
            <button onClick={undo} className="h-9 rounded-full bg-white/15 px-4 text-[15px] font-semibold transition-transform duration-100 active:scale-[0.97]">
              {t("Undo")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// Promised / today / needed / supplier's date on one animated line.
function DateTrack({ o }: { o: Order }) {
  type Pt = { n: number; text: string; up: boolean; fill: string; ring: string; delay: number; dot: boolean };
  const pts: Pt[] = [];
  const missed = o.p != null && o.p < 0;
  const ahead = o.p != null && o.p >= 0;
  if (missed && o.promise) pts.push({ n: o.p as number, text: `Promised ${fmtShort(o.promise)}`, up: false, fill: "var(--card)", ring: "var(--signal-red)", delay: 0, dot: true });
  pts.push({ n: 0, text: "Today", up: false, fill: "var(--brand-dark)", ring: "var(--brand-dark)", delay: 180, dot: true });
  if (ahead && o.promise && o.p !== o.d)
    pts.push({ n: o.p as number, text: `Supplier ${fmtShort(o.promise)}`, up: false, fill: "var(--card)", ring: o.d != null && (o.p as number) > o.d ? "var(--signal-red)" : "var(--signal-green)", delay: 420, dot: true });
  if (o.d != null && o.need) pts.push({ n: o.d, text: `Needed ${fmtDay(o.need)}`, up: true, fill: "var(--card)", ring: "var(--brand-dark)", delay: 300, dot: true });

  const ns = pts.map((x) => x.n);
  const lo = Math.min(...ns) - 1;
  const hi = Math.max(...ns) + 1;
  const at = (n: number) => Math.round(((n - lo) / (hi - lo)) * 1000) / 10;
  const seg = (a: number, b: number) => ({ left: `${at(Math.min(a, b))}%`, width: `${Math.abs(at(b) - at(a))}%` });
  const lateFrom = missed ? (o.p as number) : o.d != null && o.d < 0 ? o.d : null;
  const gap = ahead && o.d != null && (o.p as number) > o.d ? [o.d, o.p as number] : null;

  return (
    <div role="img" aria-label={pts.map((x) => x.text).join(", ")} className="relative my-0.5 h-[66px]">
      <span className="absolute left-0 right-0 top-8 h-0.5 bg-brand-border" />
      {lateFrom != null && <span className="ck-growx absolute top-[30px] h-1.5 rounded-[3px] bg-signal-red" style={seg(lateFrom, 0)} />}
      {gap && (
        <span
          className="ck-growx absolute top-[30px] h-1.5 rounded-[3px]"
          style={{ ...seg(gap[0], gap[1]), background: "repeating-linear-gradient(90deg, rgb(var(--signal-red)) 0 5px, transparent 5px 9px)", animationDelay: "350ms" }}
        />
      )}
      {pts.map((x) => (
        <span key={x.text}>
          <span
            className="ck-pop absolute top-[26px] -ml-[7px] box-border h-3.5 w-3.5 rounded-full border-[3px]"
            style={{ left: `${at(x.n)}%`, background: `rgb(${x.fill})`, borderColor: `rgb(${x.ring})`, animationDelay: `${x.delay}ms` }}
          />
          <span
            className={`ck-fade absolute whitespace-nowrap text-sm leading-5 ${x.up ? "top-0 font-semibold text-brand-dark" : "top-[45px] text-brand-muted"}`}
            style={{ left: `${at(x.n)}%`, transform: `translateX(-${at(x.n)}%)` }}
          >
            {x.text}
          </span>
        </span>
      ))}
    </div>
  );
}
