# H-Connect × Call Recording Sync: integration handoff

**Audience:** the engineer (or coding agent) working on the H-Connect backend.
**Goal:** every recorded business call's **summary and follow-up tasks** appear in H-Connect, on the
dashboard of the person who made the call.
**Date:** 2026-12-14.

This document covers the whole flow from start to end:

- §1–2: the parts that already work and depend on H-Connect's existing APIs. **Keep these stable.**
- §3: **the one new endpoint H-Connect needs to add.**
- §4–6: optional additions, an acceptance checklist, and the hand-back.

---

## 0. The system at a glance

Call Recording Sync ("callsync") is an Android app plus a server owned by the same company.

```
 Staff phone (Android app "Call Recording Sync")
   │  ① sign in with H-Connect account ───────────────────────────────► H-Connect  /api/auth/mobile/login   (exists)
   │  ② Tasks tab: user's own tasks ──────────────────────────────────► H-Connect  /api/me/tasks            (exists)
   │  ③ after each call: upload recording, Bearer = H-Connect token ─► callsync upload server
   │                                                                     │ ④ verify token ─► H-Connect /api/auth/me (exists)
   │                                                                     ▼
   │                                          callsync pipeline (private network)
   │                                            transcribe (Marathi speech-to-text, AI4Bharat IndicConformer)
   │                                            sentiment  (Marathi sentiment, L3Cube MahaBERT)
   │                                            analysis   (Claude: English summary, tasks, contact mood)
   │                                                                     │
   │                                                                     ▼ ⑤ ONE request per call
   └─────────────────────────────────────────────────────────────────► H-Connect  PUT /api/bridge/calls/{external_ref}   ← NEW
                                                                         (call + summary + mood + sentiment + transcript + all tasks)
   ② then shows those tasks, because they are assigned to the user.
```

**Calls are mostly in Marathi.** Summaries and tasks are written in **English**. Transcripts stay in Marathi (Devanagari).

---

## 1. H-Connect APIs callsync already uses: keep these as they are

All under `https://h-connect.harmonytech.in/api`. These follow the "Mobile (Android) Auth API" and "My Tasks API" documents you supplied, and are in production use.

| # | Endpoint | Called by | What we rely on |
|---|---|---|---|
| 1 | `POST /api/auth/mobile/login` | Android app | Body `{username\|email, password, company}`. 200 → `access_token` (7 days), `expires_in`, `user{id, username, email, full_name, role, is_active, must_change_password}`, `company{code, display_name}`. 401 `{"detail":"Invalid credentials"}`. |
| 2 | `GET /api/auth/me` | Android app, and **the callsync server** (to verify every uploading phone) | 200 → the `user` object. **401** = expired, invalid or deactivated (we then ask the user to sign in again). |
| 3 | `POST /api/auth/change-password` | Android app | `{current_password, new_password}` (8–128 chars) → `{"ok": true}`; 400 on a wrong current password. Used when `must_change_password` is true, and from the Profile screen. |
| 4 | `GET /api/auth/companies` | (company codes 101 = Enterprise, 102 = Hariom Tech) | Used to fix the two codes in the app. |
| 5 | `GET /api/me/tasks?limit=1000` | Android app, "My Tasks" home screen | List of task objects (`id, title, description, status, priority, signal, task_source, supplier_name, supplier_po_no, material_name, assigned_to, assigned_to_user_id, assigned_by, watchers, progress_percent, due_date, created_at, comments_count, attachment_count, ai_summary, linked_mail_id, customer_mail_id, escalation_level`). Open tasks only (admins also DONE). 401/403 → sign in again. |
| 6 | `{base}/tasks?task={id}` (web page) | Android app | "Open in H-Connect" button opens a task on the website. |

**How we use these:**

- **Allowed roles:** callsync accepts `employee`, `admin`, `manager`, `user` and `viewer`, and refuses `supplier`.
- **Token checks are cached:** the server asks `/api/auth/me` once per token every 5 minutes. A 401 or 403 is remembered for 30 seconds. So deactivating a user takes effect in callsync within 5 minutes.
- **If H-Connect is down,** callsync answers phones with "try again later" and never signs anyone out.

**Please don't change** the paths, field names, the 401 meaning, or `user.id` (we store it as the owner of every call) without telling us.

---

## 2. What callsync produces for each call

For every uploaded recording, the callsync pipeline produces the following. All of it is sent to H-Connect in §3.

| Item | Source | Content |
|---|---|---|
| Owner | the phone's H-Connect sign-in (verified with `/api/auth/me`) | `hconnect_user_id`, username, email, display name. `null` for phones on old app versions. |
| Call details | phone call log | contact name, phone number, direction (incoming/outgoing), start time, duration |
| Transcript | AI4Bharat IndicConformer (on our GPU) | Marathi text |
| Sentiment | L3Cube MahaBERT (Marathi) | `positive\|neutral\|negative`, score −1…+1, share of the call that was negative, trend (`improved\|worsened\|steady`) |
| Summary | Claude Sonnet 5.5 | 1–3 English sentences |
| Contact mood | Claude | `satisfied, neutral, confused, worried, frustrated, angry, unclear` |
| Complaint | Claude | boolean |
| Escalation risk | Claude | `none, low, medium, high` (+ one-line reason) |
| Tasks (0–10) | Claude | title, description, priority, due date, Marathi evidence, confidence 0–1 |

