# Android Mobile Login (7-day session) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `POST /api/auth/mobile/login`, which returns a bearer JWT valid for 7 days, and make `switch-company` keep that lifetime for mobile tokens.

**Architecture:** Move the body of `/api/auth/login` into one helper that takes a token lifetime and extra claims. Web login and mobile login both call it. A new `get_token_claims` dependency lets `switch-company` see whether the caller holds a mobile token.

**Tech Stack:** FastAPI, python-jose (`create_access_token` / `decode_token`), pydantic-settings, unittest + TestClient on in-memory SQLite.

**Spec:** `docs/superpowers/specs/2026-12-11-android-mobile-login-design.md`

## Global Constraints

- New setting `MOBILE_TOKEN_EXPIRE_DAYS: int`, default `7`.
- Mobile JWT claim: `"client": "mobile"`. Mobile `expires_in` = `MOBILE_TOKEN_EXPIRE_DAYS * 86400` (604800 by default).
- Web `/api/auth/login` must not change: it still uses `ACCESS_TOKEN_EXPIRE_MINUTES` and has no `client` claim.
- Request body = existing `LoginRequest`; response = existing `Token`. No new schemas.
- No cookies, refresh tokens or revocation.

## Review Focus

- Web login regression: `/api/auth/login` still returns `expires_in == ACCESS_TOKEN_EXPIRE_MINUTES*60` and no `client` claim → test in Task 1.
- A deactivated user gets 401 from mobile login, the same as from web login → test in Task 1.
- An employee logging in by `username` (not email) works on mobile → test in Task 1.
- A supplier with a mobile token still gets 403 from `switch-company` → test in Task 2.
- A web token through `switch-company` stays short (no `client` claim, web lifetime) → test in Task 2.

---

### Task 1: Mobile login endpoint

**Files:**
- Modify: `backend/app/core/config.py` (next to `ACCESS_TOKEN_EXPIRE_MINUTES`, line 44)
- Modify: `backend/.env.example` (after `ACCESS_TOKEN_EXPIRE_MINUTES=480`, line 32)
- Modify: `backend/app/routers/auth.py`
- Test: `backend/tests/test_mobile_login.py` (create)

**Interfaces:**
- Produces: `settings.MOBILE_TOKEN_EXPIRE_DAYS: int` (default 7).
- Produces: `MOBILE_CLIENT = "mobile"` constant in `app/routers/auth.py`.
- Produces: `_issue_login(payload: LoginRequest, db: Session, *, expires_minutes: int, extra: dict | None) -> Token` in `app/routers/auth.py`. It contains today's `/login` body: the 401 on bad credentials and the company resolution.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_mobile_login.py`. Use the setUp/tearDown of `tests/test_switch_company.py`. Seed: an active manager `manager@example.com` / `secret123`, an inactive user `gone@example.com` / `secret123`, and an employee account that logs in by username. Copy that setup from an existing employee test. Tests:

```python
def test_mobile_login_returns_7_day_token(self):
    r = self.client.post("/api/auth/mobile/login", json={"email": "manager@example.com", "password": "secret123"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expires_in"] == 604800
    claims = decode_token(body["access_token"])
    assert claims["client"] == "mobile"
    assert 604800 - 60 <= claims["exp"] - claims["iat"] <= 604800 + 60

def test_mobile_login_wrong_password_401(self):  # password "nope" -> 401
def test_mobile_login_inactive_user_401(self):   # gone@example.com -> 401
def test_mobile_login_by_username(self):         # employee username -> 200, client == "mobile"
def test_mobile_token_works_on_me(self):         # Bearer mobile token -> GET /api/auth/me 200, email matches
def test_web_login_unchanged(self):
    r = self.client.post("/api/auth/login", json={"email": "manager@example.com", "password": "secret123"})
    assert r.json()["expires_in"] == settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    assert "client" not in decode_token(r.json()["access_token"])
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `python -m pytest tests/test_mobile_login.py -v` (from `backend/`)
Expected: the mobile tests FAIL with 404 (no route). `test_web_login_unchanged` PASSES.

- [ ] **Step 3: Implement.** Add `MOBILE_TOKEN_EXPIRE_DAYS: int = Field(default=7)` to `Settings`. Add `MOBILE_TOKEN_EXPIRE_DAYS=7` to `.env.example`. Add a one-line comment above it: the Android app login lifetime. Extract `_issue_login`; `expires_in` in the result = `expires_minutes * 60`. `/login` calls it with `settings.ACCESS_TOKEN_EXPIRE_MINUTES` and `extra=None`. Add `@router.post("/mobile/login", response_model=Token)`; it calls `_issue_login` with `settings.MOBILE_TOKEN_EXPIRE_DAYS * 24 * 60` and `extra={"client": MOBILE_CLIENT}`. Merge the company claim into `extra`; do not replace it.

- [ ] **Step 4: Run the tests and check that they pass**

Run: `python -m pytest tests/test_mobile_login.py tests/test_auth_company_claim.py tests/test_supplier_login_company_scope.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/core/config.py backend/.env.example backend/app/routers/auth.py backend/tests/test_mobile_login.py
git commit -m "feat(auth): mobile login endpoint with a 7-day token for the Android app"
```

### Task 2: switch-company keeps the mobile lifetime

**Files:**
- Modify: `backend/app/core/deps.py`
- Modify: `backend/app/routers/auth.py` (`switch_company`)
- Test: `backend/tests/test_mobile_login.py` (append)

**Interfaces:**
- Consumes: `MOBILE_CLIENT`, `settings.MOBILE_TOKEN_EXPIRE_DAYS` from Task 1.
- Produces: `get_token_claims(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict[str, Any]` in `app/core/deps.py`. It returns the decoded payload, or `{}` when the token is missing or invalid. `get_current_user` still does the 401.

- [ ] **Step 1: Write the failing tests** (append to `test_mobile_login.py`):

```python
def test_switch_company_keeps_mobile_lifetime(self):
    # mobile login, then POST /api/auth/switch-company {"company": "101"} with that token
    # -> 200, expires_in == 604800, claims["client"] == "mobile", claims["company"] == "101"

def test_switch_company_web_token_stays_short(self):
    # web login, then switch -> expires_in == ACCESS_TOKEN_EXPIRE_MINUTES*60, "client" not in claims

def test_switch_company_supplier_mobile_token_403(self):
    # supplier account (copy its seeding from tests/test_supplier_login_company_scope.py),
    # mobile login, then switch -> 403
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `python -m pytest tests/test_mobile_login.py -k switch -v`
Expected: `test_switch_company_keeps_mobile_lifetime` FAILS (expires_in is 28800). The other two PASS.

- [ ] **Step 3: Implement.** Add `get_token_claims` to `deps.py`. In `switch_company`, add `claims: dict = Depends(get_token_claims)`. If `claims.get("client") == MOBILE_CLIENT`, issue the token with the mobile lifetime and `{"client": MOBILE_CLIENT, "company": target.code}`. Otherwise keep the current behaviour. `expires_in` must match the lifetime used.

- [ ] **Step 4: Run the tests and check that they pass**

Run: `python -m pytest tests/test_mobile_login.py tests/test_switch_company.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full suite**

Run: `python -m pytest -q`
Expected: no new failures compared with `main` before this change.

- [ ] **Step 6: Commit**

```bash
git add backend/app/core/deps.py backend/app/routers/auth.py backend/tests/test_mobile_login.py
git commit -m "feat(auth): switch-company keeps the 7-day lifetime for mobile tokens"
```
