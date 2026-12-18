# Calls bridge: new optional field `transcript.turns` (speaker separation)

For: the H-Connect team. Endpoint unchanged: `PUT /api/bridge/calls/{external_ref}`.

## What changes

Each call's `transcript` object gets one new field, `turns`: the conversation split by voice.
Nothing else in the request changes. `transcript.text` stays as it is, so the current Calls page
keeps working without any change. You already ignore unknown fields, so nothing breaks before
you build the display.

```json
"transcript": {
  "language": "mr",
  "text": "हॅलो बोल कि अरे आम्ही एक ॲप बनवलोय ...",
  "truncated": false,
  "turns": [
    { "speaker": "A", "role": "owner",   "start": 0.0, "end": 2.1, "text": "हॅलो बोल कि" },
    { "speaker": "B", "role": "contact", "start": 2.1, "end": 9.4, "text": "अरे आम्ही एक ॲप बनवलोय ..." },
    { "speaker": "A", "role": "owner",   "start": 9.4, "end": 12.0, "text": "हो सांग" }
  ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `speaker` | string, `"A"`, `"B"`, `"C"` | Voice label, in order of first appearance. Only for this call; `A` in one call has nothing to do with `A` in another. |
| `role` | `owner` / `contact` / `other` / `unknown` | Who the voice is: `owner` = the H-Connect user whose phone recorded the call; `contact` = the other party; `other` = a third person; `unknown` = could not tell. |
| `start`, `end` | number, seconds from the start of the recording | |
| `text` | string, Marathi (Devanagari) | What that voice said in this turn. |

- `turns` is `[]` when the call could not be split (very short call, one voice, or the step was off). Show `transcript.text` then.
- Turns are in time order and do not overlap. Together they are at most 20,000 characters.
- Speaker labels come from automatic voice separation on phone-quality mono audio, and roles from the AI reading the conversation. Both are usually right but can be wrong on short or overlapping phrases.

## Suggested display (optional)

On the call page, when `turns` is not empty, show the transcript as a chat:

- `owner` on the right, labelled with the owner's name; `contact` on the left, labelled with the contact name; `other` / `unknown` on the left, labelled "Speaker B" etc.
- the time (`start`, as m:ss) on each bubble
- a small note: "Speakers separated automatically, may contain mistakes"

Store `turns` as JSON with the call. A repeated PUT for the same call replaces it, like the other fields.

## Please confirm

1. That `turns` is stored and returned with the call (or tell us if you'd rather not store it yet).
2. Whether you will build the chat view, and roughly when.
