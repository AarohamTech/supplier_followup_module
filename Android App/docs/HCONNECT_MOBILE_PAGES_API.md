# H-Connect mobile API for the app's four pages

**From:** the callsync team (Android app "Call Recording Sync", now the H-Connect mobile app).
**For:** the H-Connect backend team.
**Status:** the app (version 1.6.0) already calls every endpoint below. Each page shows "Coming from
H-Connect" until its endpoint exists, so you can ship them one at a time in any order.

## 1. The app now has four pages

| Page | Data today | What we need from you |
|---|---|---|
| **PO Approvals** | none | sections 3 + 4 |
| **Commitments** (supplier date changes) | none | section 5 |
| **Tasks** | `GET /api/me/tasks` (live, thank you) | section 6: three small additions |
| **Calls** | our bridge already sends you every call (`PUT /api/bridge/calls/{ref}`) | section 7: give the calls back to the app |

The design is in `Design_imgs.pdf` (14 screens, light and dark). Each field below maps to
something visible there.

## 2. One API per page, not one big API

We ask for **one small resource per page plus one summary**, not a single combined endpoint:

- Each page loads on its own when opened. A combined call would make every page wait for the slowest
  (PO detail with all its items) and would send the whole bundle on every refresh.
- The pages change at different speeds and have different permissions. Separate endpoints can be
  cached, paged and secured on their own, and a failure in one page doesn't blank the others.
- The **summary** (section 3) is the only thing the app needs on every screen: the red counts on the
  bottom bar and the header numbers. It's one tiny request, and the app's background notifications
  use it too, so the app never downloads full lists just to show a badge.

In total: 1 summary + 4 list/detail resources + a handful of actions.

## 3. Common rules (same as the existing mobile API)

- Base: `https://h-connect.harmonytech.in/api`. Auth: `Authorization: Bearer <mobile token>`.
- **The user always comes from the token.** No user id in any request. Return only what this user
  may see or act on, for the company in the token.
- JSON. Dates: `YYYY-MM-DD`. Timestamps: UTC, `YYYY-MM-DDTHH:MM:SS` (as you already do). Money: a
  plain number in rupees (`486200`, not `"₹4,86,200"`); the app formats it.
- Errors, and what the app does with them:

