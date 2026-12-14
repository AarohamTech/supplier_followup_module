"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { AlertTriangle, ArrowUpRight, Phone } from "@/components/icons";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import type { CallDetail, CommunicationTask } from "@/lib/types";

import { MOOD, RISK, callTitle, duration, when } from "./shared";

/** Label for a task's source badge: CALL tasks read "AI · from call". */
export function sourceLabel(source: string | null | undefined, t: (s: string) => string): string {
  return source === "CALL" ? t("AI · from call") : t(source || "SUPPLIER");
}

/** Amber chip for low-confidence AI tasks ("check before acting"). */
export function ReviewBadge({ task, className }: { task: CommunicationTask; className?: string }) {
  const { t } = useT();
  if (!task.ai_review_suggested) return null;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
        className,
      )}
      title={t("The AI was not sure this is a real task. Check the call before acting.")}
    >
      <AlertTriangle size={10} /> {t("Check before acting")}
    </span>
  );
}

/**
 * "From call" block on the task detail: the recorded call a CALL task came
 * from — who, when, the English summary, mood, and the Marathi words the task
 * was taken from — with a link to the full call. Renders nothing for other tasks
 * or when the call is not visible to the viewer.
 */
export default function TaskCallBlock({ task, callsHref }: { task: CommunicationTask; callsHref: string }) {
  const { t, lang } = useT();
  const [call, setCall] = useState<CallDetail | null>(null);
  // The call can be out of reach (another person's call): show the task's own
  // AI details and skip the call part rather than spin forever.
  const [failed, setFailed] = useState(false);
  const id = task.bridge_call_id;

  useEffect(() => {
    let alive = true;
    setCall(null);
    setFailed(false);
    if (!id) return;
    api
      .getCall(id)
      .then((c) => alive && setCall(c))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [id]);

  if (!id) return null;
  const mood = call?.contact_mood ? MOOD[call.contact_mood] : null;
  const risk = call?.escalation_risk ? RISK[call.escalation_risk] : null;

  return (
    <div className={cn("rounded-lg border p-3", task.ai_review_suggested ? "border-amber-200 bg-amber-50/60 dark:border-amber-500/30 dark:bg-amber-500/5" : "border-brand-border bg-subtle/60")}>
      <div className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-brand-muted">
        <Phone size={12} /> {t("From call")}
        {call && (
          <Link href={`${callsHref}?call=${call.id}`} className="ml-auto inline-flex items-center gap-0.5 font-medium normal-case text-signal-red hover:underline">
            {t("Open call")} <ArrowUpRight size={11} />
          </Link>
        )}
      </div>
      {task.ai_review_suggested && (
        <p className="mb-2 flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-300">
          <AlertTriangle size={13} className="mt-0.5 shrink-0" />
          {t("AI suggestion · check before acting. The AI was not sure this is a real task.")}
        </p>
      )}
      {call ? (
        <>
          <div className="text-sm font-medium text-brand-dark">{callTitle(call, t("Unknown number"))}</div>
          <div className="mt-0.5 flex flex-wrap gap-x-3 text-[11px] text-brand-muted">
            <span>{when(call.started_at, t, lang)}</span>
            {call.duration_sec != null && <span>{duration(call.duration_sec)}</span>}
            {call.owner_name && <span>{t("by {name}", { name: call.owner_name })}</span>}
          </div>
          {(mood || call.complaint || risk) && (
            <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
              {mood && (
                <span className="inline-flex items-center gap-1 text-brand-muted">
                  <span className={cn("h-2 w-2 rounded-full", mood.dot)} /> {t(mood.label)}
                </span>
              )}
              {call.complaint && <span className="badge badge-overdue !text-[10px]">{t("Complaint")}</span>}
              {risk && <span className={cn("badge !text-[10px]", risk.cls)}>{t(risk.label)}</span>}
            </div>
          )}
          {call.summary && <p className="mt-2 text-xs leading-relaxed text-brand-dark">{call.summary}</p>}
        </>
      ) : failed ? null : (
        <div className="skeleton h-10 w-full" />
      )}
      {task.ai_evidence && (
        <blockquote lang="mr" className="mt-2 border-l-2 border-brand-border pl-2 text-xs italic leading-relaxed text-brand-muted">
          “{task.ai_evidence}”
          {task.ai_confidence != null && (
            <span className="ml-1 not-italic tabular">· {t("{pct}% sure", { pct: Math.round(task.ai_confidence * 100) })}</span>
          )}
        </blockquote>
      )}
    </div>
  );
}
