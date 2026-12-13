# Mobile (Android) Auth API

Sign-in for the H-Connect Android app. The app logs in once with a username (or
email) and password and gets a bearer token that stays valid for **7 days**.
The web app's token lasts 8 hours; this endpoint exists so phone users are not
signed out every working day.

There are no cookies. The app stores the token and sends it in the
`Authorization` header on every request. Every existing H-Connect API accepts it.

## Host

Production: `https://h-connect.harmonytech.in`

All endpoints are under `/api`, so a full URL is `{host}/api/...`.
Requests and responses are JSON (`Content-Type: application/json`).

---

## 1. Log in

    POST /api/auth/mobile/login

No auth header. Body:

    {
      "username": "DESK1",
      "password": "your-password",
      "company": "102"
    }

| Field      | Required | Notes |
|------------|----------|-------|
| `username` | one of `username` / `email` | Internal employees log in by username. |
| `email`    | one of `username` / `email` | Staff and supplier accounts log in by email. |
| `password` | yes      | |
| `company`  | no       | Company code, e.g. `"102"` or `"101"`. Defaults to `102`. Only staff can choose; supplier and employee accounts are pinned to their own company and this field is ignored for them. Use `GET /api/auth/companies` to list codes. |

Response `200`:

    {
      "access_token": "eyJhbGciOiJIUzI1NiIs...",
      "token_type": "bearer",
      "expires_in": 604800,
      "user": {
        "id": 42,
        "email": "desk1@employee.local",
        "username": "DESK1",
        "full_name": "Desk One",
        "role": "employee",
        "is_active": true,
        "supplier_id": null,
        "emp_code": "E1",
        "must_change_password": false,
        "can_manage_supplier_assignments": true,
        "can_manage_email_master": true,
        "supplier_name": null
      },
      "company": {
        "code": "102",
        "display_name": "Hariom Tech",
        "theme": "...",
        "brand_name": "...",
        "logo_url": null
      }
    }

- `expires_in` is in seconds (604800 = 7 days). Store the token and the time it
  expires; log in again before or when it runs out.
- `user.role` tells the app which part of the API this user can use: see
  [Which APIs a user can call](#which-apis-a-user-can-call).
- `user.must_change_password: true` means the account has a temporary password
  (first login of a supplier, for example). Send the user to a change-password
  screen and call `POST /api/auth/change-password` before anything else.
- `company` can be `null` for accounts without a company.

Errors:

| Status | Body | Meaning |
|--------|------|---------|
| 401 | `{"detail": "Invalid credentials"}` | Unknown account, wrong password, or the account is deactivated. The API does not say which. |
| 422 | validation error | Missing password, or neither `username` nor `email` given, or `email` is not a valid address. |

## 2. Use the token

Send it on every request:

    Authorization: Bearer <access_token>

If a request returns **401**, the token has expired or the account was
deactivated: clear the stored token and show the login screen.

| Status | Body | Meaning |
|--------|------|---------|
| 401 | `{"detail": "Not authenticated"}` | Token missing, malformed or expired. |
| 401 | `{"detail": "User not found or deactivated"}` | The account was removed or deactivated after login. This takes effect at once, even inside the 7 days. |
| 403 | `{"detail": "..."}` | Signed in, but this account type may not call this endpoint. |

## 3. Other auth endpoints the app will need

All need the bearer token except `companies`.

### Current user

    GET /api/auth/me

Returns the same `user` object as login. Use it on app start to check that a
stored token still works.

### Change own password

    POST /api/auth/change-password

    { "current_password": "old-password", "new_password": "new-password" }

- `new_password`: 8 to 128 characters.
- `200 {"ok": true}`; `400 {"detail": "Current password is incorrect"}`.
- Clears `must_change_password`.
- The current token keeps working after the change (see Limits).

### List companies

    GET /api/auth/companies

No auth. Returns a list of `company` objects (same shape as in the login
response). Use it to fill a company picker on the login screen for staff.

### Switch company (staff and employees only)

    POST /api/auth/switch-company

    { "company": "101" }

Returns a **new** token in the same shape as login. Replace the stored token
with it. A token from mobile login stays a 7-day token after switching.

| Status | Meaning |
|--------|---------|
| 400 | Unknown or inactive company code. |
| 403 | Supplier accounts cannot switch company. |

## Which APIs a user can call

The token works on every endpoint the same account can use on the web.
What that is depends on `user.role`:

| `role` | Account | API area |
|--------|---------|----------|
| `supplier` | Supplier portal | `/api/portal/...` — see [SUPPLIER_PORTAL_API.md](SUPPLIER_PORTAL_API.md) |
| `employee` | Internal employee (logs in by username) | `/api/eportal/...` |
| `admin`, `manager`, `user`, `viewer` | Staff | `/api/procurement/...`, `/api/communication-hub/...`, etc. |

Calling another area returns 403.

## Limits

- A token cannot be revoked before it expires. Logging out in the app should
  just delete the stored token. Changing the password does **not** end other
  sessions.
- Deactivating the account in H-Connect blocks the token immediately.
- The lifetime is a server setting (`MOBILE_TOKEN_EXPIRE_DAYS`, default 7). Read
  `expires_in` rather than hard-coding 7 days.

## Example (curl)

    curl -X POST https://h-connect.harmonytech.in/api/auth/mobile/login \
      -H "Content-Type: application/json" \
      -d '{"username": "DESK1", "password": "your-password"}'

    curl https://h-connect.harmonytech.in/api/auth/me \
      -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIs..."
