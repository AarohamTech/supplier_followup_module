# Android app login with a 7-day session — design

Date: 2026-12-11. Size: small change.

## Intent

The Android app needs its own login so a user stays signed in for 7 days. The
web login issues an 8-hour token, which is too short for a phone app.

## Goals / non-goals

- Goal: one endpoint that takes the same credentials as the web login and
  returns a bearer JWT valid for 7 days.
- Goal: that token works on every existing API unchanged.
- Non-goal: cookies. A native app sends `Authorization: Bearer`; cookies would
  need CSRF protection and a change to `get_current_user`.
- Non-goal: refresh tokens, logout or revocation (option 2, not chosen).
- Anti-goal: any change to web login behaviour or the 8-hour web token.

## Approaches

1. **Separate mobile login returning a 7-day JWT** — chosen. Smallest change,
   web login untouched.
2. Short access token + 7-day refresh token — revocable, but needs a table and
   refresh/logout endpoints; about 3x the work.
3. Cookies — suits a WebView, not a native app; needs CSRF.

## Design

- `POST /api/auth/mobile/login`, body = `LoginRequest` (`username` or `email`,
  `password`, optional `company`), response = `Token`. Same credential checks
  and company resolution as `/api/auth/login`.
- The JWT carries `"client": "mobile"` and expires after
  `MOBILE_TOKEN_EXPIRE_DAYS` (new setting, default 7). `expires_in` = 604800.
- `POST /api/auth/switch-company` reissues a 7-day mobile token when the
  caller's token has `client=mobile`; otherwise it keeps the web lifetime.
- Tests: success with a ~7-day `exp` and `client=mobile`; wrong password → 401;
  the token works on `/api/auth/me`; switch-company keeps the mobile lifetime.

## Known limit

A token cannot be revoked before it expires; a password change does not end it.
Deactivating a user blocks the token at once, because every request checks
`is_active`.

## Left to the builder

Sharing the login logic between the two endpoints (a helper, not a copy).
