# Calls bridge: call summary and tasks into H-Connect

**For:** the H-Connect backend team
**From:** Call Recording Sync (callsync)
**Status:** callsync side built and tested against a stand-in; waiting for this endpoint on H-Connect.

## What it is for

Staff record their business calls with the Call Recording Sync app (they sign in with their H-Connect
account). For each call our server makes a Marathi transcript, then Claude writes an English summary,
the follow-up tasks, and the contact's mood. This endpoint puts that on H-Connect: the call and its
tasks, assigned to the person who made the call.

**One request per call** carries everything: call details, summary, mood, sentiment, transcript and
all of the call's tasks. It is not one request per task plus one for the summary.

## The endpoint

```
PUT /api/bridge/calls/{external_ref}
X-Webhook-Secret: <the same WEBHOOK_SECRET the ZanFlow bridge uses, or a separate one>
Content-Type: application/json
```

`external_ref` is ours and unique per call, e.g. `CALL-1234`. It appears in the URL and in the body.

### Request body

```json
{
  "external_system": "callsync",
  "external_ref": "CALL-1234",
  "owner": {
    "hconnect_user_id": 371,
    "username": "",
    "email": "aniruddha@…",
    "display_name": "Aniruddha"
  },
  "call": {
    "contact_name": "Deshmukh Constructions",
    "phone_number": "+9198xxxxxxxx",
    "direction": "incoming",
    "started_at": "2026-12-14T05:00:00Z",
    "duration_sec": 38.5,
    "received_at": "2026-12-14T05:01:12+00:00"
  },
  "summary": "Customer reported 20 bags of cement delivered wet and unusable and asked for a replacement. The owner promised to send someone tomorrow morning to inspect and replace the bags.",
  "contact_mood": "frustrated",
  "complaint": true,
  "escalation_risk": "medium",
  "mood_reason": "Customer said work has stopped and urged quick action.",
  "sentiment": { "label": "neutral", "score": -0.14, "negative_share": 0.12, "trend": "improved" },
  "transcript": { "language": "mr", "text": "हॅलो साहेब ते काल जो माल आला …", "truncated": false },
  "tasks": [
    {
      "external_ref": "CALL-1234-T1",
      "title": "Send person to inspect wet cement at Deshmukh Constructions",
      "description": "Customer reported 20 wet bags; inspect at the site tomorrow morning.",
      "priority": "HIGH",
      "due_date": "2026-12-15",
      "evidence": "मी उद्या आमचा माणूस पाठवतो बघायला",
      "confidence": 0.9,
      "review_suggested": false
    },
    {
      "external_ref": "CALL-1234-T2",
      "title": "Replace 20 damaged cement bags for Deshmukh Constructions",
      "description": "Replace the 20 bags that arrived wet.",
      "priority": "HIGH",
      "due_date": "2026-12-15",
      "evidence": "वीस बॅग बदलून देतो",
      "confidence": 0.88,
      "review_suggested": false
    }
  ],
  "generated_by": { "model": "claude-sonnet-5-5", "sentiment_model": "l3cube-pune/marathi-sentiment-md" }
}
```

| Field | Notes |
|---|---|
| `owner` | The H-Connect user signed in on the phone (the `id` from `/api/auth/me`). `null` for phones on old app versions. Put those on the staff board unassigned. |
| `call.started_at`, `received_at` | ISO 8601 with time zone. |
| `contact_mood` | `satisfied`, `neutral`, `confused`, `worried`, `frustrated`, `angry` or `unclear` |
| `escalation_risk` | `none`, `low`, `medium` or `high` |
| `sentiment` | From the Marathi sentiment model. `null` if that step failed. `score` is −1 to +1. |
| `transcript.text` | Marathi (Devanagari), up to 20,000 characters (`truncated: true` if cut). |
| `tasks` | 0–10 items. **An empty list is normal**: many calls need no follow-up. |
| `tasks[].priority` | `LOW`, `MEDIUM` or `HIGH`, as in your bridge. |
| `tasks[].due_date` | `YYYY-MM-DD` or `null`. |
| `tasks[].confidence` | 0–1: how sure the AI is that this is a real task, given recognition errors in the transcript. |
| `tasks[].review_suggested` | `true` when confidence < 0.6. Please show these apart, e.g. "AI suggestion · check before acting". |

## What H-Connect should do

1. **Upsert the call** on (`external_system`, `external_ref`): create it the first time, update it on a repeat.
2. **Upsert each task** on its own `external_ref`, as `POST /api/bridge/tasks` does today:
   - **Assignee:** `owner.hconnect_user_id`.
   - **Assigned by:** "Call assistant (AI)".
   - **`task_source`:** a value showing it came from a call (a new `CALL`, or `INTERNAL` plus a marker; your choice).
   - **Status:** seed `TODO` on creation only. After that, people own the status.
   - **Link:** each task links to its call, so the summary, mood and transcript are one tap away.
3. **Do it in one transaction:** the call and all its tasks, or nothing.
4. **Repeat sends are normal.** We retry on network errors and timeouts, so the same request may arrive twice. It must not create duplicates. A task missing from a later send should be left alone, not deleted.

### Response `200`

```json
{
  "call_id": 88,
  "created": true,
  "tasks": [
    { "external_ref": "CALL-1234-T1", "task_id": 512, "created": true },
    { "external_ref": "CALL-1234-T2", "task_id": 513, "created": true }
  ],
  "unmapped_owner": false
}
```

We store this, so we can link back to H-Connect and show the task IDs.

### Errors

| Status | When | What we do |
|---|---|---|
| `401` | wrong secret | pause all pushes and retry later; nothing is lost |
| `404` / `400` | bad request or unknown route | mark that call failed and stop retrying it |
| `422` | body fails validation (please say which field in `detail`) | retry a few times, then mark failed |
| `429`, `5xx`, timeout | busy or down | pause, then retry with a growing delay; nothing is lost |

## Volume

About one request per recorded call, each about 2–25 KB. With about 200 staff that's a few thousand a day. Calls are sent one at a time as they finish processing.

When this goes live, everything recorded since will be sent once, in order.

## What we need from you

1. The endpoint above. The path and fields are open to change; tell us and we'll match.
2. The **base URL** and **secret** for our server.
3. Your choice for `task_source` and for how AI or low-confidence tasks are labelled.
4. **Optional:** a callback when a call's task changes status, like the ZanFlow callback. Not needed for the first version.
