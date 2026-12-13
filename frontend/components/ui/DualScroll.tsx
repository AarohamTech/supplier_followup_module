"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Wide table wrapper whose horizontal scrollbar is at the TOP, so users can
 * scroll sideways without first going to the bottom of a long list. The table
 * itself shows no native scrollbars (rows follow the normal page scroll;
 * trackpad / shift+wheel / touch still scroll it sideways).
 *
 * `pinHeader`: rows scroll inside the box and the `sticky top-0` <thead> stays
 * put. Extra scrollbars are drawn at the bottom (sideways, in step with the
 * top one) and on the right — the right one starts BELOW the header row, so
 * only the list scrolls next to it, never the header.
 */
export default function DualScroll({
  children,
  className = "",
  pinHeader = false,
}: {
  children: ReactNode;
  className?: string;
  pinHeader?: boolean;
}) {
  const top = useRef<HTMLDivElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const right = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [overflows, setOverflows] = useState(false);
  const [headH, setHeadH] = useState(0);
  const [listH, setListH] = useState(0);
  const [overflowsY, setOverflowsY] = useState(false);

  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const measure = () => {
      setWidth(el.scrollWidth);
      setOverflows(el.scrollWidth > el.clientWidth + 1);
      if (pinHeader) {
        const h = (el.querySelector("thead") as HTMLElement | null)?.offsetHeight ?? 0;
        setHeadH(h);
        // Right bar is (box height - header) tall; its content adds the hidden rows.
        setListH(el.scrollHeight - h);
        setOverflowsY(el.scrollHeight > el.clientHeight + 1);
      }
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, [children, pinHeader]);

  // Keep the bars and the table in step (only write when the value differs,
  // so the echo scroll events stop at once).
  const syncX = (from: HTMLDivElement | null) => {
    if (!from) return;
    for (const r of [top, body, bottom]) {
      const el = r.current;
      if (el && el !== from && el.scrollLeft !== from.scrollLeft) el.scrollLeft = from.scrollLeft;
    }
  };
  const syncY = (from: HTMLDivElement | null, to: HTMLDivElement | null) => {
    if (from && to && to.scrollTop !== from.scrollTop) to.scrollTop = from.scrollTop;
  };

  const hBar = (ref: typeof top, edge: string) => (
    <div
      ref={ref}
      aria-hidden="true"
      onScroll={() => syncX(ref.current)}
      className={`overflow-x-auto overflow-y-hidden ${edge} border-brand-border ${overflows ? "" : "hidden"}`}
    >
      <div style={{ width, height: 1 }} />
    </div>
  );

  if (!pinHeader) {
    return (
      <div className={className}>
        {hBar(top, "border-b")}
        <div ref={body} onScroll={() => syncX(body.current)} className="no-scrollbar overflow-x-auto overflow-y-hidden">
          {children}
        </div>
      </div>
    );
  }

  return (
    <div className={className}>
      {hBar(top, "border-b")}
      <div className="relative">
        <div
          ref={body}
          onScroll={() => {
            syncX(body.current);
            syncY(body.current, right.current);
          }}
          className={`no-scrollbar overflow-auto overscroll-contain max-h-[calc(100vh-13rem)] ${overflowsY ? "mr-4" : ""}`}
        >
          {children}
        </div>
        {/* Right scrollbar: a spacer the height of the header row, then the bar for the list only. */}
        <div aria-hidden="true" className={`absolute inset-y-0 right-0 flex w-4 flex-col ${overflowsY ? "" : "hidden"}`}>
          <div className="shrink-0" style={{ height: headH }} />
          <div
            ref={right}
            onScroll={() => syncY(right.current, body.current)}
            className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-contain"
          >
            <div style={{ height: listH, width: 1 }} />
          </div>
        </div>
      </div>
      {hBar(bottom, "border-t")}
    </div>
  );
}
