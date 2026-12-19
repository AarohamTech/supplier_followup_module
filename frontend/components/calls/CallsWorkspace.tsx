"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import PageHeader from "@/components/layout/PageHeader";
import { ListChecks, Phone, PhoneIncoming, PhoneOutgoing, RefreshCw, Search, Trash2 } from "@/components/icons";
import { api } from "@/lib/api";
import { LanguageToggle, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { CallListResponse, CallOwner, CallRow, CallView } from "@/lib/types";

import CallSheet from "./CallSheet";
import { MOOD, PERIODS, RISK, VIEWS, callTitle, duration, initials, when } from "./shared";

const PAGE = 50;
const POLL_MS = 60_000;

/**
 * The Calls page: the signed-in person's own recorded calls (pushed in by Call
 * Recording Sync), with their English summary, mood and the tasks they produced.
 * Each call can be deleted, together with its tasks. Shared by the staff
 * route (/calls) and the employee portal (/eportal/calls); `taskHref` decides
 * which task board a task link opens.
 *
 * `?call=<id>` opens that call's sheet (used by the "From call" block on tasks).
 */
export default function CallsWorkspace({ taskHref }: { taskHref: (taskId: number) => string }) {
  const { t, lang } = useT();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const openId = Number(searchParams.get("call")) || null;

  const [view, setView] = useState<CallView>("all");
  const [owner, setOwner] = useState<number | null>(null);
  const [days, setDays] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [data, setData] = useState<CallListResponse | null>(null);
  const [extra, setExtra] = useState<CallRow[]>([]);
  const [owners, setOwners] = useState<CallOwner[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<number | null>(null);
  const seq = useRef(0);

  // Debounce the search box.
  useEffect(() => {
    const id = setTimeout(() => setQ(query), 300);
    return () => clearTimeout(id);
  }, [query]);

  const load = useCallback(
    async (quiet = false) => {
      const mine = ++seq.current;
      if (!quiet) setLoading(true);
      try {
        const res = await api.listCalls({ view, owner_user_id: owner, q, days, limit: PAGE });
        if (mine !== seq.current) return;
        setData(res);
        setExtra([]);
        setError(null);
      } catch (e) {
        if (mine === seq.current) setError((e as Error).message);
      } finally {
        if (mine === seq.current) setLoading(false);
      }
    },
    [view, owner, q, days],
  );

  useEffect(() => {
    load();
    const id = setInterval(() => document.visibilityState === "visible" && load(true), POLL_MS);
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {
    if (data?.can_see_all) api.callOwners().then(setOwners).catch(() => setOwners([]));
  }, [data?.can_see_all]);

  const rows = useMemo(() => [...(data?.items ?? []), ...extra], [data, extra]);
  const more = data ? data.total - rows.length : 0;

  async function loadMore() {
    const res = await api.listCalls({ view, owner_user_id: owner, q, days, limit: PAGE, offset: rows.length });
    setExtra((prev) => [...prev, ...res.items]);
  }

  async function refresh() {
    setRefreshing(true);
    await load(true);
    setRefreshing(false);
  }

  const setOpen = useCallback(
    (id: number | null) => {
      const next = new URLSearchParams(searchParams.toString());
      if (id) next.set("call", String(id));
      else next.delete("call");
      const qs = next.toString();
      router.replace(`${pathname}${qs ? `?${qs}` : ""}`, { scroll: false });
    },
    [pathname, router, searchParams],
  );

  async function deleteCall(c: CallRow) {
    const msg =
      c.task_count > 0
        ? t("Delete this call and the {n} task(s) it created? This cannot be undone.", { n: c.task_count })
        : t("Delete this call? This cannot be undone.");
    if (!confirm(msg)) return;
    setDeleting(c.id);
    try {
      await api.deleteCall(c.id);
      if (openId === c.id) setOpen(null);
      setExtra((prev) => prev.filter((r) => r.id !== c.id));
      await load(true); // refresh the list, the counts and the tabs
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(null);
    }
  }

  const showOwner = !!data?.can_see_all && owner == null;
  const stats = data?.stats;
  const filtered = !!(owner || days || q);

  return (
    <div className="page-stack">
      <PageHeader
        title={t("Calls")}
        description={t("Recorded business calls, summarised in English, with the tasks they produced.")}
        icon={Phone}
        actions={
          <>
            <button type="button" onClick={refresh} disabled={refreshing} className="btn-outline">
              <RefreshCw size={15} className={cn(refreshing && "animate-spin")} /> {t("Refresh")}
            </button>
            <LanguageToggle />
          </>
        }
      />

      <dl className="card grid grid-cols-2 divide-brand-border sm:grid-cols-5 sm:divide-x">
        {[
          [t("Calls"), stats?.calls],
          [t("Today"), stats?.today],
          [t("This week"), stats?.week],
          [t("Tasks created"), stats?.tasks],
          [t("Complaints"), stats?.complaints],
        ].map(([label, value], i) => (
          <div key={i} className="flex flex-col-reverse gap-0.5 px-4 py-3">
            <dt className="text-xs text-brand-muted">{label}</dt>
            <dd className={cn("kpi-num !text-[26px]", i === 4 && Number(value) > 0 && "text-signal-red")}>
              {value ?? <span className="skeleton inline-block h-6 w-8 align-middle" />}
            </dd>
          </div>
        ))}
      </dl>

      <div className="space-y-3">
        <nav aria-label={t("Call filter")} className="no-scrollbar flex items-center gap-6 overflow-x-auto border-b border-brand-border">
          {VIEWS.map((v) => {
            const active = view === v.key;
            const n = data?.tabs?.[v.key];
            return (
              <button
                key={v.key}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => setView(v.key)}
                className={cn(
                  "-mb-px h-10 shrink-0 whitespace-nowrap border-b-2 text-sm",
                  active ? "border-signal-red font-semibold text-brand-dark" : "border-transparent text-brand-muted hover:text-brand-dark",
                )}
              >
                {t(v.label)}
                {n ? <span className="ml-1.5 text-[11px] tabular text-brand-muted">{n}</span> : null}
              </button>
            );
          })}
        </nav>

        <div className="flex flex-wrap items-center gap-2">
          <label className="relative min-w-[220px] flex-1 sm:max-w-sm">
            <span className="sr-only">{t("Search calls")}</span>
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-brand-muted" />
            <input
              className="input !pl-9"
              placeholder={t("Search contact, number or summary")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          {data?.can_see_all && (
            <select
              className="input !w-auto"
              aria-label={t("Person")}
              value={owner ?? ""}
              onChange={(e) => setOwner(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">{t("Everyone")}</option>
              {owners.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name} ({o.calls})
                </option>
              ))}
            </select>
          )}
          <select
            className="input !w-auto"
            aria-label={t("Period")}
            value={days ?? ""}
            onChange={(e) => setDays(e.target.value ? Number(e.target.value) : null)}
          >
            {PERIODS.map((p) => (
              <option key={p.label} value={p.days ?? ""}>
                {t(p.label)}
              </option>
            ))}
          </select>
          {filtered && (
            <button
              type="button"
              className="btn-ghost"
              onClick={() => {
                setOwner(null);
                setDays(null);
                setQuery("");
              }}
            >
              {t("Clear filters")}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-signal-red dark:border-red-500/30 dark:bg-red-500/10">
          {error}
        </div>
      )}

      <section aria-label={t("Calls")} aria-busy={loading} className="card overflow-hidden">
        {loading && !data ? (
          <ul className="divide-y divide-brand-border">
            {Array.from({ length: 5 }).map((_, i) => (
              <li key={i} className="flex gap-3 px-5 py-4">
                <span className="skeleton h-9 w-9 !rounded-full" />
                <span className="flex-1 space-y-2">
                  <span className="skeleton block h-4 w-1/3" />
                  <span className="skeleton block h-3 w-2/3" />
                </span>
              </li>
            ))}
          </ul>
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
            <span className="icon-tile bg-red-50 text-signal-red dark:bg-red-500/15">
              <Phone size={17} />
            </span>
            <span className="text-[15px] font-semibold text-brand-dark">
              {filtered || view !== "all" ? t("No calls match") : t("No calls yet")}
            </span>
            <span className="max-w-sm text-sm text-brand-muted">
              {filtered || view !== "all"
                ? t("Try another tab or clear the filters.")
                : t("Calls recorded with the Call Recording Sync app appear here a few minutes after each call.")}
            </span>
          </div>
        ) : (
          <ul className="divide-y divide-brand-border">
            {rows.map((c) => (
              <li key={c.id} className={cn("flex items-start", openId === c.id && "bg-subtle")}>
                <CallRowButton call={c} showOwner={showOwner} active={openId === c.id} onOpen={() => setOpen(c.id)} t={t} lang={lang} />
                <button
                  type="button"
                  onClick={() => deleteCall(c)}
                  disabled={deleting === c.id}
                  aria-label={t("Delete call with {name}", { name: callTitle(c, t("Unknown number")) })}
                  title={t("Delete call")}
                  className="mr-3 mt-3 flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-brand-muted hover:bg-red-50 hover:text-signal-red focus-visible:outline focus-visible:outline-2 focus-visible:outline-signal-red disabled:opacity-50 dark:hover:bg-red-500/15"
                >
                  <Trash2 size={15} className={cn(deleting === c.id && "animate-pulse")} />
                </button>
              </li>
            ))}
          </ul>
        )}
        {more > 0 && (
          <div className="border-t border-brand-border p-3 text-center">
            <button type="button" className="btn-ghost" onClick={loadMore}>
              {t("Show {n} more", { n: Math.min(more, PAGE) })}
            </button>
          </div>
        )}
      </section>

      {openId && (
        <CallSheet
          callId={openId}
          showOwner={!!data?.can_see_all}
          taskHref={taskHref}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}

function CallRowButton({
  call: c,
  showOwner,
  active,
  onOpen,
  t,
  lang,
}: {
  call: CallRow;
  showOwner: boolean;
  active: boolean;
  onOpen: () => void;
  t: (s: string, v?: Record<string, string | number>) => string;
  lang: "en" | "mr";
}) {
  const title = callTitle(c, t("Unknown number"));
  const mood = c.contact_mood ? MOOD[c.contact_mood] : null;
  const risk = c.escalation_risk ? RISK[c.escalation_risk] : null;
  const DirIcon = c.direction === "outgoing" ? PhoneOutgoing : c.direction === "incoming" ? PhoneIncoming : Phone;
  const meta = [
    showOwner ? c.owner_name : null,
    when(c.started_at, t, lang),
    duration(c.duration_sec),
    c.contact_name && c.phone_number ? c.phone_number : null,
  ].filter(Boolean);

  return (
    <button
      type="button"
      onClick={onOpen}
      aria-current={active ? "true" : undefined}
      className={cn("flex min-w-0 flex-1 items-start gap-3.5 py-3.5 pl-5 pr-2 text-left hover:bg-subtle/70", active && "bg-subtle")}
    >
      <span className="relative mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-white">
        {initials(title)}
        <span
          className="absolute -bottom-0.5 -right-0.5 flex h-4 w-4 items-center justify-center rounded-full border border-brand-border bg-card text-brand-muted"
          title={c.direction ? t(c.direction === "incoming" ? "Incoming" : c.direction === "outgoing" ? "Outgoing" : "Missed") : undefined}
        >
          <DirIcon size={10} />
        </span>
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-sm font-semibold text-brand-dark">{title}</span>
          {c.complaint && <span className="badge badge-overdue shrink-0 !text-[10px]">{t("Complaint")}</span>}
          {risk && <span className={cn("badge shrink-0 !text-[10px]", risk.cls)}>{t(risk.label)}</span>}
          <span className="ml-auto flex shrink-0 items-center gap-3 text-[11px] text-brand-muted">
            {c.task_count > 0 && (
              <span className="inline-flex items-center gap-1">
                <ListChecks size={12} /> {c.task_count}
              </span>
            )}
            {mood && (
              <span className="hidden items-center gap-1.5 sm:inline-flex">
                <span className={cn("h-2 w-2 rounded-full", mood.dot)} /> {t(mood.label)}
              </span>
            )}
          </span>
        </span>
        <span className="truncate text-xs text-brand-muted">{meta.join(" · ")}</span>
        {c.summary && <span className="line-clamp-2 text-[13px] leading-relaxed text-brand-dark/85">{c.summary}</span>}
      </span>
    </button>
  );
}