**Many calls produce zero tasks** (small talk, test calls). That's correct and expected.

---

## 3. NEW: the endpoint H-Connect needs to add

### 3.1 The contract

```
PUT /api/bridge/calls/{external_ref}
Headers:
  X-Webhook-Secret: <secret shared with callsync>
  Content-Type: application/json
```

- **One request per call.** It carries the call and **all** of its tasks: no separate request per task, and none for the summary.
- **`external_ref`** is callsync's ID for the call, e.g. `CALL-1234`. It's unique and the same on every resend. It appears in both the URL and the body.
- **Auth:** reuse `WEBHOOK_SECRET`, the same secret as the existing `POST /api/bridge/tasks` used by ZanFlow, or create a separate one. Either works; tell us which.

### 3.2 Request body (complete example)

```json
{
  "external_system": "callsync",
  "external_ref": "CALL-1234",
  "owner": {
    "hconnect_user_id": 371,
    "username": "",
    "email": "aniruddha@example.com",
    "display_name": "Aniruddha"
  },
  "call": {
    "contact_name": "Deshmukh Constructions",
    "phone_number": "+919800000000",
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
  "sentiment": { "label": "neutral", "score": -0.139, "negative_share": 0.123, "trend": "improved" },
  "transcript": { "language": "mr", "text": "हॅलो साहेब ते काल जो माल आला त्यातल्या वीस बॅग ओल्या होत्या …", "truncated": false },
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

### 3.3 Field rules

| Field | Type | Rules |
|---|---|---|
| `external_system` | string | always `"callsync"` |
| `external_ref` | string ≤ 64 | `CALL-<n>`; matches the URL |
| `owner` | object \| null | `hconnect_user_id` is the `user.id` from `/api/auth/me`. **May be `null`** (phones on old app versions); then nobody is assigned. |
| `call.direction` | string \| null | `incoming`, `outgoing`, `missed` or null |
| `call.started_at`, `call.received_at` | ISO 8601 \| null | with time zone |
| `call.duration_sec` | number \| null | seconds |
| `summary` | string ≤ 1000 | English. May be `""` for calls with no speech. |
| `contact_mood` | enum | `satisfied, neutral, confused, worried, frustrated, angry, unclear` |
| `complaint` | bool | |
| `escalation_risk` | enum | `none, low, medium, high` |
| `mood_reason` | string ≤ 300 | |
| `sentiment` | object \| null | `null` if the sentiment step failed. `score` is −1…+1, `negative_share` 0…1, `trend` is `improved\|worsened\|steady\|null`. |
| `transcript.text` | string ≤ 20,000 | Marathi (Devanagari, UTF-8). `truncated: true` if cut. |
| `tasks` | array, 0–10 | **May be empty.** |
| `tasks[].external_ref` | string | `CALL-<n>-T<k>`, stable across resends |
| `tasks[].title` | string ≤ 120 | English, imperative |
| `tasks[].description` | string ≤ 1000 | may be `""` |
| `tasks[].priority` | enum | `LOW`, `MEDIUM`, `HIGH` (your existing values) |
| `tasks[].due_date` | `YYYY-MM-DD` \| null | |
| `tasks[].evidence` | string ≤ 300 | the Marathi words the task came from |
| `tasks[].confidence` | number 0…1 | the AI's certainty that the task is real |
| `tasks[].review_suggested` | bool | `true` when confidence < 0.6. **Please show these apart**, e.g. "AI suggestion · check before acting". |
| `generated_by` | object | informational |

**Don't reject unknown extra fields.** We may add some later, e.g. call category or speaker labels.

### 3.4 Required behaviour

1. **Upsert the call** on (`external_system`, `external_ref`). The first request creates it; repeats update it (summary, mood and so on). Suggested table:
   ```
   bridge_calls(id PK, external_system, external_ref, owner_user_id NULL, contact_name, phone_number,
                direction, started_at, duration_sec, summary, contact_mood, complaint, escalation_risk,
                mood_reason, sentiment_json, transcript_text, created_at, updated_at,
                UNIQUE(external_system, external_ref))
   ```
2. **Upsert each task** on its own `external_ref`, as `POST /api/bridge/tasks` already does:
   - **Assignee** = `owner.hconnect_user_id`. If it's `null`, or the user doesn't exist, leave the task unassigned on the staff board and return `unmapped_owner: true`.
   - **Assigned by** = `"Call assistant (AI)"`.
   - **`task_source`:** a value that says it came from a call. Your choice: a new `CALL`, or `INTERNAL` plus a marker. If you add a new value, make sure `/api/me/tasks` and the web board accept it.
   - **Status:** seed `TODO` **on creation only**. On updates never touch status, assignee or progress; people own those once the task exists.
   - On updates, refresh only `title`, `description`, `priority` and `due_date`, and only if the task is still `TODO` and unchanged by a person. Otherwise leave it.
   - **Link each task to its call** (`bridge_call_id`), so the task page can show the summary, mood and transcript.
3. **All or nothing:** the call and all its tasks in **one database transaction**.
4. **Idempotent:** the same request may arrive twice (we retry after timeouts and network errors). It must never create duplicate calls or tasks.
5. **Never delete** a task because it's missing from a later request.
6. The tasks then appear in the owner's **`GET /api/me/tasks`** automatically, because they're assigned to that user. That's how they reach the app's Tasks tab.

### 3.5 Response

`200 OK`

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

`created` is false on an update. We store `call_id` and the task IDs.

### 3.6 Errors and how callsync reacts

| Status | When | callsync does |
|---|---|---|
| `200` | stored | done |
| `401` / `403` | wrong or missing secret | pauses all pushes and retries later (10 s doubling, up to 5 min); nothing is lost |
| `400` / `404` | malformed request, unknown route | marks that call failed, stops retrying it |
| `413` | body too large | marks failed; tell us your limit (ours is ≤ ~25 KB) |
| `422` | validation failed; **name the field in `detail`** | retries up to 5 times with backoff, then marks failed |
| `429` / `5xx` / timeout | busy or down | pauses and retries later; nothing is lost |

The client timeout is 60 s, but answer well within that. We send one call at a time, in order.

### 3.7 Volume

- **Rate:** about one request per recorded call. With about 200 staff that's a few thousand a day, peaking at a few per second.
- **Size:** 2–25 KB each (the transcript is most of it).
- **Go-live backlog:** every call recorded before the endpoint goes live (three test calls today) is sent once, oldest first.

### 3.8 Try it yourself

```bash
curl -X PUT https://h-connect.harmonytech.in/api/bridge/calls/CALL-TEST-1 \
  -H "X-Webhook-Secret: $WEBHOOK_SECRET" -H "Content-Type: application/json" \
  -d @example.json            # the §3.2 body with "external_ref": "CALL-TEST-1"
