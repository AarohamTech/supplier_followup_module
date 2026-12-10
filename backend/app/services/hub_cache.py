"""Optional Redis cache for the Communication Hub's heavy list endpoints.

Off by default (``HUB_CACHE_ENABLED=false``). When it is off, or Redis is not
reachable, every call simply runs the normal database code — the cache can
never break the Hub, only make repeat loads faster.

Correctness rules
-----------------
* **Never stale after a change.** Every committed INSERT/UPDATE/DELETE that
  touches Hub data (POs, messages, mails, tasks, suppliers, assignments, users …)
  bumps one global version number in Redis. The version is part of every cache
  key, so one bump makes every cached Hub list obsolete at once — no per-endpoint
  invalidation code to forget. This covers every writer: API requests, the
  scheduler (mail fetch / mail send / CRM ingest) and the supplier portal,
  because it is hooked on the database engine itself.
  The bump happens twice — just before the commit and again when the connection
  goes back to the pool (after the commit) — so a list read in between can not
  be cached under the new version with pre-commit data.
* **Per company and per person.** Keys carry the active company schema and the
  caller's scope (admin = "all", others = their user id), because each company
  and each non-admin sees different rows.
* **Short TTL as a backstop** (``HUB_CACHE_TTL_SECONDS``, default 60 s), in case
  a write ever happens outside this process.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from typing import Any, Callable, Optional

from ..core.config import settings
from ..core.tenant import get_current_schema

log = logging.getLogger(__name__)

_VERSION_KEY = "hconnect:hub:version"
_KEY_PREFIX = "hconnect:hub"

# Tables whose writes can not change any Hub list (logs, chat with the AI agent,
# notifications …). Writes anywhere else invalidate the cache.
_IGNORED_TABLES = frozenset({
    "notifications",
    "engine_jobs",
    "engine_job_logs",
    "crm_ingest_logs",
    "hi_agent_chat_messages",
    "ai_feedback",
    "agent_subscriptions",
    "task_comments",
    "task_activity_logs",
    "supplier_email_audit",
})
_WRITE_WORDS = frozenset({
    "INSERT", "UPDATE", "DELETE", "MERGE", "REPLACE", "UPSERT", "WITH",
    "CREATE", "ALTER", "DROP", "TRUNCATE",
})
_TABLE_RE = re.compile(
    r'^\s*(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM|REPLACE\s+INTO)\s+'
    r'(?:"?[\w]+"?\.)?"?([\w]+)"?',
    re.IGNORECASE,
)

_lock = threading.Lock()
_client: Any = None          # redis.Redis (or a test double)
_down_until = 0.0            # back off after a connection failure
_RETRY_AFTER_S = 30.0


# ── Redis client ─────────────────────────────────────────────────────────────
def enabled() -> bool:
    return bool(settings.HUB_CACHE_ENABLED and (settings.REDIS_URL or _client is not None))


def set_client(client: Any) -> None:
    """Use a given client (tests). ``None`` resets to lazy creation."""
    global _client, _down_until
    with _lock:
        _client = client
        _down_until = 0.0


def _get_client() -> Any:
    global _client
    if _client is not None:
        return _client
    if time.monotonic() < _down_until:
        return None
    with _lock:
        if _client is None:
            try:
                import redis  # optional dependency, only needed when enabled

                _client = redis.Redis.from_url(
                    settings.REDIS_URL,
                    socket_timeout=0.3,
                    socket_connect_timeout=0.3,
                )
            except Exception as exc:  # library missing / bad URL
                _mark_down(exc)
                return None
    return _client


def _mark_down(exc: Exception) -> None:
    global _down_until
    if time.monotonic() >= _down_until:
        log.warning("Hub cache: Redis unavailable, using the database directly for %ss (%s)",
                    int(_RETRY_AFTER_S), exc)
    _down_until = time.monotonic() + _RETRY_AFTER_S


def _usable_client() -> Any:
    if not enabled() or time.monotonic() < _down_until:
        return None
    return _get_client()


# ── Read path ────────────────────────────────────────────────────────────────
def scope_key(staff: Any) -> str:
    """Cache scope for a staff-hub caller: admins share one entry."""
    return "all" if staff is None else f"u{staff.user_id}"


def cached(name: str, scope: str, params: dict[str, Any], compute: Callable[[], Any]) -> Any:
    """Return the cached result for (company, version, name, scope, params), or
    run ``compute`` and store it. Any Redis problem falls back to ``compute``."""
    client = _usable_client()
    if client is None:
        return compute()
    try:
        version = client.get(_VERSION_KEY)
        version = version.decode() if isinstance(version, bytes) else (version or "0")
        digest = hashlib.sha1(
            json.dumps(params, sort_keys=True, default=str).encode()
        ).hexdigest()[:16]
        key = f"{_KEY_PREFIX}:{get_current_schema()}:{version}:{name}:{scope}:{digest}"
        hit = client.get(key)
        if hit is not None:
            return json.loads(hit)
    except Exception as exc:
        _mark_down(exc)
        return compute()

    result = compute()
    try:
        from fastapi.encoders import jsonable_encoder

        client.setex(key, max(1, int(settings.HUB_CACHE_TTL_SECONDS)),
                     json.dumps(jsonable_encoder(result)))
    except Exception as exc:
        _mark_down(exc)
    return result


def bump() -> None:
    """Invalidate every cached Hub list (all companies, all users)."""
    client = _usable_client()
    if client is None:
        return
    try:
        client.incr(_VERSION_KEY)
    except Exception as exc:
        _mark_down(exc)


# ── Write tracking (installed on the SQLAlchemy engine) ──────────────────────
def is_hub_write(statement: str) -> bool:
    """True when a SQL statement may change data a Hub list shows."""
    head = statement.lstrip()[:12].split(None, 1)
    if not head or head[0].upper() not in _WRITE_WORDS:
        return False
    m = _TABLE_RE.match(statement)
    if m and m.group(1).lower() in _IGNORED_TABLES:
        return False
    return True  # unknown write shapes are treated as changes (safe side)


def install_write_tracking(engine: Any) -> None:
    from sqlalchemy import event

    @event.listens_for(engine, "after_cursor_execute")
    def _track(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        if enabled() and is_hub_write(statement):
            conn.info["hub_cache_dirty"] = True

    @event.listens_for(engine, "commit")
    def _on_commit(conn):  # noqa: ANN001 — fires just before COMMIT
        if conn.info.pop("hub_cache_dirty", False):
            bump()
            conn.info["hub_cache_post"] = True

    @event.listens_for(engine, "rollback")
    def _on_rollback(conn):  # noqa: ANN001
        conn.info.pop("hub_cache_dirty", None)

    @event.listens_for(engine, "checkin")
    def _on_checkin(dbapi_connection, connection_record):  # noqa: ANN001 — after COMMIT
        if connection_record is not None and connection_record.info.pop("hub_cache_post", False):
            bump()
