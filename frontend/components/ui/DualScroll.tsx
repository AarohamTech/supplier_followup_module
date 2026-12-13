"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Wide table wrapper whose only horizontal scrollbar is at the TOP, so users
 * can scroll sideways without first going to the bottom of a long list. The
 * table itself shows no scrollbars (rows follow the normal page scroll;
 * trackpad / shift+wheel / touch still scroll it sideways).
 *
 * `pinHeader`: rows scroll inside the box, with scrollbars at the bottom and
 * right as well as the top (mouse
 * wheel / touch work too) so a `sticky top-0` <thead> and the top scrollbar stay
 * on screen while scrolling down a long list.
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
      <div ref={body} onScroll={() => sync(body.current, top.current)} className={
          pinHeader
            ? "overflow-auto overscroll-contain max-h-[calc(100vh-13rem)]"
            : "no-scrollbar overflow-x-auto overflow-y-hidden"
        }
      >
        {children}
      </div>
    </div>
  );
}