| Status | When | App |
|---|---|---|
| 401 | token missing, expired or user deactivated | signs the user out |
| 403 `{"detail": "..."}` | signed in but not allowed (e.g. not an approver) | shows `detail` |
| 404 `{"detail": "Not Found"}` | **route not built yet** (FastAPI's default) | shows "Coming from H-Connect" |
| 404 `{"detail": "PO not found"}` | the item doesn't exist / isn't visible | shows `detail` |
| 409 `{"detail": "..."}` | already decided by someone else | shows `detail`, reloads |
| 422 | invalid input | shows `detail` |

Please keep the plain `"Not Found"` text only for unknown routes. Use your own wording for
"item not found", so the app can tell them apart.

### `GET /me/summary`

Called on every app start, every 5 minutes, after any action, and every 30 minutes in the
background for notifications. Keep it fast.

```json
{
  "po_approvals": { "pending": 6, "urgent": 2, "over_budget": 1, "pending_value": 1840000,
                    "oldest_wait_days": 4, "newest_id": 187 },
  "commitments":  { "to_review": 3, "slipped": 2, "on_time_pct": 86, "newest_id": 55 },
  "tasks":        { "open": 7, "todo": 5, "in_progress": 2, "overdue": 1, "due_today": 3 }
}
```

- `newest_id`: the highest PO / commitment id waiting on this user. The app notifies when it grows
  ("New PO to approve", "Supplier changed a date"). Ids must only ever increase.
- `on_time_pct`: share of this user's supplier deliveries on time (your definition, e.g. last 90 days).
- Any block can be omitted; the app then counts from the lists.

## 4. PO Approvals

### `GET /me/po-approvals?status=pending|urgent|over_budget|approved&limit=100`

POs where **this user is the next approver** (`pending` / `urgent` / `over_budget`), or that this user
approved recently (`approved`, e.g. last 30 days). Oldest wait first.

```json
[
  {
    "id": 187,
    "po_number": "PO-2412-0187",
    "supplier_name": "Shree Steel Traders",
    "raised_by": "Pramod K.",
    "raised_at": "2026-12-13T05:12:00",
    "value_incl_gst": 486200,
    "item_count": 12,
    "need_by": "2026-12-22",
    "waiting_since": "2026-12-13T05:12:00",
    "flags": ["urgent"],
    "status": "pending",
    "can_act": true
  }
]
```

- `flags`: any of `urgent`, `over_budget` (your rules: e.g. marked urgent by the buyer; value above
  the budget left).
- `status`: `pending`, `approved`, `rejected`.
- `can_act`: false hides Approve / Reject (e.g. view-only role).

### `GET /me/po-approvals/{id}`

The list fields, plus:

```json
{
  "basic_value": 412034, "gst_value": 74166, "gst_rate": 18, "budget_left": 120000,
  "payment_terms": "45 days credit", "deliver_to": "Shiroli plant",
  "supplier_phone": "+919800000001", "buyer_name": "Pramod K.", "buyer_phone": "+919800000002",
  "supplier_on_time_pct": 72, "supplier_on_time_basis": "last 10 POs",
  "items": [
    { "description": "EN31 round bar Ø40", "qty": 850, "unit": "kg", "rate": 92.50, "last_rate": 89.00, "amount": 78625 }
  ],
  "approval_trail": [
    { "step": "Purchase head", "approver": "R. Kulkarni", "status": "approved", "at": "2026-12-14T03:00:00", "comment": "Rates checked" },
    { "step": "Final approval", "approver": "System Admin", "status": "pending", "at": null, "comment": null }
  ]
}
```

- `last_rate`: this item's rate on the previous PO to the same supplier (the app shows "last ₹89.00"
  or "same as last"). `null` if none.
- `budget_left` can be negative (shown in red). Phones are used for "Call supplier" / "Ask buyer".

### `POST /me/po-approvals/{id}/approve` `{"comment": "optional"}`
### `POST /me/po-approvals/{id}/reject` `{"reason": "required, shown to the buyer"}`

- 200 with the updated PO (list shape). 409 if it was already decided, 403 if this user isn't the
  current approver, 422 if `reason` is empty.
- Record it in the approval trail and notify the buyer, exactly as an approval on the website.

## 5. Commitments (supplier date changes)

A **commitment** = a new delivery date a supplier gave for a PO line, picked up from a call (our
bridge), an email or WhatsApp. It waits for the user to accept, reject or propose another date.

### `GET /me/commitments?status=to_review|slipped|pulled_in|accepted&limit=100`

`slipped` = later than the PO date, `pulled_in` = earlier. Newest first.

```json
[
  {
    "id": 55,
    "supplier_name": "Shree Steel Traders",
    "po_number": "PO-2412-0164",
    "item": "EN31 round bar Ø40",
    "original_date": "2026-12-18",
    "new_date": "2026-12-26",
    "days_change": 8,
    "source": "call",
    "said_by": "Prithviraj S.",
    "said_at": "2026-12-14T08:30:00",
    "quote": "Mill dispatch is delayed, material reaches us on the 23rd.",
    "call_id": 3,
    "impact": "Holds job JC-4471, due 24 Dec",
    "status": "to_review"
  }
]
```

- `source`: `call`, `email`, `whatsapp`, `manual`. `call_id`: your call id when it came from a call.
- `impact`: one line on what this delays (a job card, a customer order); `null` if nothing.
- `status`: `to_review`, `accepted`, `rejected`, `countered`.

