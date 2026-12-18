"""Transcribes every uploaded call, automatically.

Runs as its own service next to the upload server (systemd user unit `callsync-asr`) and never sits
in the upload path:
  * new recordings are discovered by reading the upload server's index.db (read-only);
  * the worker's own state lives in pipeline.db in the same data folder;
  * if the worker is stopped, uploads carry on, and on start it catches up on everything it missed,
    including recordings from before it existed.

For each recording it writes "<name>.transcript.json" next to it and a row in pipeline.db.
A failed recording is retried with growing delays (1, 2, 4, 8 min), then marked failed with the reason.

When OPENROUTER_API_KEY is set, a second stage (its own thread, so the GPU never waits on the network)
turns each transcript into follow-up tasks, "<name>.tasks.json" (see tasks.py). If OpenRouter is down,
rate-limiting or out of credit, the whole stage pauses (1 min doubling to 30 min) and nothing is lost.

Only one worker runs per data folder (file lock). SIGTERM finishes the current recording, then exits.
"""
import fcntl
import json
import logging
import os
import signal
import sqlite3
import threading
import time
from datetime import datetime, timezone

from .client import AsrRejected, AsrUnavailable, RemoteASR
from .tasks import BadLLMOutput, TemporaryLLMError, extract_tasks, llm_settings, load_metadata

log = logging.getLogger("callasr.worker")

