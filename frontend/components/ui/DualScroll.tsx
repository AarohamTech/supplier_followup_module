"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Wide table wrapper with a horizontal scrollbar at the TOP as well as inside
 * the box: users can scroll sideways without first going to the bottom of a
 * long list. The body scrolls both ways inside the box (max 70% of the
 * screen height); put `sticky top-0` on the <thead> to keep the header visible.
 */
export default function DualScroll({ children, className = "" }: { children: ReactNode; className?: string }) {
  const top = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [overflows, setOverflows] = useState(false);

  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const measure = () => {
      setWidth(el.scrollWidth);
      setOverflows(el.scrollWidth > el.clientWidth + 1);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, [children]);

  // Keep both scrollbars in step (guard against the echo scroll event).
  const syncing = useRef(false);
  const sync = (from: HTMLDivElement | null, to: HTMLDivElement | null) => {
    if (!from || !to) return;
    if (syncing.current) {
      syncing.current = false;
      return;
    }
    if (to.scrollLeft !== from.scrollLeft) {
      syncing.current = true;
      to.scrollLeft = from.scrollLeft;
    }
  };

  return (
    <div className={className}>
      <div
        ref={top}
        aria-hidden="true"
        onScroll={() => sync(top.current, body.current)}
        className={`overflow-x-auto overflow-y-hidden border-b border-brand-border ${overflows ? "" : "hidden"}`}
      >
        <div style={{ width, height: 1 }} />
      </div>
      <div ref={body} onScroll={() => sync(body.current, top.current)} className="max-h-[70vh] overflow-auto overscroll-contain">
        {children}
      </div>
    </div>
  );
}
