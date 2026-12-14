import type { CallMood, CallRisk, CallRow, CallView } from "@/lib/types";

/** Contact mood → label + dot colour. Calm moods stay quiet; upset ones are warm. */
export const MOOD: Record<CallMood, { label: string; dot: string }> = {
  satisfied: { label: "Satisfied", dot: "bg-signal-green" },
  neutral: { label: "Neutral", dot: "bg-brand-muted" },
  confused: { label: "Confused", dot: "bg-sky-500" },
  worried: { label: "Worried", dot: "bg-signal-yellow" },
  frustrated: { label: "Frustrated", dot: "bg-orange-500" },
  angry: { label: "Angry", dot: "bg-signal-red" },
  unclear: { label: "Unclear", dot: "bg-brand-border" },
};

/** Escalation risk → badge. "none" and "low" are not shown on rows. */
export const RISK: Record<CallRisk, { label: string; cls: string } | null> = {
  none: null,
  low: null,
  medium: { label: "Medium risk", cls: "badge-due" },
  high: { label: "High risk", cls: "badge-overdue" },
};

export const VIEWS: { key: CallView; label: string }[] = [
  { key: "all", label: "All" },
  { key: "complaints", label: "Complaints" },
  { key: "high_risk", label: "High risk" },
  { key: "has_tasks", label: "Has tasks" },
];

export const PERIODS: { days: number | null; label: string }[] = [
  { days: null, label: "Any time" },
  { days: 1, label: "Last 24 hours" },
  { days: 7, label: "Last 7 days" },
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
];

/** Task status → small chip colour (mirrors the task board). */
export const STATUS_CHIP: Record<string, string> = {
  TODO: "bg-subtle text-brand-dark",
  IN_PROGRESS: "bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300",
  DONE: "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300",
  BLOCKED: "bg-red-50 text-signal-red dark:bg-red-500/15",
};

export function callTitle(c: Pick<CallRow, "contact_name" | "phone_number">, unknown: string): string {
  return c.contact_name?.trim() || c.phone_number?.trim() || unknown;
}

export function duration(sec: number | null | undefined): string {
  if (sec == null) return "";
  const s = Math.round(sec);
  if (s < 60) return `${s}s`;
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

/** "Today 10:30 am", "Yesterday 4:05 pm", "12 Dec 9:10 am" — in the viewer's clock. */
export function when(iso: string | null | undefined, t: (s: string, v?: Record<string, string>) => string, lang: "en" | "mr"): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const locale = lang === "mr" ? "mr-IN-u-nu-latn" : "en-IN";
  const time = d.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" });
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const yesterday = new Date(today.getTime() - 864e5);
  if (d >= today) return t("Today {time}", { time });
  if (d >= yesterday) return t("Yesterday {time}", { time });
  return `${d.toLocaleDateString(locale, { day: "numeric", month: "short" })} ${time}`;
}

export function initials(name: string): string {
  const letters = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0])
    .join("")
    .toUpperCase();
  return /[A-Z0-9ऀ-ॿ]/.test(letters) ? letters : "#";
}
