"use client";

import { memo, useEffect, useRef, useState } from "react";
import { Send } from "@/components/icons";
import { useT } from "@/lib/i18n";
import { useDebouncedCallback, useRenderCount } from "./hooks";

interface ReplyComposerProps {
  mailId: number;
  recipientName: string;
  /** Increment `nonce` to push suggested text into the composer. */
  seed?: { text: string; nonce: number };
  sending: boolean;
  onSend: (text: string) => void;
}

function draftKey(mailId: number) {
  return `cm-draft-${mailId}`;
}

/**
 * Reply text is kept LOCAL to this component. Typing never re-renders the
 * parent workspace, never hits the API, and autosave to localStorage is
 * debounced. This is the single most important fix for typing lag.
 */
function ReplyComposerBase({
  mailId,
  recipientName,
  seed,
  sending,
  onSend,
}: ReplyComposerProps) {
  useRenderCount("ReplyComposer");
  const { t } = useT();
  const [text, setText] = useState("");
  const lastSeedNonce = useRef<number | null>(null);

  // Load any saved draft when switching mails.
  useEffect(() => {
    let saved = "";
    try {
      saved = window.localStorage.getItem(draftKey(mailId)) || "";
    } catch {
      saved = "";
    }
    setText(saved);
  }, [mailId]);

  // Apply a suggested reply only when the user clicks "Use" (nonce changes).
  useEffect(() => {
    if (seed && seed.nonce !== lastSeedNonce.current) {
      lastSeedNonce.current = seed.nonce;
      setText(seed.text);
    }
  }, [seed]);

  const saveDraft = useDebouncedCallback((value: string) => {
    try {
      if (value) window.localStorage.setItem(draftKey(mailId), value);
      else window.localStorage.removeItem(draftKey(mailId));
    } catch {
      /* ignore quota / unavailable storage */
    }
  }, 600);

  function handleChange(value: string) {
    setText(value);
    saveDraft(value);
  }

  function handleSend() {
    const trimmed = text.trim();
    if (!trimmed || sending) return;
    onSend(trimmed);
    setText("");
    try {
      window.localStorage.removeItem(draftKey(mailId));
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="border-t border-brand-border bg-card px-5 py-3">
      <textarea
        value={text}
        onChange={(e) => handleChange(e.target.value)}
        placeholder={t("Type your response to {name}…", { name: recipientName })}
        aria-label={t("Reply to {name}", { name: recipientName })}
        rows={2}
        className="min-h-[4.5rem] w-full resize-none rounded-lg border border-brand-border bg-subtle px-3 py-2.5 text-sm outline-none focus:border-signal-red/40 focus:bg-card"
      />
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] text-brand-muted">{t("Draft autosaved locally")}</span>
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={handleSend}
            disabled={sending || !text.trim()}
            className="inline-flex items-center gap-1.5 rounded-md bg-signal-red px-3.5 py-1.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            {sending ? t("Sending…") : t("Send Response")}
            <Send className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

export const ReplyComposer = memo(ReplyComposerBase);
