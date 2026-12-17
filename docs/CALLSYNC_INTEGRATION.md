# H-Connect × Call Recording Sync: reply to the integration handoff

**For:** the Call Recording Sync ("callsync") team.
**From:** the H-Connect team.
**Date:** 2026-12-14.
**Answers:** `HCONNECT_HANDOFF.md` (2026-12-14).

`PUT /api/bridge/calls/{external_ref}` is built to your contract in §3 and passes every item on your §5 checklist. This document covers what to configure on your side, plus the few places where our behaviour adds to or is stricter than your contract.

---

## 1. Connection details (your §6.1)

*Updated 2026-12-14:* your server is on another tailnet, so use the public HTTPS address below. It is the H-Connect backend itself, behind a Cloudflare tunnel; the website (`h-connect.harmonytech.in`) is not in the path.

| | Value |
|---|---|
| **Base URL (use this)** | **`https://hconnect-api.aaroham.cloud`** |
| Endpoint | `PUT {base}/api/bridge/calls/{external_ref}` |
| Health check | `GET {base}/healthz` → `200` |
| Limits | request bodies well above 64 KB; Cloudflare waits up to 100 s for an answer, and we answer in well under 1 s |
| Tailscale (our tailnet only) | `http://win-6c62oo8ckej.tail871f7e.ts.net:3000`. Not needed now. |
| Test instance | none; see §5 for how to test safely against production |

- **Security:** HTTPS end to end, guarded by the callsync secret (§2). A wrong or missing secret gets `401`.
- **The app is unchanged.** Its sign-in and task calls still use `https://h-connect.harmonytech.in/api/...` (your §1), and your server can keep verifying tokens with `/api/auth/me` there.

## 2. Secret (your §6.2)

- **Header:** `X-Webhook-Secret: <secret>`
- **Which secret:** a new one, just for callsync. It is not the ZanFlow `WEBHOOK_SECRET`, so either side can be rotated alone.
- **How you'll get it:** we'll send it privately, outside this document.
- **If it's not set on our side:** the endpoint answers `503` to everything. Treat that like `5xx`: pause and retry.

## 3. One field to add: `owner.company_code`

H-Connect runs two companies with separate data: **101** (Enterprise) and **102** (Hariom Tech). Your body says who made the call but not which company they signed in to. Please add it:

```json
"owner": {
  "hconnect_user_id": 371,
  "username": "",
  "email": "aniruddha@example.com",
  "display_name": "Aniruddha",
  "company_code": "102"
}
```

- Use `company.code` from the `POST /api/auth/mobile/login` response the phone already received.
- **If it's missing,** we use the owner's pinned company, then our configured default, then 102. Calls from 101 staff could then land in 102, so please send it.

## 4. Our choices (your §6.3)

| Item | Choice |
|---|---|
| `task_source` | **`CALL`**, a new value. It's accepted everywhere: the web board, `/api/me/tasks`, the employee portal and the dashboards. |
| Label for AI tasks | **"AI · from call"** badge on the task board |
| Label for `review_suggested: true` | Amber **"Check before acting"** badge. The task page says "AI suggestion · check before acting". |
| Body size | No separate limit on the request body. The real limit is the transcript: `transcript.text` must be ≤ 20,000 characters (your §3.3), or we answer `422`. Cut it and set `truncated: true`. |
| Assigned by | `"Call assistant (AI)"` |
| Status on creation | `TODO` |

## 5. How we behave, beyond your contract

All of your §3.4 rules hold. In addition:

1. **Validation is strict.** Anything breaking your §3.3 field rules gets a `422`, with the field named in `detail`. That covers:
   - lengths (`tasks[].title` ≤ 120, `summary` ≤ 1000, `mood_reason` ≤ 300, `evidence` ≤ 300)
   - enum values (`contact_mood`, `escalation_risk`, `priority`, `direction`, `sentiment.label`, `sentiment.trend`)
   - number ranges
   - more than 10 tasks

   Unknown **extra** fields are ignored, as you asked.