# run it twice: the second answer must have "created": false and the same task_ids
```

---

## 4. Optional, recommended additions on H-Connect

Not needed for go-live. Each one makes the result better.

1. **Show the call in `/api/me/tasks`:** add a `source_call` object to tasks that came from a call, e.g. `{ "external_ref": "CALL-1234", "summary": "…", "contact_name": "…", "contact_mood": "frustrated", "complaint": true }`. The app can then show "From call with Deshmukh Constructions" and the summary on each task, with no extra request.
2. **Call view on the web:** a call panel (summary, mood, complaint, escalation, sentiment, transcript) on each task page and per user.
3. **Label AI tasks:** a small "AI · from call" badge, and a distinct look for `review_suggested: true`.
4. **Status updates back to us**, mirroring your ZanFlow callback: `POST {callsync}/integrations/hconnect/callback` with `{external_ref, task_id, event, status, progress_percent, actor_user_id}`. We'd use it to show task progress next to the recording. Tell us if you want this, and we'll provide the URL and a secret.
5. **Write access for the app** (later): letting the app change status or add a comment through a user-scoped endpoint, e.g. `PATCH /api/me/tasks/{id}`. Today the app can only read and sends people to the website.

---

## 5. Acceptance checklist (H-Connect side)

- [ ] `PUT /api/bridge/calls/{ref}` with the §3.2 body returns 200 with `call_id` and two `task_id`s.
- [ ] Sending the same body again returns 200, `created: false`, the **same** IDs, and no duplicates.
- [ ] Both tasks are assigned to user `owner.hconnect_user_id`, assigned by "Call assistant (AI)", status `TODO`, and visible in that user's `GET /api/me/tasks`.
- [ ] A body with `"tasks": []` stores the call with no tasks.
- [ ] A body with `"owner": null` stores everything unassigned and returns `unmapped_owner: true`.
- [ ] A body with `"sentiment": null` is accepted.
- [ ] Marathi text in `transcript.text` and `evidence` is stored and shown correctly (UTF-8).
- [ ] A wrong or missing `X-Webhook-Secret` returns 401.
- [ ] A missing required field returns 422 with the field named.
- [ ] If a person moves a task to `IN_PROGRESS` and the same call is sent again, the status stays `IN_PROGRESS`.
- [ ] A task removed from a later request is **not** deleted.

---

## 6. What to send back to the callsync team

1. **Base URL** for the endpoint (production; a test instance as well, if you have one).
2. **The secret** for `X-Webhook-Secret`, sent privately, not in chat or email bodies.
3. **Your choices:** the `task_source` value, the label for AI and low-confidence tasks, and the body size limit.
4. **Which optional items from §4** you'll build, and when.

On our side the integration is already built and tested against a stand-in. It switches on when the URL and secret are added to our server's configuration. Any calls queued by then are sent automatically.
