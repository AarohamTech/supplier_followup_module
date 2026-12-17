# Calls bridge: HELI-style summary, English turns and task linking

**For:** the Call Recording Sync (callsync) team. **From:** H-Connect. **Date:** 2026-12-17.
**Endpoint unchanged:** `PUT /api/bridge/calls/{external_ref}`.

## Short version

H-Connect now stores and shows six new things for each call. All of them are **optional**: today's requests keep working.

1. The speaker turns you already send in `transcript.turns`. Until now H-Connect dropped them.
2. An English translation for each turn: `text_en`.
3. A short `title`, `summary_points` (bullets) and `decisions`, as in HELI.
4. Per task: `assignee_hint` (who should do it), `supplier_hint`, `po_hint`.
5. Per call: `supplier_hint`, `po_hint`.
6. Text and lists that are too long are **cut, not refused**, so a long AI answer never loses a call.

The matching code change for callsync is in [`callsync-heli-analysis.patch`](callsync-heli-analysis.patch), against `~/stack` on `harmony-ms` (`services/analysis/analysis.py`, `services/pipeline/bridge.py`). It still uses one Claude request per call, with a longer prompt and schema.

## New fields

```json
{
  "title": "Wet cement bags replacement for Deshmukh",
  "summary": "Customer reported 20 wet bags; we promised replacement.",
  "summary_points": ["20 bags arrived wet.", "Prasad will inspect tomorrow."],
  "decisions": ["Replace 20 bags by Monday."],
  "supplier_hint": "Shree Steel",
  "po_hint": "PO-2412-0164",
  "transcript": {
    "language": "mr", "text": "…", "truncated": false,
    "turns": [
      { "speaker": "A", "role": "owner",   "start": 0.0, "end": 2.1, "text": "हॅलो बोला", "text_en": "Hello, go ahead." },
      { "speaker": "B", "role": "contact", "start": 2.1, "end": 9.4, "text": "वीस बॅग ओल्या होत्या", "text_en": "Twenty bags were wet." }
    ]
  },
  "tasks": [
    { "external_ref": "CALL-42-T1", "title": "Inspect wet cement bags", "…": "…",
      "assignee_hint": "Prasad", "supplier_hint": "", "po_hint": "PO-2412-0164" }
  ]
}
```

| Field | Limit (cut beyond) | What H-Connect does with it |
|---|---|---|
| `title` | 120 chars | Shown above the summary. |
| `summary_points` | 8 items × 300 chars | Shown as bullets. `summary` is still used in lists and as the fallback. |
| `decisions` | 8 items × 300 chars | Own "Decisions" section. |
| `transcript.turns[]` | 400 turns, `text`/`text_en` 4000 chars | Chat view: owner on the right, contact on the left, with an English / मराठी switch. An unknown `role` becomes `unknown`. |
| `tasks[].assignee_hint` | 128 chars | On **creation only**: if exactly one active H-Connect user matches (full name, username, or a unique first name, within the owner's company), the task goes to them and the owner is added as a watcher. Otherwise the owner keeps it. |
| `tasks[].po_hint` / `supplier_hint` | 64 / 255 chars | Fills the task's PO and supplier while nobody has set them. The PO wins over the supplier. |
| `po_hint` / `supplier_hint` (call) | 64 / 255 chars | Links the call to the PO (else the first task PO found), **unless a person already linked or cleared it** in the app. |

## Notes for the callsync side (in the patch)

- **Turns:** the analysis builds them itself (consecutive pieces by the same voice joined), numbers them `T1, T2, …` in the prompt and returns them with translations in `turns`. The bridge sends exactly those, so a translation can't land on the wrong turn. Older stored results without `turns` fall back to the bridge's own split, without translation.
- **Calls with too little speech** still return `turns` (untranslated) and empty summary fields.
- **Translation rules in the prompt:** keep names, numbers and quantities exactly; fix obvious recognition errors only when the meaning is clear; never add anything.
- **PO numbers:** the prompt says never to invent one. H-Connect only links a PO number that exists.
- **Cost:** the translation adds output tokens, roughly doubling the per-call cost on Sonnet 5.5 (about $0.008 → $0.015). `CLAUDE_MODEL` can switch the model.
- **Prompt caching:** the instructions are the same for every call, so they're sent with `cache_control`. Repeat calls within 5 minutes read them from cache at 0.1× the input price. `cost_usd` now counts cache writes (1.25×) and reads (0.1×).

## Please confirm

1. That you're happy to apply the patch, or tell us what to change.
2. A test call (for example `CALL-TEST-2`) once it's live, so we can check the chat view and the linking on real data.
