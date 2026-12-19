"""The pipeline's own database (SQLite, WAL): one row per call, one row per (call, stage).

Stage results are stored as JSON in the database itself, so no other service's files are needed.
"""
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    upload_id    INTEGER PRIMARY KEY,     -- id in upload-api
    received_at  TEXT,
    file_name    TEXT,
    call_json    TEXT,                    -- contact, number, direction, start time, device
    user_json    TEXT,                    -- the verified H-Connect user, or null (old shared token)
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stages (
    upload_id        INTEGER NOT NULL,
    stage            TEXT NOT NULL,       -- transcribe | sentiment | tasks
    status           TEXT NOT NULL,       -- pending | done | failed | skipped
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  REAL NOT NULL DEFAULT 0,
    result_json      TEXT,
    error            TEXT,
    service          TEXT,                -- model/engine that produced the result
    cost_usd         REAL,
    took_sec         REAL,
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (upload_id, stage)
);
CREATE INDEX IF NOT EXISTS stages_todo ON stages(stage, status, next_attempt_at);
"""

STAGES = ("transcribe", "sentiment", "analysis", "hconnect")
# REQUIRES: must be done (if it failed, this stage is skipped).
# WAITS_FOR: must be finished one way or another (done, failed or skipped) - nice to have, not needed.
REQUIRES = {"transcribe": (), "sentiment": ("transcribe",), "analysis": ("transcribe",), "hconnect": ("analysis",)}
WAITS_FOR = {"transcribe": (), "sentiment": (), "analysis": (), "hconnect": ("sentiment",)}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str):
        self.path = path
        self._local = threading.local()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.conn().executescript(SCHEMA)
        # The step was called "tasks" before analysis-api got its name; keep those results.
        self.conn().execute("UPDATE stages SET stage='analysis' WHERE stage='tasks'")
        # Calls stored before a stage existed get that stage queued (e.g. "hconnect" added later).
        t = now()
        for stage in STAGES:
            self.conn().execute(
                "INSERT OR IGNORE INTO stages (upload_id, stage, status, updated_at) "
                "SELECT upload_id, ?, 'pending', ? FROM calls", (stage, t))

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=60, isolation_level=None, check_same_thread=False)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=60000")
            self._local.c = c
        return c

    # ------------------------------------------------------------------ discovery

    def last_upload_id(self) -> int:
        return self.conn().execute("SELECT COALESCE(MAX(upload_id), 0) FROM calls").fetchone()[0]

    def add_call(self, up: dict) -> None:
        c, t = self.conn(), now()
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("INSERT OR IGNORE INTO calls VALUES (?, ?, ?, ?, ?, ?)",
                      (up["id"], up.get("received_at"), up.get("file_name"), json.dumps(up.get("call") or {}),
                       json.dumps(up.get("user")), t))
            for stage in STAGES:
                c.execute("INSERT OR IGNORE INTO stages (upload_id, stage, status, updated_at) VALUES (?, ?, 'pending', ?)",
                          (up["id"], stage, t))
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------ work queue

    def next_job(self, stage: str):
        """Oldest pending job of this stage that is ready: everything it REQUIRES is done and everything it
        WAITS_FOR has finished. Jobs whose requirement failed are marked skipped."""
        c = self.conn()
        for dep in REQUIRES[stage]:
            c.execute(
                "UPDATE stages SET status='skipped', error=?, updated_at=? WHERE stage=? AND status='pending' "
                "AND upload_id IN (SELECT upload_id FROM stages WHERE stage=? AND status IN ('failed','skipped'))",
                (f"{dep} failed", now(), stage, dep))
        conds, params = ["s.stage=?", "s.status='pending'", "s.next_attempt_at<=?"], [stage, time.time()]
        for dep in REQUIRES[stage]:
            conds.append("EXISTS (SELECT 1 FROM stages d WHERE d.upload_id=s.upload_id AND d.stage=? AND d.status='done')")
            params.append(dep)
        for dep in WAITS_FOR[stage]:
            conds.append("EXISTS (SELECT 1 FROM stages d WHERE d.upload_id=s.upload_id AND d.stage=? "
                         "AND d.status IN ('done','failed','skipped'))")
            params.append(dep)
        return c.execute(
            f"SELECT s.upload_id, s.attempts FROM stages s WHERE {' AND '.join(conds)} ORDER BY s.upload_id LIMIT 1",
            params).fetchone()

    def result(self, upload_id: int, stage: str):
        row = self.conn().execute("SELECT result_json FROM stages WHERE upload_id=? AND stage=? AND status='done'",
                                  (upload_id, stage)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def call(self, upload_id: int):
        row = self.conn().execute("SELECT call_json, user_json, received_at, file_name FROM calls WHERE upload_id=?",
                                  (upload_id,)).fetchone()
        if not row:
            return None
        return {"call": json.loads(row[0] or "{}"), "user": json.loads(row[1] or "null"),
                "received_at": row[2], "file_name": row[3]}

    def done(self, upload_id: int, stage: str, attempts: int, result: dict, service: str, cost, took: float) -> None:
        self.conn().execute(
            "UPDATE stages SET status='done', attempts=?, result_json=?, error=NULL, service=?, cost_usd=?, took_sec=?, "
            "updated_at=? WHERE upload_id=? AND stage=?",
            (attempts, json.dumps(result, ensure_ascii=False), service, cost, took, now(), upload_id, stage))

    def failed(self, upload_id: int, stage: str, attempts: int, error: str, final: bool, retry_in: float) -> None:
        self.conn().execute(
            "UPDATE stages SET status=?, attempts=?, next_attempt_at=?, error=?, updated_at=? WHERE upload_id=? AND stage=?",
            ("failed" if final else "pending", attempts, time.time() + retry_in, error[:500], now(), upload_id, stage))

    def delete_call(self, upload_id: int) -> bool:
        """Forget a call its owner deleted: its row and every stage result (transcript, analysis).
        upload-api no longer lists it, so discovery does not queue it again."""
        c = self.conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute("DELETE FROM stages WHERE upload_id=?", (upload_id,))
            n = c.execute("DELETE FROM calls WHERE upload_id=?", (upload_id,)).rowcount
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        return n > 0

    # ------------------------------------------------------------------ reads (API)

    def status(self) -> dict:
        out = {}
        for stage, status, n, cost in self.conn().execute(
                "SELECT stage, status, COUNT(*), COALESCE(SUM(cost_usd), 0) FROM stages GROUP BY stage, status"):
            out.setdefault(stage, {})[status] = n
            if cost:
                out[stage]["cost_usd"] = round(out[stage].get("cost_usd", 0) + cost, 4)
        return out

    def calls(self, after: int, limit: int) -> list:
        rows = self.conn().execute(
            "SELECT upload_id FROM calls WHERE upload_id > ? ORDER BY upload_id LIMIT ?", (after, limit)).fetchall()
        return [self.call_view(r[0], full=False) for r in rows]

    def call_view(self, upload_id: int, full: bool = True):
        base = self.call(upload_id)
        if base is None:
            return None
        view = {"upload_id": upload_id, **base, "stages": {}}
        for stage, status, error, result_json, service, cost in self.conn().execute(
                "SELECT stage, status, error, result_json, service, cost_usd FROM stages WHERE upload_id=?", (upload_id,)):
            result = json.loads(result_json) if result_json else None
            view["stages"][stage] = {"status": status, "error": error, "service": service, "cost_usd": cost}
            if result is None:
                continue
            if full:
                view[stage] = result
            elif stage == "transcribe":   # list view: short versions
                view["transcript_preview"] = (result.get("text") or "")[:160]
                view["duration_sec"] = result.get("duration_sec")
            elif stage == "sentiment":
                view["sentiment"] = result.get("overall")
            elif stage == "analysis":
                view["summary"] = result.get("summary")
                view["task_count"] = len(result.get("tasks") or [])
                view["contact_mood"] = result.get("contact_mood")
                view["complaint"] = result.get("complaint")
            elif stage == "hconnect":
                view["hconnect_call_id"] = result.get("call_id")
        return view