### `POST /me/commitments/{id}/accept` `{}`
### `POST /me/commitments/{id}/reject` `{"reason": "required"}`
### `POST /me/commitments/{id}/counter` `{"new_date": "2026-12-24", "note": "optional"}`

200 with the updated commitment. Accept should update the PO line's expected date, as on the website.

> **From calls:** our analysis can also send you a `date_change` it heard in a call (supplier, PO,
> old and new date, quote). Tell us if you want that in the bridge request, and we'll add it as an
> optional field. That's how "Said on a call" commitments would be created.

## 6. Tasks: three additions to the existing API

1. **`GET /me/tasks?scope=mine|team|done`.** `mine` = today's behaviour (default). `team` = open tasks
   of people who report to this user (or the same team: your rule). `done` = tasks this user
   completed in the last 30 days (for everyone, not only admins).
2. **`PATCH /me/tasks/{id}` `{"status": "DONE"}`.** The tick circle. Also `"TODO"` to reopen.
   200 with the task. Allowed for the assignee (and whoever may change it on the website).
3. **`POST /me/tasks`** `{"title", "due_date"?, "po_number"?, "source_call_id"?}`. The red **+**, and
   "+ Add" on a call. Assign to the caller. 201 with the task.

Until these exist, the app opens the task on the website instead.

## 7. Calls

You already receive every call through `PUT /api/bridge/calls/{external_ref}`. The app needs them back.

### `GET /me/calls?limit=200`

Calls whose owner is this user, newest first.

```json
[
  {
    "call_id": 3,
    "external_ref": "CALL-3",
    "contact_name": "Prithviraj Shahapure",
    "phone_number": "+918055617674",
    "supplier_name": "Shree Steel Traders",
    "direction": "outgoing",
    "started_at": "2026-12-13T12:49:25",
    "duration_sec": 30,
    "po_number": "PO-2412-0164",
    "summary": "Mill dispatch is delayed. ...",
    "task_count": 2,
    "date_change": { "commitment_id": 55, "from": "2026-12-18", "to": "2026-12-26", "days": 8, "status": "to_review" }
  }
]
```

- **`external_ref` must be returned unchanged.** It's how the phone matches its own recordings.
- `supplier_name`: if you can match the phone number to a supplier contact; else `null`.
- `po_number`: the PO this call is linked to (by a person, or by your own matching); else `null`.
- `date_change`: a commitment created from this call, if any.

### `GET /me/calls/{call_id}`

The list fields, plus:

```json
{
  "summary_points": ["Mill dispatch is delayed. Material reaches Shree Steel on 23 Dec.", "..."],
  "contact_mood": "neutral", "complaint": false, "escalation_risk": "none",
  "transcript": { "text": "...", "turns": [ { "speaker": "A", "role": "contact", "start": 2.3, "end": 11.7, "text": "..." } ] },
  "tasks": [ /* the call's tasks, same objects as /me/tasks */ ]
}
```

- `summary_points`: optional; if absent the app splits `summary` into sentences.
- `transcript.turns`: exactly what our bridge sends you (see `HCONNECT_SPEAKER_TURNS.md`).

### `POST /me/calls/{call_id}/link-po` `{"po_number": "PO-2412-0164"}`

The "Link to a PO" button. 200 with the call; 404 `{"detail": "PO not found"}` for an unknown PO.

**Audio:** you don't need to store or serve recordings. The app plays them from our server, only
for the user who made the call.

## 8. Company switching

The app's Profile page switches company with your existing `POST /api/auth/switch-company`. Every
endpoint above should then answer for the new company.

## 9. Please reply with

1. Which sections you'll build, in what order, and rough dates.
2. Your rules for: `urgent` / `over_budget` flags, `on_time_pct`, `team` tasks, and how long `approved`
   and `done` look back.
3. Whether you want `date_change` from our call analysis in the bridge request (end of section 5).
4. A test account with some pending POs and commitments, so we can try the app against your server
   before it goes to users.
