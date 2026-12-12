"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useT } from "@/lib/i18n";

// Styles for the sandboxed mail document.
// - The mail sits in a horizontally scrollable wrapper, so a wide table keeps its
//   real width and scrolls sideways instead of being squeezed until every word
//   breaks one letter per line.
// - Text may wrap at spaces; long unbroken strings (URLs) may break in plain text,
//   but never inside table cells, and header cells don't wrap at all.
const MAIL_CSS =
  "html,body{margin:0;background:#fff;color:#1f2937;font-family:Arial,Helvetica,sans-serif;font-size:14px}" +
  "body{padding:8px;overflow-wrap:break-word}" +
  "#mail-scroll,.mail-table-scroll{overflow-x:auto;overflow-y:hidden;max-width:100%}" +
  "img{max-width:100%;height:auto}" +
  "td,th{overflow-wrap:normal;word-break:normal}" +
  "th{white-space:nowrap}" +
  "html,#mail-scroll,.mail-table-scroll{scrollbar-width:thin;scrollbar-color:#9ca3af transparent}";

/**
 * Give each table its own horizontal scroll box. Mail templates often put the
 * table inside a card with `overflow:hidden` (our own follow-up mails do), which
 * would otherwise cut the table off on a narrow screen. Outer tables and data
 * tables (with header cells) are wrapped; plain layout tables nested inside
 * another table are left alone. Only the mail's DOM is touched, no script runs
 * inside the sandbox.
 */
function wrapTables(doc: Document) {
  doc.querySelectorAll("table").forEach((tbl) => {
    const parent = tbl.parentElement;
    if (!parent || parent.classList.contains("mail-table-scroll")) return;
    if (parent.closest("table") && !tbl.querySelector("th")) return;
    const box = doc.createElement("div");
    box.className = "mail-table-scroll";
    parent.insertBefore(box, tbl);
    box.appendChild(tbl);
  });
}

/**
 * Shows an email's HTML the way it looked in the mailbox, isolated in a
 * sandboxed iframe: no scripts run (no `allow-scripts`), and the mail's CSS
 * can't leak into the app. `allow-same-origin` only lets us measure the
 * content height and wrap wide tables in scroll boxes; links open in a new tab.
 */
export function EmailHtmlView({ html, maxHeight = 720 }: { html: string; maxHeight?: number }) {
  const { t } = useT();
  const ref = useRef<HTMLIFrameElement>(null);
  const observerRef = useRef<ResizeObserver | null>(null);
  const [height, setHeight] = useState(160);
  const [expanded, setExpanded] = useState(false);

  const srcDoc = useMemo(
    () =>
      '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
      '<base target="_blank"><style>' +
      MAIL_CSS +
      '</style></head><body><div id="mail-scroll">' +
      html +
      "</div></body></html>",
    [html],
  );

  const measure = useCallback(() => {
    const doc = ref.current?.contentDocument;
    if (!doc?.body) return;
    // Measure the body, not the document: the document is at least as tall as
    // the iframe, so it would never let the iframe shrink back after a resize.
    setHeight(Math.max(60, Math.ceil(doc.body.getBoundingClientRect().height), doc.body.scrollHeight));
  }, []);

  // Re-measure when the mail's content height changes after load: images
  // arriving, or text re-wrapping when the window (and so the iframe) resizes.
  const onLoad = useCallback(() => {
    const doc = ref.current?.contentDocument;
    if (doc?.body) wrapTables(doc);
    measure();
    observerRef.current?.disconnect();
    if (!doc?.body || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(doc.body);
    observerRef.current = ro;
  }, [measure]);

  useEffect(() => () => observerRef.current?.disconnect(), []);

  const clipped = !expanded && height > maxHeight;
  return (
    <div className="w-full min-w-0 overflow-hidden rounded-lg border border-brand-border bg-white">
      <iframe
        ref={ref}
        title={t("Email")}
        sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
        srcDoc={srcDoc}
        onLoad={onLoad}
        className="block w-full"
        // When clipped, the iframe's own document scrolls vertically.
        style={{ height: clipped ? maxHeight : height, border: 0 }}
      />
      {height > maxHeight && (
        <button
          type="button"
          className="w-full border-t border-brand-border bg-subtle py-1 text-[11px] font-medium text-brand-muted hover:text-brand-dark"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? t("Show less") : t("Show full email")}
        </button>
      )}
    </div>
  );
}