SCHEMA = """
CREATE TABLE IF NOT EXISTS transcripts (
    upload_id        INTEGER PRIMARY KEY,   -- uploads.id in the upload server's index.db
    stored_path      TEXT NOT NULL,         -- recording, relative to the data folder
    status           TEXT NOT NULL,         -- pending | done | failed
    attempts         INTEGER NOT NULL DEFAULT 0,
    next_attempt_at  REAL NOT NULL DEFAULT 0,
    engine           TEXT,
    text             TEXT,
    transcript_path  TEXT,
    audio_sec        REAL,
    processing_sec   REAL,
    error            TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS transcripts_todo ON transcripts(status, next_attempt_at);

CREATE TABLE IF NOT EXISTS call_tasks (
    upload_id        INTEGER PRIMARY KEY,   -- same id as transcripts.upload_id
    status           TEXT NOT NULL,         -- pending | done | failed
    attempts         INTEGER NOT NULL DEFAULT 0,
    model            TEXT,
    summary          TEXT,
    task_count       INTEGER,
    tasks_path       TEXT,                  -- <name>.tasks.json, relative to the data folder
    cost_usd         REAL,
    error            TEXT,
    pushed_at        TEXT,                  -- set once the tasks are on the H-Connect dashboard
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS call_tasks_todo ON call_tasks(status);
"""
MAX_ATTEMPTS = 5
RETRY_BASE_SEC = 60
TASK_MAX_ATTEMPTS = 3          # for answers that come back unusable; outages don't count
LLM_PAUSE_MAX_SEC = 1800


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Worker:
    def __init__(self, data_dir: str, engine_name: str, poll_sec: float, asr_url: str = "", asr_token: str = ""):
        self.data_dir = os.path.abspath(data_dir)
        self.engine_name = engine_name
        # asr_url set: the model runs in the callasr-api container and is called over HTTP;
        # otherwise it is loaded into this process (needs the GPU libraries installed here).
        self.remote = RemoteASR(asr_url, asr_token) if asr_url else None
        self.poll_sec = poll_sec
        self.stopping = False
        self.engine = None
        self._lock_file = None

        self.llm = llm_settings()  # None = task stage off
        self.db = self._connect()
        self.db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(os.path.join(self.data_dir, "pipeline.db"), timeout=60, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=60000")
        return db

    # ------------------------------------------------------------------ lifecycle

    def acquire_lock(self) -> None:
        self._lock_file = open(os.path.join(self.data_dir, "pipeline.lock"), "w")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another transcription worker is already running for this data folder.")

    def stop(self, *_):
        if not self.stopping:
            log.info("stopping after the current recording")
        self.stopping = True

    def run(self, once: bool = False) -> None:
        self.acquire_lock()
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        if self.remote:
            log.info(f"transcribing through the API at {self.remote.url}")
        else:
            log.info(f"loading {self.engine_name} ...")
            from .engines import load_engine
            self.engine = load_engine(self.engine_name)
        log.info(f"ready; watching {self.data_dir}")
        tasks_thread = None
        if self.llm:
            log.info(f"task extraction on: {self.llm.provider}, model {self.llm.model}")
            if not once:
                tasks_thread = threading.Thread(target=self.tasks_loop, name="tasks", daemon=True)
                tasks_thread.start()
        else:
            log.info("task extraction off (no ANTHROPIC_API_KEY or OPENROUTER_API_KEY)")
        pause = 0
        while not self.stopping:
            self.discover()
            job = self.next_job()
            if job:
                try:
                    self.process(*job)
                    if pause:
                        log.info("transcription API reachable again")
                    pause = 0
                except AsrUnavailable as e:  # API down/restarting/busy: wait, the recording stays queued
                    pause = min(300, max(10, pause * 2))
                    log.warning(f"transcription API unavailable, waiting {pause}s: {e}")
                    if once:
                        break
                    self._sleep(pause)
                continue
            if once:
                break
            self._sleep(self.poll_sec)
        if once and self.llm and not self.stopping:
            self.tasks_loop(once=True)
        if tasks_thread:
            tasks_thread.join(timeout=150)   # an LLM request times out after 120 s
        log.info("stopped")

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not self.stopping and time.monotonic() < end:
            time.sleep(min(0.5, end - time.monotonic()))

    # ------------------------------------------------------------------ queue

    def discover(self) -> None:
        """Queues uploads the worker has not seen yet. Reads the upload server's index read-only."""
        index = os.path.join(self.data_dir, "index.db")
        if not os.path.exists(index):
            return
        last = self.db.execute("SELECT COALESCE(MAX(upload_id), 0) FROM transcripts").fetchone()[0]
        try:
            src = sqlite3.connect(f"file:{index}?mode=ro", uri=True, timeout=30)
            try:
                rows = src.execute(
                    "SELECT id, stored_path FROM uploads WHERE id > ? ORDER BY id", (last,)
                ).fetchall()
            finally:
                src.close()
        except sqlite3.Error as e:
            log.warning(f"cannot read the upload index yet: {e}")
            return
        if rows:
            now = _now()
            self.db.executemany(
                "INSERT OR IGNORE INTO transcripts (upload_id, stored_path, status, created_at, updated_at) "
                "VALUES (?, ?, 'pending', ?, ?)",
                [(r[0], r[1], now, now) for r in rows],
            )
            log.info(f"queued {len(rows)} new recording(s)")

    def next_job(self):
        return self.db.execute(
            "SELECT upload_id, stored_path, attempts FROM transcripts "
            "WHERE status = 'pending' AND next_attempt_at <= ? ORDER BY upload_id LIMIT 1",
            (time.time(),),
        ).fetchone()

    # ------------------------------------------------------------------ work

    def process(self, upload_id: int, stored_path: str, attempts: int) -> None:
        path = os.path.join(self.data_dir, stored_path)
        if not os.path.exists(path):
            self._fail(upload_id, attempts, "recording file is missing", permanent=True)
            return
        try:
            if self.remote:
                result = self.remote.transcribe_file(path)
            else:
                from .transcribe import transcribe_file
                result = transcribe_file(self.engine, path)
                result["engine"] = self.engine_name
        except AsrUnavailable:
            raise
        except AsrRejected as e:  # the API looked at it and refused it: no point retrying
            self._fail(upload_id, attempts, str(e), permanent=True)
            return
        except Exception as e:  # decode errors, GPU errors: retry with backoff
            log.exception(f"upload {upload_id}: transcription failed")
            self._fail(upload_id, attempts, f"{type(e).__name__}: {e}")
            return

        result.setdefault("engine", self.engine_name)
        result.update(upload_id=upload_id, transcribed_at=_now())
        out = os.path.splitext(path)[0] + ".transcript.json"
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        os.replace(tmp, out)

        self.db.execute(
            "UPDATE transcripts SET status='done', attempts=?, engine=?, text=?, transcript_path=?, "
            "audio_sec=?, processing_sec=?, error=NULL, updated_at=? WHERE upload_id=?",
            (attempts + 1, result["engine"], result["text"], os.path.relpath(out, self.data_dir),
             result["duration_sec"], result["processing_sec"], _now(), upload_id),
        )
        preview = result["text"][:80] + ("…" if len(result["text"]) > 80 else "")
        log.info(f"TRANSCRIBED {stored_path}  ({result['duration_sec']}s audio in "
                 f"{result['processing_sec']}s)  {preview or '(no speech)'}")

    def _fail(self, upload_id: int, attempts: int, error: str, permanent: bool = False) -> None:
        attempts += 1
        final = permanent or attempts >= MAX_ATTEMPTS
        delay = RETRY_BASE_SEC * (2 ** (attempts - 1))
        self.db.execute(
            "UPDATE transcripts SET status=?, attempts=?, next_attempt_at=?, error=?, updated_at=? "
            "WHERE upload_id=?",
            ("failed" if final else "pending", attempts, time.time() + delay, error[:500], _now(), upload_id),
        )
        if final:
            log.error(f"upload {upload_id}: FAILED for good after {attempts} attempt(s): {error}")
        else:
            log.warning(f"upload {upload_id}: attempt {attempts} failed ({error}); retrying in {delay}s")

    # ------------------------------------------------------------------ tasks (second stage)

    def tasks_loop(self, once: bool = False) -> None:
        """Every finished transcript gets one task extraction. Runs in its own thread with its own DB connection."""
        db = self._connect()
        pause = 0
        while not self.stopping:
            now = _now()
            db.execute(
                "INSERT OR IGNORE INTO call_tasks (upload_id, status, created_at, updated_at) "
                "SELECT upload_id, 'pending', ?, ? FROM transcripts WHERE status = 'done' "
                "AND upload_id NOT IN (SELECT upload_id FROM call_tasks)", (now, now))
            job = db.execute(
                "SELECT c.upload_id, c.attempts, t.stored_path, t.transcript_path FROM call_tasks c "
                "JOIN transcripts t USING (upload_id) WHERE c.status = 'pending' ORDER BY c.upload_id LIMIT 1"
            ).fetchone()
            if not job:
                if once:
                    break
                self._sleep(self.poll_sec)
                continue
            try:
                self.process_tasks(db, *job)
                if pause:
                    log.info("OpenRouter reachable again; task extraction resumed")
                pause = 0
            except TemporaryLLMError as e:
                pause = min(LLM_PAUSE_MAX_SEC, max(RETRY_BASE_SEC, pause * 2))
                log.warning(f"task extraction paused {pause}s: {e}")
                if once:
                    break
                self._sleep(pause)
        db.close()

    def process_tasks(self, db: sqlite3.Connection, upload_id: int, attempts: int,
                      stored_path: str, transcript_path: str) -> None:
        recording = os.path.join(self.data_dir, stored_path)
        try:
            with open(os.path.join(self.data_dir, transcript_path), encoding="utf-8") as f:
                transcript = json.load(f)
        except (OSError, ValueError) as e:
            self._task_failed(db, upload_id, TASK_MAX_ATTEMPTS, f"cannot read transcript: {e}")
            return
        meta = load_metadata(recording)
        try:
            result = extract_tasks(transcript, meta, self.llm)
        except BadLLMOutput as e:
            self._task_failed(db, upload_id, attempts + 1, str(e))
            return
        # TemporaryLLMError goes up to tasks_loop: it pauses the stage and this job stays pending

        record = {
            "upload_id": upload_id,
            "recording": stored_path,
            "contact_name": meta.get("contact_name"),
            "phone_number": meta.get("phone_number"),
            "call_direction": meta.get("call_direction"),
            "call_started_at": meta.get("call_started_at") or meta.get("recorded_at"),
            "device_id": meta.get("device_id"),
            **result,
            "created_at": _now(),
        }
        out = os.path.splitext(recording)[0] + ".tasks.json"
        with open(out + ".tmp", "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
        os.replace(out + ".tmp", out)

        cost = result.get("cost_usd")
        db.execute(
            "UPDATE call_tasks SET status='done', attempts=?, model=?, summary=?, task_count=?, tasks_path=?, "
            "cost_usd=?, error=NULL, updated_at=? WHERE upload_id=?",
            (attempts + 1, result.get("model"), result["summary"], len(result["tasks"]),
             os.path.relpath(out, self.data_dir), cost, _now(), upload_id))
        titles = "; ".join(t["title"] for t in result["tasks"]) or result.get("skipped") or "no follow-up"
        log.info(f"TASKS {stored_path}: {len(result['tasks'])} ({titles})")

    def _task_failed(self, db, upload_id: int, attempts: int, error: str) -> None:
        final = attempts >= TASK_MAX_ATTEMPTS
        db.execute("UPDATE call_tasks SET status=?, attempts=?, error=?, updated_at=? WHERE upload_id=?",
                   ("failed" if final else "pending", attempts, error[:500], _now(), upload_id))
        log.warning(f"upload {upload_id}: task extraction attempt {attempts} unusable ({error})"
                    + (" - giving up" if final else ""))


def status(data_dir: str) -> None:
    path = os.path.join(os.path.abspath(data_dir), "pipeline.db")
    if not os.path.exists(path):
        print("No transcription worker has run on this data folder yet.")
        return
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    for state, n in db.execute("SELECT status, COUNT(*) FROM transcripts GROUP BY status"):
        print(f"{state:8s} {n}")
    row = db.execute("SELECT COALESCE(SUM(audio_sec),0), COALESCE(SUM(processing_sec),0) FROM transcripts "
                     "WHERE status='done'").fetchone()
    if row[1]:
        print(f"audio transcribed: {row[0] / 3600:.2f} h at {row[0] / row[1]:.0f}x real time")
    for upload_id, err in db.execute("SELECT upload_id, error FROM transcripts WHERE status='failed' LIMIT 10"):
        print(f"failed upload {upload_id}: {err}")
    try:
        rows = db.execute("SELECT status, COUNT(*), COALESCE(SUM(task_count),0), COALESCE(SUM(cost_usd),0) "
                          "FROM call_tasks GROUP BY status").fetchall()
    except sqlite3.OperationalError:
        rows = []
    if rows:
        print("\ntask extraction:")
        for state, n, tasks, cost in rows:
            print(f"{state:8s} {n}" + (f"  ({tasks} tasks, ${cost:.4f})" if state == "done" else ""))
        for upload_id, err in db.execute("SELECT upload_id, error FROM call_tasks WHERE status='failed' LIMIT 10"):
            print(f"failed tasks for upload {upload_id}: {err}")