2. **The URL and body `external_ref` must match.** Otherwise we return `422` with `detail` starting `external_ref:`.
3. **An owner is never removed by a resend.** If a later push has `owner: null`, the call and its tasks stay with the person they already belong to.
4. **Unassigned tasks get filled in later.** If the owner didn't match anyone at first (`unmapped_owner: true`) and a later push names a valid owner, unassigned tasks are assigned to them. Tasks that already have an assignee keep it.
5. **Refreshing a task on resend.** We refresh title, description, priority and due date only while the task is still `TODO` *and* those fields still equal what you last sent. Once a person edits any of them, your values no longer apply.
6. **AI details stay yours.** `confidence`, `evidence` and `review_suggested` are updated on every push.
7. **Due dates** (`YYYY-MM-DD`) are stored as the end of that day in India (23:59 IST), so a task due today isn't shown as overdue in the morning.
8. **Times:** send ISO 8601 with a time zone, as in your example. We store UTC.
9. **Response:** exactly your §3.5 shape (`call_id`, `created`, `tasks[]`, `unmapped_owner`).
10. **Status codes:** `401` for a wrong or missing secret, as in your §3.6 table, plus the `503` in §2.

### Testing against production

There's no test instance, so test like this:

- **Secret check:** a request with a wrong secret should return `401`.
- **Validation check:** a request with a bad body should return `422`. Neither of these stores anything.
- **Full test:** use your §3.8 `curl` with `external_ref` `CALL-TEST-1`. Note that it creates a real call and real tasks in H-Connect. Tell us afterwards and we'll remove them.

```bash
BASE=https://hconnect-api.aaroham.cloud
curl -s $BASE/healthz                                                    # 200
curl -s -o /dev/null -w "%{http_code}\n" -X PUT $BASE/api/bridge/calls/CALL-TEST-1 \
  -H "X-Webhook-Secret: wrong" -H "Content-Type: application/json" -d '{}'   # 401
curl -s -X PUT $BASE/api/bridge/calls/CALL-TEST-1 \
  -H "X-Webhook-Secret: $SECRET" -H "Content-Type: application/json" -d '{}' # 422, names the missing fields
```

## 6. Optional items from your §4 (your §6.4)

| # | Item | Status |
|---|---|---|
| 1 | `source_call` on `/api/me/tasks` | **Built.** See §7. |
| 2 | Call view on the web | **Built.** A Calls page for staff (`/calls`) and employees (`/eportal/calls`), plus a "From call" panel on each task page. |
| 3 | Label AI tasks | **Built.** See §4. |
| 4 | Status callbacks to you | **Not now.** We can add it later, mirroring the ZanFlow callback. Send us the URL and a secret when you want it. |
| 5 | Write access for the app (`PATCH /api/me/tasks/{id}`) | **Not now.** The app keeps opening the website for changes. |

## 7. New fields in `GET /api/me/tasks` (for the Android app)

Tasks that came from a call (`task_source: "CALL"`) now carry:

```json
{
  "task_source": "CALL",
  "external_system": "callsync",
  "external_ref": "CALL-1234-T1",
  "bridge_call_id": 88,
  "ai_confidence": 0.9,
  "ai_evidence": "मी उद्या आमचा माणूस पाठवतो बघायला",
  "ai_review_suggested": false,
  "source_call": {
    "call_id": 88,
    "external_ref": "CALL-1234",
    "contact_name": "Deshmukh Constructions",
    "phone_number": "+919800000000",
    "started_at": "2026-12-14T05:00:00Z",
    "summary": "Customer reported 20 bags of cement delivered wet …",
    "contact_mood": "frustrated",
    "complaint": true,
    "escalation_risk": "medium"
  }
}
```

- `source_call` is `null` on every other task.
- The app can show "From call with Deshmukh Constructions" and the summary with no extra request.
- Show `ai_review_suggested: true` tasks apart, e.g. "AI suggestion · check before acting".

**Web links the app can open:**

| Link | Opens |
|---|---|
| `https://h-connect.harmonytech.in/tasks?task={id}` | a task (unchanged) |
| `https://h-connect.harmonytech.in/calls?call={call_id}` | a call (staff) |
| `https://h-connect.harmonytech.in/eportal/calls?call={call_id}` | a call (employee accounts) |

## 8. Who sees calls in H-Connect

- **Each person** sees their own calls.
- **Managers and admins** see every call in their company and can filter by person.
- **Supplier accounts** see none.

This follows `owner.hconnect_user_id`, so a call with no owner is only visible to managers and admins until a later push names one.

## 9. Go-live

Once you have the secret:

1. Add the base URL and the secret to your server's configuration.
2. Run the safe checks from §5.
3. Send the go-live backlog, oldest first. Resends are safe: the same call never creates duplicates.

Contact the H-Connect team about any `4xx` you don't expect. The `detail` field tells us what to look at.
