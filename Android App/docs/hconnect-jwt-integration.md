# Call Recording Sync: JWT authentication with H-Connect

**What we need from the H-Connect team so the Android app can log in with H-Connect accounts.**

## Background

Call Recording Sync is an Android app that uploads call recordings to a server automatically after each call. It runs in the background for weeks without anyone opening it. Today it uses one shared token that is typed in by hand. We want to replace that with a per-user login through H-Connect, using JWT.

How the app will work:

1. The user signs in once with their H-Connect credentials.
2. The app stores the tokens in encrypted storage on the phone.
3. Every upload sends `Authorization: Bearer <access token>`.
4. When the access token expires, the app refreshes it in the background with no user action.
5. The user is asked to sign in again only if the refresh fails (for example, the account is disabled).

## What the app already does (provisional)

The app's login page already sends:

```
POST <sign-in URL>
Content-Type: application/json

{"username": "...", "password": "...", "device_id": "...", "device_model": "...", "app_version": "1.2.0"}
```

It accepts any `2xx` JSON reply that contains a token named `access_token`, `accessToken`, `token`, `jwt` or `id_token`, either at the top level or inside `data`, `result` or `payload`. It also reads `refresh_token`, `expires_in` and a `user` object (`name`, `id`) when present. For an error reply, it shows the `message` field to the user.

The sign-in URL is built into the app (`HCONNECT_LOGIN_URL` in `app/build.gradle.kts`) and can also be changed on the login page.

## Questions for H-Connect

### 1. Login API
- [ ] Endpoint URL and method (e.g. `POST /api/auth/login`)
- [ ] How do users sign in: username + password, employee ID, phone number + OTP, or SSO (OAuth2 / OpenID Connect)?
- [ ] Request format: JSON or form, with exact field names
- [ ] A sample success response. We expect: `access_token`, `refresh_token`, `expires_in`, `token_type`, plus the user's ID, name and employee code if available
- [ ] Is there an OTP or MFA step? If yes, its endpoint and flow

### 2. Tokens
- [ ] Access token lifetime (e.g. 15 min / 1 h)
- [ ] Refresh token lifetime. **Important:** the app uploads unattended, so if the refresh token expires, uploads stop until the user signs in again. We'd like at least 30–90 days, or a sliding expiry that renews on each use.
- [ ] Header format: `Authorization: Bearer <token>`, or something else?
- [ ] Claims in the JWT (`sub`, employee ID, roles, `iss`, `aud`, `exp`), with a decoded sample token
- [ ] Signing algorithm (HS256 / RS256). Only needed if another server must verify the token (see 5)

### 3. Refresh and logout
- [ ] Refresh endpoint, request and response (is the refresh token sent in the body or a header?)
- [ ] Does each refresh return a **new** refresh token (rotation)? Does the old one stop working immediately?
- [ ] Logout / revoke endpoint, if any
- [ ] Can an admin disable a user or device so the app stops uploading?

### 4. Errors
- [ ] Status codes and JSON error format for: wrong credentials, locked or disabled account, expired access token, expired or revoked refresh token, rate limit
- [ ] We need to tell "access token expired, so refresh" apart from "session is over, so sign in again". A distinct error code in the body is ideal.

### 5. Where recordings go
- [ ] **Option A: H-Connect receives the recordings.** We need:
  - the upload endpoint
  - the field names
  - the maximum file size
  - how H-Connect handles a repeated upload of the same file

  **Upload format.** Each upload is one `multipart/form-data` request with two files: part `file` (the recording) and part `metadata` (a JSON file with the call details, including `client_ref` and the recording's `sha256`). The full key list is in the project README under "Server contract".

  **Required: a receipt.** The app deletes the recording from the phone once the server confirms it, so a bare `200` is not enough. H-Connect should:
  - reply with an error such as `422` if the received recording's SHA-256 doesn't match `sha256` in the metadata file
  - after storing both files, reply `200` with JSON `{"status": "ok", "size": <recording bytes stored>, "sha256": "<hex of stored recording>", "metadata_sha256": "<hex of stored metadata file>"}`
  - for a repeat of the same upload (same `client_ref`), reply `{"status": "duplicate", ...}` with the same receipt

  Without a matching receipt, the app keeps the file on the phone and retries.
- [ ] **Option B: recordings stay on our upload server, which checks H-Connect tokens.** We need:
  - the public key or JWKS URL (for RS256), or the shared secret (for HS256)
  - the expected `iss` and `aud` values
- [ ] Metadata H-Connect wants with each recording: we can send phone number, contact name, call direction, duration, start time, device and app version

### 6. User and device
- [ ] A user profile endpoint (e.g. `GET /api/me`), so the app can show who is signed in
- [ ] Should the app register the device at login (device ID, model, app version)? Is there a limit on devices per user?

### 7. Environments and access
- [ ] Base URLs for test/staging and production
- [ ] HTTPS certificate: from a public CA, or self-signed/internal? If internal, please send the CA certificate.
- [ ] Two or three test accounts, including one disabled account
- [ ] API documentation (OpenAPI/Swagger or a Postman collection)
- [ ] Rate limits on login and refresh

### 8. Tasks from calls, on the H-Connect dashboard

**Decided:** recordings stay on our upload server (option B in section 5). Every call is transcribed automatically on our server, and an AI reads the transcript and creates follow-up tasks. Each task should appear on the H-Connect dashboard of **the user whose phone recorded the call**:
- in English
- straight away, with no approval step
- clearly marked as created from a call, with a link back to the transcript

We plan to use the existing bridge that ZanFlow already uses: `POST /api/bridge/tasks` with `X-Webhook-Secret` (contract in ZanFlow's `docs/FOLLOWUP_BRIDGE.md`). For example:

```json
{
  "external_system": "callsync",
  "external_ref": "CALL-1234-T1",
  "external_url": "https://<our server>/calls/1234",
  "title": "Send revised quotation for 6205 bearings to Shahapure",
  "description": "From a call on 11 Dec, 10:42 (outgoing, 3 min) with Prithviraj Shahapure. Promised by Friday.",
  "priority": "MEDIUM",
  "status": "TODO",
  "due_date": "2026-12-12",
  "assignee": { "followup_user_id": 5 },
  "assigned_by": "Call assistant (AI)"
}
```

- [ ] Base URL of the bridge, and a secret for us (our own, or the existing `WEBHOOK_SECRET`)
- [ ] Is `external_system: "callsync"` accepted, or does the bridge only accept known systems such as `zanflow`? Can the dashboard show the source, e.g. a "From call (AI)" label?
- [ ] Is the user ID inside the login token (or returned by `/api/me`) the same ID the bridge expects as `assignee.followup_user_id`? If not, how do we map one to the other?
- [ ] Tasks are created in English. Is any length limit on `title` or `description`?
- [ ] Should status changes made on the dashboard be sent back to us (the `/callback` pattern ZanFlow uses)? This is useful so the same task isn't created twice from a later call.

**Verifying users on our server (section 5, option B):** the simplest approach is for our server to check each app token by calling H-Connect's `GET /api/me` (cached for a few minutes), so no signing key needs to be shared. If you prefer that we verify JWTs ourselves, send the JWKS URL or public key instead.

## Minimum needed to start

To start building, we need **login**, **refresh**, **error formats**, **token lifetimes**, the **test base URL**, a **test account**, `GET /api/me` (or the signing key), and the **bridge base URL and secret** from section 8. The rest can follow.
