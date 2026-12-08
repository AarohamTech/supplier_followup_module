"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { FileSpreadsheet, Truck } from "@/components/icons";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useErrorText, useT } from "@/lib/i18n";
import type { CommunicationTask, PortalPo, PortalSummary, PortalTaskDashboard } from "@/lib/types";
import {
  AttentionList,
  BuyerTasks,
  DeliveryCalendar,
  OrderHealth,
  ShipmentFlow,
} from "@/components/portal/SupplierDashboard";

// Last dashboard data, kept for this browser tab so a return visit paints at
// once and refreshes in the background. Keyed by user so a different sign-in
// in the same tab never sees another supplier's orders.
const CACHE_KEY = "portal-dashboard-v1";
type Cached = { uid: number; summary: PortalSummary; pos: PortalPo[]; taskDash: PortalTaskDashboard | null; tasks: CommunicationTask[] };

function readCache(uid: number | undefined): Cached | null {
  if (uid == null || typeof window === "undefined") return null;
  try {
    const c = JSON.parse(sessionStorage.getItem(CACHE_KEY) || "null") as Cached | null;
    return c && c.uid === uid ? c : null;
  } catch {
    return null;
  }
}

// Tasks carry the internal PO counter; show the vendor PO number the supplier
// knows (same swap as the Tasks page).
function withPoRefs(list: CommunicationTask[], pos: PortalPo[]): CommunicationTask[] {
  const refs = new Map<string, string>();
  for (const po of pos) {
    if (!po.po_ref) continue;
    for (const c of po.supplier_po_nos?.length ? po.supplier_po_nos : [po.supplier_po_no]) refs.set(c, po.po_ref);
  }
  return list.map((x) => (x.supplier_po_no && refs.has(x.supplier_po_no) ? { ...x, supplier_po_no: refs.get(x.supplier_po_no)! } : x));
}

/** The Attention list owns the 1-second clock, so only it re-renders each tick. */
function LiveAttention({ pos, tasks }: { pos: PortalPo[]; tasks: CommunicationTask[] }) {
  const [now, setNow] = useState<number>(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  return <AttentionList pos={pos} tasks={tasks} now={now} />;
}

export default function PortalDashboard() {
  const { user } = useAuth();
  const { t } = useT();
  const errorText = useErrorText();
  const [cached] = useState(() => readCache(user?.id));
  const [summary, setSummary] = useState<PortalSummary | null>(cached?.summary ?? null);
  const [pos, setPos] = useState<PortalPo[]>(cached?.pos ?? []);
  const [taskDash, setTaskDash] = useState<PortalTaskDashboard | null>(cached?.taskDash ?? null);
  const [tasks, setTasks] = useState<CommunicationTask[]>(cached?.tasks ?? []);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    // Orders and summary draw the page; the task calls fill in when they land
    // instead of holding the whole dashboard back.
    const taskDashP = api.portalTasksDashboard().catch(() => null);
    const tasksP = api.portalTasks().catch(() => [] as CommunicationTask[]);
    (async () => {
      try {
        const [s, p] = await Promise.all([api.portalSummary(), api.portalPos()]);
        if (cancelled) return;
        setSummary(s);
        setPos(p.items);
        setLoading(false);
        const [d, list] = await Promise.all([taskDashP, tasksP]);
        if (cancelled) return;
        const mapped = withPoRefs(list, p.items);
        setTaskDash(d);
        setTasks(mapped);
        if (user?.id != null) {
          try {
            sessionStorage.setItem(CACHE_KEY, JSON.stringify({ uid: user.id, summary: s, pos: p.items, taskDash: d, tasks: mapped } satisfies Cached));
          } catch {
            /* storage full or blocked: the cache is only a speed-up */
          }
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user?.id]);

  const name = summary?.supplier_name || user?.supplier_name || t("Supplier");
  const urgent = pos.filter((p) => !p.completed && ["BLACK", "RED"].includes((p.overall_signal || "").toUpperCase())).length;
  const unread = pos.reduce((a, p) => a + (p.unread_inbound ?? 0), 0);

  const status = loading
    ? t("Loading your orders…")
    : urgent > 0
      ? t(urgent === 1 ? "{n} order needs action today." : "{n} orders need action today.", { n: urgent })
      : unread > 0
        ? t(unread === 1 ? "Your buyer sent {n} new message." : "Your buyer sent {n} new messages.", { n: unread })
        : t("Everything is on track today.");

  return (
    <div className="page-stack">
      <div className="page-header">
        <div className="min-w-0">
          <h1 className="page-title">{t("Welcome, {name}", { name })}</h1>
          <p className={`page-subtitle ${urgent > 0 ? "font-medium text-signal-red" : ""}`}>{status}</p>
        </div>
        <div className="page-actions">
          <Link href="/portal/pos" className="btn-outline">
            <FileSpreadsheet size={14} /> {t("My Purchase Orders")}
          </Link>
          <Link href="/portal/asn" className="btn-primary">
            <Truck size={14} /> {t("Go to ASN Portal")}
          </Link>
        </div>
      </div>

      {error && <div className="rounded-md bg-red-50 px-3 py-2 text-sm text-signal-red">{errorText(error)}</div>}

      {loading ? (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="skeleton h-80 rounded-xl lg:col-span-2" />
          <div className="skeleton h-80 rounded-xl" />
        </div>
      ) : (
        <div className="grid items-start gap-4 lg:grid-cols-3">
          <div className="ck-rise flex min-w-0 flex-col gap-4 lg:col-span-2">
            <LiveAttention pos={pos} tasks={tasks} />
            <DeliveryCalendar pos={pos} />
          </div>
          <div className="ck-rise flex min-w-0 flex-col gap-4" style={{ animationDelay: "60ms" }}>
            <OrderHealth pos={pos} total={summary?.total_pos ?? pos.length} completed={summary?.completed_pos ?? 0} />
            <ShipmentFlow asn={summary?.asn ?? null} />
            <BuyerTasks dash={taskDash} tasks={tasks} />
          </div>
        </div>
      )}
    </div>
  );
}
