"""Checks phones' H-Connect sign-in tokens, so every upload is tied to a real H-Connect user.

A phone sends "Authorization: Bearer <token from H-Connect's /api/auth/mobile/login>". We ask H-Connect
who that is (GET /api/auth/me) and remember the answer for a few minutes, so 200 phones uploading
don't each cost a call to H-Connect:

    valid answer      cached CACHE_OK_SEC (deactivating a user in H-Connect takes effect within that)
    401/403 answer    cached CACHE_BAD_SEC (the phone is told to sign in again)
    no answer         not cached; HConnectUnavailable -> 503, the phone keeps its recordings and retries

Only internal accounts may upload: role employee, admin, manager, user or viewer (not supplier).
Tokens are kept in memory only, as SHA-256 hashes; each worker process has its own cache.
"""
import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger("callsync")

ALLOWED_ROLES = {"employee", "admin", "manager", "user", "viewer"}
CACHE_OK_SEC = 300
CACHE_BAD_SEC = 30
CACHE_MAX = 20000


class HConnectUnavailable(Exception):
    """H-Connect did not answer properly: not the phone's fault, try again later."""


@dataclass(frozen=True)
class Identity:
    user_id: int
    username: str
    full_name: str
    email: str
    role: str

    @property
    def label(self) -> str:
        return self.full_name or self.username or self.email or f"user {self.user_id}"


@dataclass(frozen=True)
class Rejected:
    """H-Connect says no: the token is expired/invalid (status 401), or the account may not upload (403)."""
    status: int
    reason: str


class Verifier:
    def __init__(self, base_url: str, timeout: float = 10):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._cache: dict = {}   # sha256(token) -> (expires_at monotonic, Identity | Rejected)
        self._inflight: dict = {}
        self._client = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5),
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=10),
                headers={"Accept": "application/json", "User-Agent": "callsync-server"},
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def verify(self, token: str):
        """Identity, or Rejected. Raises HConnectUnavailable when H-Connect can't be asked."""
        key = hashlib.sha256(token.encode()).hexdigest()
        hit = self._cache.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        # Several uploads from one phone at once: ask H-Connect only once.
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._ask(token))
            self._inflight[key] = task
            task.add_done_callback(lambda _t: self._inflight.pop(key, None))
        result = await asyncio.shield(task)
        ttl = CACHE_OK_SEC if isinstance(result, Identity) else CACHE_BAD_SEC
        if len(self._cache) >= CACHE_MAX:
            now = time.monotonic()
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            if len(self._cache) >= CACHE_MAX:
                self._cache.clear()
        self._cache[key] = (time.monotonic() + ttl, result)
        return result

    async def _ask(self, token: str):
        try:
            r = await self._http().get(f"{self.base_url}/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise HConnectUnavailable(f"{type(e).__name__}: {e}") from e
        if r.status_code in (401, 403):
            return Rejected(401, "H-Connect sign-in expired or not valid; sign in again")
        if r.status_code != 200:
            raise HConnectUnavailable(f"H-Connect answered HTTP {r.status_code}")
        try:
            user = r.json()
            user_id = int(user["id"])
        except (ValueError, KeyError, TypeError) as e:
            raise HConnectUnavailable(f"unexpected answer from H-Connect: {e}") from e
        role = str(user.get("role") or "")
        if not user.get("is_active", True):
            return Rejected(401, "H-Connect account is deactivated")
        if role not in ALLOWED_ROLES:
            return Rejected(403, f"H-Connect accounts of type '{role}' may not upload call recordings")
        return Identity(
            user_id=user_id,
            username=str(user.get("username") or ""),
            full_name=str(user.get("full_name") or ""),
            email=str(user.get("email") or ""),
            role=role,
        )
