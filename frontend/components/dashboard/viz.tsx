"use client";

// Small, quiet chart primitives shared by the dashboard cards.
// Colour comes from the theme tokens (light/dark and the company-101 blue swap
// are handled by CSS variables); identity is never colour alone — every signal
// carries a shape and a label.
import Link from "next/link";
import type { ReactNode } from "react";

export const SIGNAL_FILL: Record<string, string> = {
  GREEN: "rgb(var(--signal-green))",
  YELLOW: "rgb(var(--signal-yellow))",
  RED: "rgb(var(--signal-red))",
  BLACK: "rgb(var(--signal-black))",
};
// Text set inside a filled block: white on the strong fills, near-black on yellow;
// the black fill flips with the theme, so its text uses the card colour.
const SIGNAL_INK: Record<string, string> = {
  GREEN: "#FFFFFF",
  YELLOW: "#111827",
  RED: "#FFFFFF",
  BLACK: "rgb(var(--card))",
};

export function Panel({
  title,
  action,
  children,
  className = "",
}: {
  title: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card flex flex-col p-5 ${className}`}>
      <header className="mb-4 flex items-baseline justify-between gap-3">
        <h3 className="min-w-0 truncate font-display text-[17px] font-semibold leading-tight text-brand-dark">{title}</h3>
        {action}
      </header>
      {children}
    </section>
  );
}

export function PanelLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="shrink-0 text-[13px] font-semibold text-brand-muted underline-offset-[3px] transition-colors hover:text-brand-dark hover:underline"
    >
      {children}
    </Link>
  );
}

/** Signal mark: colour + shape (square, triangle, diamond, circle). */
export function SignalShape({ signal, className = "" }: { signal: string; className?: string }) {
  if (signal === "BLACK") return <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 bg-signal-black ${className}`} />;
  if (signal === "RED")
    return (
      <span
        aria-hidden="true"
        className={`inline-block h-0 w-0 shrink-0 border-x-[6px] border-b-[10px] border-x-transparent border-b-signal-red ${className}`}
      />
    );
  if (signal === "YELLOW")
    return <span aria-hidden="true" className={`inline-block h-2 w-2 shrink-0 rotate-45 rounded-[1px] bg-signal-yellow ${className}`} />;
  return <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full bg-signal-green ${className}`} />;
}

const pct = (v: number, max: number) => (max > 0 ? Math.max(0, Math.min(100, (v / max) * 100)) : 0);

/** One ratio against its whole: label + figure on a line, a thin bar under it. */
export function Meter({
  label,
  value,
  max,
  fill = "rgb(var(--brand-dark))",
  figure,
  mark,
  onClick,
  delay = 0,
}: {
  label: ReactNode;
  value: number;
  max: number;
  fill?: string;
  figure?: ReactNode;
  mark?: ReactNode;
  onClick?: () => void;
  delay?: number;
}) {
  const w = pct(value, max);
  const body = (
    <>
      <span className="flex items-baseline justify-between gap-3 text-sm">
        <span className="flex min-w-0 items-center gap-2 text-brand-muted">
          {mark}
          <span className="truncate">{label}</span>
        </span>
        <span className="tabular shrink-0 font-semibold text-brand-dark">{figure ?? value.toLocaleString("en-IN")}</span>
      </span>
      <span className="mt-1.5 block h-1.5 overflow-hidden rounded-full bg-subtle">
        <span
          className="ck-growx block h-full rounded-full"
          style={{ width: `${w}%`, minWidth: value > 0 ? 4 : 0, background: fill, animationDelay: `${delay}ms` }}
        />
      </span>
    </>
  );
  return onClick ? (
    <button type="button" onClick={onClick} className="-mx-2 block w-[calc(100%+1rem)] rounded-lg px-2 py-1 text-left transition-colors hover:bg-subtle/70 active:scale-[0.99]">
      {body}
    </button>
  ) : (
    <div className="py-1">{body}</div>
  );
}

export interface SegmentPart {
  key: string;
  label: string;
  value: number;
  signal: string; // drives fill, ink and shape
}

/** One whole split into ≤ 6 parts: a 28px segmented bar, shares printed where
 * they fit, and a legend that carries names and counts. */
export function SegmentedBar({
  parts,
  onPick,
  ariaLabel,
}: {
  parts: SegmentPart[];
  onPick?: (key: string) => void;
  ariaLabel: string;
}) {
  const total = parts.reduce((a, p) => a + p.value, 0);
  const share = (v: number) => (total ? Math.round((v / total) * 100) : 0);
  return (
    <div>
      {total === 0 ? (
        <div className="h-7 rounded bg-subtle" aria-label={ariaLabel} role="img" />
      ) : (
        <div role="group" aria-label={ariaLabel} className="flex h-7 gap-0.5">
          {parts
            .filter((p) => p.value > 0)
            .map((p, i) => {
              const s = share(p.value);
              const text = `${p.label}: ${p.value.toLocaleString("en-IN")} (${s}%)`;
              const cls = "ck-growx flex h-full min-w-[6px] items-center overflow-visible rounded px-2 text-[13px] font-semibold";
              const style = { flexGrow: p.value, flexBasis: 0, background: SIGNAL_FILL[p.signal], color: SIGNAL_INK[p.signal], animationDelay: `${i * 60}ms` };
              const inner = s >= 12 ? `${s}%` : null;
              return onPick ? (
                <button key={p.key} type="button" title={text} aria-label={text} onClick={() => onPick(p.key)} className={`${cls} transition-[filter] hover:brightness-110 active:scale-[0.98]`} style={style}>
                  {inner}
                </button>
              ) : (
                <span key={p.key} title={text} aria-label={text} role="img" className={cls} style={style}>
                  {inner}
                </span>
              );
            })}
        </div>
      )}
      <ul className="mt-4 grid grid-cols-2 gap-x-4 gap-y-1">
        {parts.map((p) => {
          const row = (
            <>
              <span className="flex min-w-0 items-center gap-2 text-brand-muted">
                <span className="grid w-3 place-items-center">
                  <SignalShape signal={p.signal} />
                </span>
                <span className="truncate">{p.label}</span>
              </span>
              <span className="tabular shrink-0 font-semibold text-brand-dark">{p.value.toLocaleString("en-IN")}</span>
            </>
          );
          return (
            <li key={p.key}>
              {onPick ? (
                <button type="button" onClick={() => onPick(p.key)} className="-mx-1.5 flex w-[calc(100%+0.75rem)] items-center justify-between gap-2 rounded-md px-1.5 py-1 text-sm transition-colors hover:bg-subtle/70">
                  {row}
                </button>
              ) : (
                <span className="flex items-center justify-between gap-2 py-1 text-sm">{row}</span>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** Ranked horizontal bars, one hue, largest first. `muted` rows (e.g. "Others")
 * sit in the de-emphasis grey and are not clickable. */
export function RankedBars({
  rows,
  onPick,
}: {
  rows: { name: string; value: number; muted?: boolean }[];
  onPick?: (name: string) => void;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="flex flex-col gap-1">
      {rows.map((r, i) => {
        const w = pct(r.value, max);
        const body = (
          <>
            <span className="flex items-baseline justify-between gap-3 text-sm">
              <span className="truncate text-brand-dark" title={r.name}>
                {r.name}
              </span>
              <span className="tabular shrink-0 font-semibold text-brand-dark">{r.value.toLocaleString("en-IN")}</span>
            </span>
            <span className="mt-1 block h-1.5">
              <span
                className={`ck-growx block h-full rounded-r-[4px] rounded-l-[1px] ${r.muted ? "bg-brand-muted/35" : "bg-brand-dark/70"}`}
                style={{ width: `${w}%`, minWidth: r.value > 0 ? 3 : 0, animationDelay: `${i * 40}ms` }}
              />
            </span>
          </>
        );
        return (
          <li key={r.name}>
            {onPick && !r.muted ? (
              <button type="button" onClick={() => onPick(r.name)} className="-mx-2 block w-[calc(100%+1rem)] rounded-lg px-2 py-1 text-left transition-colors hover:bg-subtle/70 active:scale-[0.99]">
                {body}
              </button>
            ) : (
              <div className="py-1">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
