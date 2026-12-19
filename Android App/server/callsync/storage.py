"""Where recordings go, and the SQLite index of every upload.

Several uvicorn worker processes share one data directory, so everything here is safe across
processes:
  * SQLite runs in WAL mode; each thread has its own connection.
  * Saving happens inside `BEGIN IMMEDIATE`, which holds SQLite's single write lock. That serialises
    the duplicate check, the choice of a free file name and the insert across all workers, so two
    copies of the same upload (a phone retrying while its first attempt is still being saved) can
    never both be stored.
  * Files are fsynced before the receipt is returned: the phone deletes its copy once it has the
    receipt, so the server's copy must survive a power cut from that moment on.

Layout (unchanged from the old server):
    <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.m4a    the recording
    <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.json   its metadata file, as uploaded
    index.db                                                        SQLite index
"""
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

log = logging.getLogger("callsync")

CHUNK = 256 * 1024
TMP_MAX_AGE_SEC = 6 * 3600  # temp files older than this are leftovers of interrupted uploads


def safe_filename(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if len(name) > 150:
        root, ext = os.path.splitext(name)
        name = root[: 150 - len(ext)] + ext
    return name or "recording"


def safe_dirname(text: str, fallback: str) -> str:
    text = re.sub(r"[^\w\-]+", "_", text or "").strip("_")
    return text[:64] or fallback


def user_dirname(identity) -> str:
    """Folder for a user's recordings: their H-Connect username (e.g. "VIJAY1"); accounts without
    one (email sign-in) get name + user id ("Aniruddha_371"); uploads with the old shared token
    (no user) go to "no_user"."""
    if identity is None:
        return "no_user"
    return (safe_dirname(identity.username, "")
            or safe_dirname(f"{identity.full_name or 'user'}_{identity.user_id}", "")
            or "no_user")


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fsync_file(path: str) -> None:
    fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_dir(path: str) -> None:
    """Makes a rename/create in `path` durable. Not possible (or needed) on Windows."""
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Store:
    def __init__(self, data_dir: str):
        self.dir = os.path.abspath(data_dir)
        self.tmp = os.path.join(self.dir, ".tmp")
        self.db_path = os.path.join(self.dir, "index.db")
        self._local = threading.local()
        os.makedirs(self.tmp, exist_ok=True)

    # ------------------------------------------------------------------ setup

    def init(self) -> None:
        """Creates / migrates the index. Idempotent; safe when several workers start at once."""
        conn = self._conn()
        conn.execute("PRAGMA journal_mode=WAL")  # persistent: stored in the database file
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_ref TEXT UNIQUE,
                    received_at TEXT NOT NULL,
                    device_id TEXT, device_model TEXT,
                    phone_number TEXT, contact_name TEXT, call_direction TEXT,
                    call_duration_sec INTEGER, call_started_at TEXT, recorded_at TEXT,
                    file_name TEXT, stored_path TEXT, size INTEGER, fields_json TEXT
                )"""
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(uploads)")}
            if "sha256" not in columns:
                conn.execute("ALTER TABLE uploads ADD COLUMN sha256 TEXT")
            # Who uploaded it: the H-Connect user verified by the server (NULL = old shared token).
            for col, kind in (("hc_user_id", "INTEGER"), ("hc_username", "TEXT"), ("hc_name", "TEXT"),
                              ("hc_email", "TEXT"), ("hc_role", "TEXT")):
                if col not in columns:
                    conn.execute(f"ALTER TABLE uploads ADD COLUMN {col} {kind}")
            # Deleted by its owner in the app: files removed, row kept (client_ref) so a retry of the
            # same upload is not stored again.
            if "deleted_at" not in columns:
                conn.execute("ALTER TABLE uploads ADD COLUMN deleted_at TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS uploads_hc_user ON uploads(hc_user_id, received_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS uploads_received_at ON uploads(received_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS uploads_device ON uploads(device_id, recorded_at)")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    def clean_tmp(self) -> None:
        """Removes temp files of uploads interrupted long ago. Only old ones: other workers may be
        writing fresh temp files right now."""
        cutoff = time.time() - TMP_MAX_AGE_SEC
        for name in os.listdir(self.tmp):
            path = os.path.join(self.tmp, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            # isolation_level=None: transactions are opened explicitly (BEGIN IMMEDIATE below).
            conn = sqlite3.connect(self.db_path, timeout=60, isolation_level=None, check_same_thread=False)
            conn.execute("PRAGMA busy_timeout=60000")
            conn.execute("PRAGMA synchronous=FULL")  # a committed upload survives a power cut
            self._local.conn = conn
        return conn

    # ------------------------------------------------------------------ queries

    def count(self) -> int:
        return self._conn().execute("SELECT COUNT(*) FROM uploads").fetchone()[0]

    def ping(self) -> None:
        self._conn().execute("SELECT 1").fetchone()

    _UPLOAD_COLUMNS = ("id, received_at, stored_path, file_name, size, sha256, device_id, device_model, "
                       "phone_number, contact_name, call_direction, call_duration_sec, call_started_at, "
                       "recorded_at, fields_json, hc_user_id, hc_username, hc_name, hc_email, hc_role")

    @staticmethod
    def _upload_dict(row) -> dict:
        (uid, received_at, stored_path, file_name, size, sha, device_id, device_model, phone, contact,
         direction, duration, started, recorded, fields_json, hc_id, hc_username, hc_name, hc_email, hc_role) = row
        try:
            metadata = json.loads(fields_json or "{}")
        except ValueError:
            metadata = {}
        return {
            "id": uid, "received_at": received_at, "stored_path": stored_path, "file_name": file_name,
            "size": size, "sha256": sha,
            "call": {"device_id": device_id, "device_model": device_model, "phone_number": phone,
                     "contact_name": contact, "call_direction": direction, "call_duration_sec": duration,
                     "call_started_at": started, "recorded_at": recorded},
            # company_code: the H-Connect company the phone signed in to (101/102), sent by app 1.5.1+
            "user": None if hc_id is None else {"id": hc_id, "username": hc_username, "name": hc_name,
                                                "email": hc_email, "role": hc_role,
                                                "company_code": metadata.get("hconnect_company") or None},
            "metadata": metadata,
        }

    def uploads_after(self, after_id: int, limit: int) -> list:
        """Uploads with id > after_id, oldest first: how other services discover new recordings.
        Deleted uploads are left out."""
        rows = self._conn().execute(
            f"SELECT {self._UPLOAD_COLUMNS} FROM uploads WHERE id > ? AND deleted_at IS NULL ORDER BY id LIMIT ?",
            (after_id, limit)).fetchall()
        return [self._upload_dict(r) for r in rows]

    def upload(self, upload_id: int):
        """One upload, or None if there is none or it was deleted."""
        row = self._conn().execute(
            f"SELECT {self._UPLOAD_COLUMNS} FROM uploads WHERE id = ? AND deleted_at IS NULL", (upload_id,)).fetchone()
        return self._upload_dict(row) if row else None

    def uploads_for_user(self, user_id: int, limit: int) -> list:
        """One H-Connect user's own uploads, newest first (the app's Calls page)."""
        rows = self._conn().execute(
            f"SELECT {self._UPLOAD_COLUMNS} FROM uploads WHERE hc_user_id = ? AND deleted_at IS NULL "
            "ORDER BY id DESC LIMIT ?",
            (user_id, limit)).fetchall()
        return [self._upload_dict(r) for r in rows]

    # ------------------------------------------------------------------ delete

    def delete_upload(self, upload_id: int, user_id: int) -> bool:
        """Deletes one of a user's own uploads: the recording and its metadata file are removed, the
        row stays (marked deleted, call details cleared) so a retry of the same upload is not stored
        again. False if there is no such upload for this user (or it was already deleted)."""
        conn = self._conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT stored_path FROM uploads WHERE id = ? AND hc_user_id = ? AND deleted_at IS NULL",
                (upload_id, user_id)).fetchone()
            if not row:
                conn.execute("ROLLBACK")
                return False
            conn.execute(
                """UPDATE uploads SET deleted_at = ?, phone_number = NULL, contact_name = NULL,
                   fields_json = NULL WHERE id = ?""",
                (datetime.now(timezone.utc).isoformat(), upload_id))
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        # The files only once the row says deleted: a crash in between leaves files, never a live
        # row without its recording.
        if row[0]:
            path = os.path.join(self.dir, row[0])
            _remove(path)
            _remove(os.path.splitext(path)[0] + ".json")
        return True

    # ------------------------------------------------------------------ save

    def save(self, fields: dict, file_info: dict, metadata_bytes, identity=None) -> dict:
        """Moves the recording into place, writes its metadata file next to it, and indexes both.

        metadata_bytes: the metadata JSON file exactly as uploaded (app v1.2+). Older apps send form
        fields instead; their metadata file is generated from those fields.
        identity: the H-Connect user the server verified (hconnect.Identity), or None. It goes into
        the index only, never into the metadata file: that file stays byte-for-byte what the phone sent.
        Returns the receipt: what the server holds, so the phone can verify before deleting."""
        tmp_path = file_info["tmp_path"]
        ref = fields.get("client_ref") or uuid.uuid4().hex
        if metadata_bytes is None:
            metadata_bytes = json.dumps(fields, indent=2, ensure_ascii=False).encode("utf-8")

        # The slow part, done before taking the lock that every worker queues on: make both files
        # durable in the temp folder. Under the lock they are only renamed into place.
        meta_tmp = os.path.join(self.tmp, uuid.uuid4().hex + ".meta.part")
        try:
            fsync_file(tmp_path)
            with open(meta_tmp, "wb") as f:
                f.write(metadata_bytes)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            _remove(meta_tmp)
            _remove(tmp_path)
            raise

        conn = self._conn()
        moved = []
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT stored_path, size, sha256, id, deleted_at FROM uploads WHERE client_ref = ?", (ref,)
            ).fetchone()
            if row:
                conn.execute("ROLLBACK")
                _remove(tmp_path)
                _remove(meta_tmp)
                if row[4]:
                    # Deleted by its owner: not stored again. The receipt matches what was sent, so
                    # the phone stops retrying (and drops its copy, as the owner wanted the call gone).
                    # "duplicate" so every app version accepts it; "deleted" says why nothing is stored.
                    return {"status": "duplicate", "deleted": True, "upload_id": row[3], "stored_as": None,
                            "size": file_info["size"], "sha256": file_info["sha256"],
                            "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest()}
                return self._duplicate_receipt(*row[:4])

            user_dir = user_dirname(identity)
            recorded = parse_time(fields.get("recorded_at")) or datetime.now().astimezone()
            folder = os.path.join(self.dir, user_dir, recorded.strftime("%Y-%m-%d"))
            new_dirs = _makedirs(folder)

            name = safe_filename(fields.get("file_name") or file_info["name"])
            root, ext = os.path.splitext(name)
            path, n = os.path.join(folder, name), 1
            # The recording and its metadata share a base name: "Call X.m4a" + "Call X.json".
            # Safe across workers: we hold SQLite's write lock, the only place files are created.
            while os.path.exists(path) or os.path.exists(os.path.splitext(path)[0] + ".json"):
                path, n = os.path.join(folder, f"{root}_{n}{ext}"), n + 1
            meta_path = os.path.splitext(path)[0] + ".json"

            os.replace(tmp_path, path)
            moved.append(path)
            os.replace(meta_tmp, meta_path)
            moved.append(meta_path)

            rel = os.path.relpath(path, self.dir)
            duration = str(fields.get("call_duration_sec") or "")
            cur = conn.execute(
                """INSERT INTO uploads (client_ref, received_at, device_id, device_model, phone_number,
                   contact_name, call_direction, call_duration_sec, call_started_at, recorded_at,
                   file_name, stored_path, size, fields_json, sha256,
                   hc_user_id, hc_username, hc_name, hc_email, hc_role)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ref, datetime.now(timezone.utc).isoformat(), fields.get("device_id"),
                    fields.get("device_model"), fields.get("phone_number"), fields.get("contact_name"),
                    fields.get("call_direction"), int(duration) if duration.isdigit() else None,
                    fields.get("call_started_at"), fields.get("recorded_at"), name, rel,
                    file_info["size"], json.dumps(fields, ensure_ascii=False), file_info["sha256"],
                    identity.user_id if identity else None, identity.username if identity else None,
                    identity.full_name if identity else None, identity.email if identity else None,
                    identity.role if identity else None,
                ),
            )
            upload_id = cur.lastrowid
            conn.execute("COMMIT")
        except BaseException:
            # No receipt is sent, so the phone keeps its copy and retries; don't leave half a save.
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            for p in moved:
                _remove(p)
            _remove(tmp_path)
            _remove(meta_tmp)
            raise

        # Make the renames durable before answering. Done after releasing the lock so workers don't
        # queue behind it; the receipt still only leaves once the files are safely on disk.
        fsync_dir(folder)
        for d in new_dirs:  # new day/device folders: their entries in the parent folder too
            fsync_dir(os.path.dirname(d))

        return {
            "status": "ok",
            # The server's id for this call: H-Connect knows the call as CALL-<upload_id>, so the phone
            # can match its own recordings to H-Connect's calls (app 1.6.0+).
            "upload_id": upload_id,
            "stored_as": rel,
            "size": file_info["size"],
            "sha256": file_info["sha256"],
            "metadata_stored_as": os.path.relpath(meta_path, self.dir),
            "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
        }

    def _duplicate_receipt(self, rel, size, sha, upload_id=None) -> dict:
        stored = os.path.join(self.dir, rel)
        if not os.path.exists(stored):
            # Stored copy is gone: give no receipt, so the phone keeps its file.
            return {"status": "duplicate", "upload_id": upload_id, "stored_as": rel, "size": None, "sha256": None}
        if not sha or size is None:  # row from before v1.2
            sha, size = sha256_file(stored), os.path.getsize(stored)
        receipt = {"status": "duplicate", "upload_id": upload_id, "stored_as": rel, "size": size, "sha256": sha}
        meta_path = os.path.splitext(stored)[0] + ".json"
        if os.path.exists(meta_path):
            receipt["metadata_stored_as"] = os.path.relpath(meta_path, self.dir)
            receipt["metadata_sha256"] = sha256_file(meta_path)
        return receipt


def _makedirs(folder: str) -> list:
    """os.makedirs that returns the directories it created (outermost first)."""
    created, d = [], folder
    while not os.path.isdir(d):
        created.append(d)
        d = os.path.dirname(d)
    os.makedirs(folder, exist_ok=True)
    return list(reversed(created))


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
