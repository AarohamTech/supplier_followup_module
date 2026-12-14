# My Tasks API (for other apps)

Lets another app show a user **their own** H-Connect tasks. The app signs the
user in with their H-Connect login and then asks for "my tasks". H-Connect
works out who the user is from the login token, so the app can never get
another user's tasks.

## Host

Production: `https://h-connect.harmonytech.in`

All endpoints are under `/api`. Requests and responses are JSON.

---

## 1. Log in

Same login as the Android app. Full details: [MOBILE_AUTH_API.md](MOBILE_AUTH_API.md).

    POST /api/auth/mobile/login

    { "email": "user@company.com", "password": "..." }

or, for internal employees:

    { "username": "DESK1", "password": "..." }

Optional: `"company": "102"` (staff only; defaults to 102).

Response `200` includes `access_token` (valid **7 days**) and the `user`.
Wrong username or password: `401`.

Use `POST /api/auth/login` instead if you want the normal 8-hour web token.

---

## 2. Get my tasks

    GET /api/me/tasks
    Authorization: Bearer <access_token>

There is **no** user id or email parameter. The user always comes from the
token. Any extra parameters like `user_id` are ignored.

### Which tasks are returned

The tasks this user is **involved in**:

- assigned to them, or
- created by them, or assigned by them, or
- they are a watcher on.

**Open tasks only.** Completed (`DONE`) tasks are included only for admin
accounts, the same rule as the H-Connect Tasks page. The list is sorted by due
date, and tasks with no due date come last.

### Optional query parameters

| Param     | Example        | Meaning |
|-----------|----------------|---------|
| `status`  | `IN_PROGRESS`  | Only tasks with this status (not case-sensitive). |
| `overdue` | `true`         | Only open tasks whose due date has passed. |
| `limit`   | `50`           | Max number of tasks, 1 to 1000. Default 200. |

Example: `GET /api/me/tasks?status=TODO&limit=50`

### Response `200`

A JSON list. Example with one task:

    [
      {
        "id": 128,
        "title": "Follow-up: dispatch date for PO 2627-006221",
        "description": "Supplier promised dispatch this week",
        "status": "IN_PROGRESS",
        "priority": "HIGH",
        "signal": "RED",
        "task_source": "SUPPLIER",
        "supplier_name": "Sew-Eurodrive India Pvt. Ltd. Pune",
        "supplier_po_no": "2627-006221",
        "material_name": "GEAR MOTOR",
        "assigned_to": "Vijay B Parit",
        "assigned_to_user_id": 17,
        "assigned_by": "Admin",
        "watchers": [4],
        "progress_percent": 30,
        "due_date": "2026-12-15T00:00:00",
        "reminder_at": null,
        "escalation_level": 0
      }
    ]

The response has the same fields as the H-Connect Tasks page, and a few more
not shown above. Useful values:

- `status`: board column, for example `TODO`, `IN_PROGRESS`, `DONE` (admins can add columns).
- `priority`: `LOW`, `MEDIUM`, `HIGH`.
- `signal`: `GREEN`, `YELLOW`, `RED`, `BLACK` (BLACK = critical).
- `task_source`: `SUPPLIER`, `CUSTOMER`, `INTERNAL`, `ESCALATION`, `CALL`.
- `CALL` tasks were found by AI in a recorded phone call (Call Recording Sync,
  `PUT /api/bridge/calls/{external_ref}`). They also carry:
  - `source_call`: `{call_id, external_ref, contact_name, phone_number, started_at,
    summary, contact_mood, complaint, escalation_risk}`, the call they came from
    (`null` on every other task);
  - `ai_confidence` (0–1), `ai_evidence` (the Marathi words the task came from) and
    `ai_review_suggested` (`true` when the AI was unsure: show it as
    "AI suggestion · check before acting").
- Dates are UTC, without a time-zone suffix.

### Errors

| Code | When |
|------|------|
| `401` | No token, a bad token, an expired token, or the user was deactivated. Log in again. |
| `403` | The login is a **supplier** account. Supplier tasks are only in the supplier portal. |
| `422` | Bad query parameter, for example `limit=5000`. |

---

## Notes for the other app

- **Store the token securely** and send it on every call. Never put it in a URL.
- **Don't** cache one user's task list and show it to another user on the same device.
- If the app runs **in a browser** and calls H-Connect directly, its web
  address must be added to H-Connect's allowed origins (`CORS_ORIGINS`). Ask
  the H-Connect team. Server-to-server and mobile apps don't need this.
- This API is **read-only**. Changing tasks from the other app is not
  supported yet.
