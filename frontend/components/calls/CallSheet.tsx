"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";

import { AlertTriangle, ArrowUpRight, Phone, Sparkles, X } from "@/components/icons";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { CallDetail, CallTask, CallTurn } from "@/lib/types";

import { MOOD, RISK, STATUS_CHIP, callTitle, duration, when } from "./shared";

const TREND: Record<string, string> = {
  improved: "Improved during the call",
  worsened: "Worsened during the call",
  steady: "Steady through the call",
};

/**
 * Right-hand sheet with everything about one call: the HELI-style summary
 * (title, key points, decisions), mood, sentiment, the tasks it produced (live
 * status from the task board) and the transcript — as a chat by speaker, in
 * English or Marathi, when callsync split it. Closes on Esc, the backdrop or ✕.
 */
export default function CallSheet({
  callId,
  showOwner,
  taskHref,
  onClose,
}: {
  callId: number;
  showOwner: boolean;
  taskHref: (taskId: number) => string;
  onClose: () => void;
}) {
  const { t, lang } = useT();
  const [call, setCall] = useState<CallDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let alive = true;
    setCall(null);
    setError(null);
    api
      .getCall(callId)
      .then((c) => alive && setCall(c))
      .catch((e: Error) => alive && setError(e.message.startsWith("404") ? t("That call is not available to you.") : e.message));
    return () => {
      alive = false;
    };
  }, [callId, t]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const mood = call?.contact_mood ? MOOD[call.contact_mood] : null;
  const risk = call?.escalation_risk ? RISK[call.escalation_risk] : null;

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-labelledby="call-sheet-title">
      <button type="button" aria-label={t("Close")} onClick={onClose} className="modal-overlay absolute inset-0 bg-black/35" />
      <aside className="side-panel-right absolute inset-y-0 right-0 flex w-full max-w-xl flex-col border-l border-brand-border bg-brand-surface shadow-2xl">
        <header className="flex items-start gap-3 border-b border-brand-border bg-card px-5 py-4">
          <span className="icon-tile bg-red-50 text-signal-red dark:bg-red-500/15">
            <Phone size={17} />
          </span>
          <div className="min-w-0 flex-1">
            <h2 id="call-sheet-title" className="truncate font-display text-lg font-semibold leading-tight text-brand-dark">
              {call ? callTitle(call, t("Unknown number")) : t("Call")}
            </h2>
            {call && (
              <p className="mt-0.5 text-xs text-brand-muted">
                {[
                  call.contact_name && call.phone_number ? call.phone_number : null,
                  call.direction ? t(call.direction === "incoming" ? "Incoming" : call.direction === "outgoing" ? "Outgoing" : "Missed") : null,
                  when(call.started_at, t, lang),
                  duration(call.duration_sec),
                  showOwner && call.owner_name ? t("by {name}", { name: call.owner_name }) : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            )}
          </div>
          {call?.phone_number && (
            <a href={`tel:${call.phone_number}`} className="btn-outline !min-h-[32px] !px-2.5 text-xs" aria-label={t("Call back")}>
              <Phone size={14} /> <span className="hidden sm:inline">{t("Call back")}</span>
            </a>
          )}
          <button ref={closeRef} type="button" onClick={onClose} className="btn-ghost !min-h-[32px] !px-2" aria-label={t("Close")}>
            <X size={16} />
          </button>
        </header>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5">
          {error && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-signal-red dark:border-red-500/30 dark:bg-red-500/10">{error}</div>}
          {!call && !error && (
            <div className="space-y-3" aria-busy="true">
              <div className="skeleton h-4 w-2/3" />
              <div className="skeleton h-16 w-full" />
              <div className="skeleton h-24 w-full" />
            </div>
          )}

          {call && (
            <>
              <div className="flex flex-wrap items-center gap-1.5">
                {mood && (
                  <span className="chip !cursor-default">
                    <span className={cn("h-2 w-2 rounded-full", mood.dot)} /> {t(mood.label)}
                  </span>
                )}
                {call.complaint && <span className="badge badge-overdue">{t("Complaint")}</span>}
                {risk && <span className={cn("badge", risk.cls)}>{t(risk.label)}</span>}
                <span className="ml-auto inline-flex items-center gap-1 text-[11px] text-brand-muted">
                  <Sparkles size={12} /> {t("AI summary · check important details")}
                </span>
              </div>

              <Section title={t("Summary")}>
                {call.title && <p className="mb-1.5 text-sm font-semibold text-brand-dark">{call.title}</p>}
                {call.summary_points && call.summary_points.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-brand-dark">
                    {call.summary_points.map((p, i) => (
                      <li key={i}>{p}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm leading-relaxed text-brand-dark">
                    {call.summary || <span className="text-brand-muted">{t("No speech in this call.")}</span>}
                  </p>
                )}
                {(call.po_number || call.supplier_name) && (
                  <p className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                    {call.po_number && <span className="chip !cursor-default">{t("PO {po}", { po: call.po_number })}</span>}
                    {call.supplier_name && <span className="chip !cursor-default">{call.supplier_name}</span>}
                  </p>
                )}
                {call.mood_reason && (
                  <p className="mt-2 text-xs leading-relaxed text-brand-muted">
                    <span className="font-medium text-brand-dark">{t("Mood")}:</span> {call.mood_reason}
                  </p>
                )}
              </Section>

              {call.decisions && call.decisions.length > 0 && (
                <Section title={t("Decisions")} count={call.decisions.length}>
                  <ul className="space-y-1 rounded-lg border border-brand-border bg-card p-3 text-sm leading-relaxed text-brand-dark">
                    {call.decisions.map((d, i) => (
                      <li key={i} className="flex gap-2">
                        <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-signal-green" />
                        <span>{d}</span>
                      </li>
                    ))}
                  </ul>
                </Section>
              )}

              {call.sentiment && call.sentiment.score != null && (
                <Section title={t("Sentiment")}>
                  <SentimentBar score={call.sentiment.score} />
                  <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-brand-muted">
                    {call.sentiment.label && <span>{t(cap(call.sentiment.label))}</span>}
                    {call.sentiment.negative_share != null && (
                      <span>{t("{pct}% of the call negative", { pct: Math.round(call.sentiment.negative_share * 100) })}</span>
                    )}
                    {call.sentiment.trend && <span>{t(TREND[call.sentiment.trend] || call.sentiment.trend)}</span>}
                  </div>
                </Section>
              )}

              <Section title={t("Tasks from this call")} count={call.tasks.length}>
                {call.tasks.length === 0 ? (
                  <p className="text-sm text-brand-muted">{t("No tasks came out of this call.")}</p>
                ) : (
                  <ul className="divide-y divide-brand-border overflow-hidden rounded-lg border border-brand-border bg-card">
                    {call.tasks.map((task) => (
                      <TaskItem key={task.id} task={task} href={taskHref(task.id)} />
                    ))}
                  </ul>
                )}
              </Section>

              <Section title={t("Transcript")}>
                {call.transcript.turns && call.transcript.turns.length > 0 ? (
                  <Conversation
                    turns={call.transcript.turns}
                    ownerName={call.owner_name}
                    contactName={call.contact_name}
                    language={call.transcript.language || "mr"}
                  />
                ) : call.transcript.text ? (
                  <>
                    <p
                      lang={call.transcript.language || "mr"}
                      className="whitespace-pre-wrap rounded-lg border border-brand-border bg-card p-3 text-sm leading-7 text-brand-dark"
                    >
                      {call.transcript.text}
                    </p>
                    {call.transcript.truncated && (
                      <p className="mt-1 text-[11px] text-brand-muted">{t("Transcript was shortened; the full text is in Call Recording Sync.")}</p>
                    )}
                  </>
                ) : (
                  <p className="text-sm text-brand-muted">{t("No transcript.")}</p>
                )}
              </Section>

              <p className="text-[11px] text-brand-muted">
                {call.external_ref}
                {call.received_at ? ` · ${t("received {when}", { when: when(call.received_at, t, lang) })}` : ""}
              </p>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}

/** m:ss from seconds. */
function clock(sec: number | null | undefined): string {
  if (sec == null) return "";
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/**
 * The call as a chat: our team member (owner) on the right, the other side on
 * the left. English when callsync translated the turns (switchable to the
 * Marathi original), otherwise Marathi only.
 */
function Conversation({
  turns,
  ownerName,
  contactName,
  language,
}: {
  turns: CallTurn[];
  ownerName: string | null;
  contactName: string | null;
  language: string;
}) {
  const { t } = useT();
  const translated = turns.some((x) => x.text_en && x.text_en.trim());
  const [english, setEnglish] = useState(true);
  const showEn = translated && english;

  const who = (x: CallTurn) =>
    x.role === "owner"
      ? ownerName || t("Our side")
      : x.role === "contact"
        ? contactName || t("Contact")
        : t("Speaker {label}", { label: x.speaker || "?" });

  return (
    <div>
      {translated && (
        <div className="mb-2 inline-flex rounded-lg border border-brand-border bg-card p-0.5 text-[11px]" role="group" aria-label={t("Transcript language")}>
          {[
            { en: true, label: "English" },
            { en: false, label: "मराठी" },
          ].map((o) => (
            <button
              key={o.label}
              type="button"
              aria-pressed={english === o.en}
              onClick={() => setEnglish(o.en)}
              className={cn(
                "rounded-md px-2.5 py-1 font-medium",
                english === o.en ? "bg-brand-dark text-white dark:bg-white dark:text-black" : "text-brand-muted hover:text-brand-dark",
              )}
            >
              {o.label}
            </button>
          ))}
        </div>
      )}
      <ol className="space-y-2 rounded-lg border border-brand-border bg-card p-3">
        {turns.map((x, i) => {
          const mine = x.role === "owner";
          const text = showEn ? x.text_en || x.text : x.text;
          return (
            <li key={i} className={cn("flex flex-col", mine ? "items-end" : "items-start")}>
              <span className="mb-0.5 text-[10px] text-brand-muted">
                {who(x)}
                {x.start != null ? ` · ${clock(x.start)}` : ""}
              </span>
              <p
                lang={showEn && x.text_en ? "en" : language}
                className={cn(
                  "max-w-[85%] whitespace-pre-wrap rounded-2xl px-3 py-1.5 text-sm leading-6",
                  mine ? "rounded-br-sm bg-brand-dark text-white dark:bg-white/90 dark:text-black" : "rounded-bl-sm bg-subtle text-brand-dark",
                )}
              >
                {text}
              </p>
            </li>
          );
        })}
      </ol>
      <p className="mt-1 text-[11px] text-brand-muted">
        {t("Speakers separated automatically; may contain mistakes.")}
        {showEn ? ` ${t("Translated by AI.")}` : ""}
      </p>
    </div>
  );
}

function cap(s: string) {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 flex items-center gap-2 text-xs font-semibold text-brand-muted">
        {title}
        {count ? <span className="rounded-full bg-subtle px-1.5 text-[10px] font-semibold tabular text-brand-dark">{count}</span> : null}
      </h3>
      {children}
    </section>
  );
}

/** −1…+1 on a track: the marker sits where the call landed. */
function SentimentBar({ score }: { score: number }) {
  const { t } = useT();
  const pct = Math.max(0, Math.min(100, ((score + 1) / 2) * 100));
  return (
    <div>
      <div
        className="relative h-1.5 rounded-full bg-gradient-to-r from-red-400 via-brand-border to-emerald-400"
        role="meter"
        aria-valuemin={-1}
        aria-valuemax={1}
        aria-valuenow={score}
        aria-label={t("Sentiment")}
      >
        <span
          className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-card bg-brand-dark shadow"
          style={{ left: `${pct}%` }}
        />
      </div>
      <div className="mt-1 flex justify-between text-[10px] text-brand-muted">
        <span>{t("Negative")}</span>
        <span className="tabular">{score > 0 ? "+" : ""}{score.toFixed(2)}</span>
        <span>{t("Positive")}</span>
      </div>
    </div>
  );
}

function TaskItem({ task, href }: { task: CallTask; href: string }) {
  const { t, lang } = useT();
  return (
    <li className={cn("p-3", task.ai_review_suggested && "bg-amber-50/60 dark:bg-amber-500/5")}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <Link href={href} className="text-sm font-medium text-brand-dark hover:text-signal-red hover:underline">
            {task.title}
          </Link>
          {task.description && <p className="mt-0.5 text-xs leading-relaxed text-brand-muted">{task.description}</p>}
        </div>
        <Link href={href} className="btn-ghost !min-h-[28px] !px-1.5" aria-label={t("Open task")}>
          <ArrowUpRight size={14} />
        </Link>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className={cn("rounded px-1.5 py-0.5 font-medium", STATUS_CHIP[task.status] || "bg-subtle text-brand-dark")}>
          {t(task.status)}
        </span>
        <span className="text-brand-muted">{t(task.priority)}</span>
        {task.due_date && <span className="text-brand-muted">· {t("Due {date}", { date: fmtDate(task.due_date, lang) })}</span>}
        {task.assigned_to && <span className="text-brand-muted">· {task.assigned_to}</span>}
        {task.ai_review_suggested && (
          <span className="inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
            <AlertTriangle size={11} /> {t("AI suggestion · check before acting")}
          </span>
        )}
        {task.ai_confidence != null && (
          <span className="ml-auto tabular text-brand-muted" title={t("How sure the AI is that this is a real task")}>
            {t("{pct}% sure", { pct: Math.round(task.ai_confidence * 100) })}
          </span>
        )}
      </div>
      {task.ai_evidence && (
        <blockquote lang="mr" className="mt-2 border-l-2 border-brand-border pl-2 text-xs italic leading-relaxed text-brand-muted">
          “{task.ai_evidence}”
        </blockquote>
      )}
    </li>
  );
}

