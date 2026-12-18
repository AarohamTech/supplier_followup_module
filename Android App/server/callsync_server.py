#!/usr/bin/env python3
"""
Call Recording Sync - upload server
===================================

Receives call recordings uploaded by the Call Recording Sync Android app.
Python 3.8+ standard library only: nothing to install.

    python callsync_server.py                       # port 8090, data in ./callsync_data
    python callsync_server.py --port 9000
    python callsync_server.py --public-url https://rec.example.com/upload   # behind a domain / reverse proxy
    python callsync_server.py --cert fullchain.pem --key privkey.pem        # serve HTTPS directly
    python callsync_server.py --new-token                                   # rotate the auth token

    # Publish a new app version (phones update themselves over Wi-Fi). Can run while the server runs.
    python callsync_server.py --publish app-release.apk --notes "What changed"

On start it prints the Upload URL and Auth token to enter in the app.

Each upload is one multipart request carrying two files: part "file" (the recording) and part
"metadata" (a JSON file with the call details). Both are stored side by side.

Storage layout (under --data-dir):
    <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.m4a    the recording
    <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.json   its metadata file, as uploaded
    index.db                                                        SQLite index of every upload
    releases/                                                       published app APKs + latest.json
    server_config.json                                              the auth token (keep private)

Endpoints:
    POST /upload        multipart/form-data upload (Authorization: Bearer <token>)
    GET  /upload        connection test used by the app (needs token)
    GET  /app/latest    newest published app version, JSON (needs token)
    GET  /app/download  the newest APK (needs token; ?token=... also accepted, for phone browsers)
    GET  /health        liveness check (no token)
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import ssl
import sys
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

UPLOAD_PATH = "/upload"
METADATA_PART = "metadata"  # multipart part holding the recording's metadata JSON file
CHUNK = 64 * 1024
MAX_FIELD_BYTES = 64 * 1024
MAX_HEADER_BYTES = 16 * 1024


class BadRequest(Exception):
    pass


# ---------------------------------------------------------------- multipart (streaming)

class LimitedReader:
    """Reads exactly Content-Length bytes from the socket, never more."""

    def __init__(self, f, remaining):
        self.f, self.remaining = f, remaining

    def read(self, n):
        if self.remaining <= 0:
            return b""
        data = self.f.read(min(n, self.remaining))
        if not data:
            raise BadRequest("connection closed before upload finished")
        self.remaining -= len(data)
        return data


def _header_param(header, key):
    m = re.search(r'(?:^|;)\s*' + key + r'="((?:[^"\\]|\\.)*)"', header, re.I)
    if m:
        return re.sub(r"\\(.)", r"\1", m.group(1))
    m = re.search(r'(?:^|;)\s*' + key + r'=([^";\s]+)', header, re.I)
    return m.group(1) if m else None


def parse_multipart(reader, boundary, tmp_dir):
    """
    Streams a multipart/form-data body. Text fields are returned in a dict; the single file part
    is written to a temp file. Returns (fields, file_info | None) where
    file_info = {"name": original filename, "tmp_path": path, "size": bytes}.
    """
    sep = b"\r\n--" + boundary
    buf = b"\r\n"  # lets the very first boundary match `sep`
    fields, file_info, tmp_path = {}, None, None

    def fill():
        nonlocal buf
        chunk = reader.read(CHUNK)
        if not chunk:
            return False
        buf += chunk
        return True

    try:
        # Skip the preamble up to the first boundary.
        while True:
            i = buf.find(sep)
            if i >= 0:
                buf = buf[i + len(sep):]
                break
            buf = buf[-(len(sep) - 1):]
            if not fill():
                raise BadRequest("multipart boundary not found")

        while True:
            while len(buf) < 2:
                if not fill():
                    raise BadRequest("truncated multipart body")
            if buf[:2] == b"--":
                break  # final boundary
            if buf[:2] != b"\r\n":
                raise BadRequest("malformed multipart boundary")
            buf = buf[2:]

            # Part headers
            while True:
                j = buf.find(b"\r\n\r\n")
                if j >= 0:
                    break
                if len(buf) > MAX_HEADER_BYTES or not fill():
                    raise BadRequest("malformed part headers")
            raw_headers = buf[:j].decode("utf-8", "replace")
            buf = buf[j + 4:]
            disposition = ""
            for line in raw_headers.split("\r\n"):
                if line.lower().startswith("content-disposition:"):
                    disposition = line.split(":", 1)[1]
            name = _header_param(disposition, "name")
            filename = _header_param(disposition, "filename")
            if name == METADATA_PART:
                # The metadata JSON file is small: keep it in memory like a form field.
                filename = None

            if filename is not None:
                if file_info is not None:
                    raise BadRequest("only one file per upload")
                tmp_path = os.path.join(tmp_dir, uuid.uuid4().hex + ".part")
                sink = open(tmp_path, "wb")
            else:
                sink = BytesIO()

            # Part body: everything up to the next boundary. The file's SHA-256 is computed as it
            # streams in, so the receipt proves exactly what was written to disk.
            size = 0
            keep = len(sep) - 1
            digest = hashlib.sha256() if filename is not None else None

            def write(data):
                sink.write(data)
                if digest is not None:
                    digest.update(data)

            with sink:
                while True:
                    i = buf.find(sep)
                    if i >= 0:
                        write(buf[:i])
                        size += i
                        buf = buf[i + len(sep):]
                        break
                    if len(buf) > keep:
                        write(buf[:-keep])
                        size += len(buf) - keep
                        buf = buf[-keep:]
                    if filename is None and size > MAX_FIELD_BYTES:
                        raise BadRequest("form field too large")
                    if not fill():
                        raise BadRequest("truncated multipart body")
                if filename is not None:
                    file_info = {"name": filename, "tmp_path": tmp_path, "size": size, "sha256": digest.hexdigest()}
                elif name:
                    fields[name] = sink.getvalue().decode("utf-8", "replace")
        return fields, file_info
    except BaseException:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


# ---------------------------------------------------------------- storage

def safe_filename(name):
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if len(name) > 150:
        root, ext = os.path.splitext(name)
        name = root[: 150 - len(ext)] + ext
    return name or "recording"


def safe_dirname(text, fallback):
    text = re.sub(r"[^\w\-]+", "_", text or "").strip("_")
    return text[:64] or fallback


class Store:
    def __init__(self, data_dir):
        self.dir = os.path.abspath(data_dir)
        self.tmp = os.path.join(self.dir, ".tmp")
        os.makedirs(self.tmp, exist_ok=True)
        for leftover in os.listdir(self.tmp):  # interrupted uploads from a previous run
            os.remove(os.path.join(self.tmp, leftover))
        self.lock = threading.Lock()
        self.db = sqlite3.connect(os.path.join(self.dir, "index.db"), check_same_thread=False)
        self.db.execute(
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
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(uploads)")}
        if "sha256" not in columns:  # added in v1.2: databases from older versions get the column
            self.db.execute("ALTER TABLE uploads ADD COLUMN sha256 TEXT")
        self.db.commit()

    def count(self):
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM uploads").fetchone()[0]

    def save(self, fields, file_info, metadata_bytes=None):
        """Moves the recording into place, writes its metadata file next to it, and indexes both.

        metadata_bytes: the metadata JSON file exactly as uploaded (app v1.2+). Older apps send
        form fields instead; their metadata file is then generated from those fields.
        Returns the receipt: what the server holds, so the phone can verify before deleting."""
        ref = fields.get("client_ref") or uuid.uuid4().hex
        with self.lock:
            row = self.db.execute(
                "SELECT stored_path, size, sha256 FROM uploads WHERE client_ref = ?", (ref,)
            ).fetchone()
            if row:
                os.remove(file_info["tmp_path"])
                rel, size, sha = row
                stored = os.path.join(self.dir, rel)
                if not os.path.exists(stored):
                    # Stored copy is gone: give no receipt, so the phone keeps its file.
                    return {"status": "duplicate", "stored_as": rel, "size": None, "sha256": None}
                if not sha or size is None:  # row from before v1.2
                    sha, size = _sha256_file(stored), os.path.getsize(stored)
                receipt = {"status": "duplicate", "stored_as": rel, "size": size, "sha256": sha}
                meta_path = os.path.splitext(stored)[0] + ".json"
                if os.path.exists(meta_path):
                    receipt["metadata_stored_as"] = os.path.relpath(meta_path, self.dir)
                    receipt["metadata_sha256"] = _sha256_file(meta_path)
                return receipt

            device_dir = safe_dirname(
                f"{fields.get('device_model', '')}_{fields.get('device_id', '')[:8]}", "unknown_device"
            )
            recorded = _parse_time(fields.get("recorded_at")) or datetime.now().astimezone()
            folder = os.path.join(self.dir, device_dir, recorded.strftime("%Y-%m-%d"))
            os.makedirs(folder, exist_ok=True)

            name = safe_filename(fields.get("file_name") or file_info["name"])
            root, ext = os.path.splitext(name)
            path, n = os.path.join(folder, name), 1
            # The recording and its metadata share a base name: "Call X.m4a" + "Call X.json".
            while os.path.exists(path) or os.path.exists(os.path.splitext(path)[0] + ".json"):
                path, n = os.path.join(folder, f"{root}_{n}{ext}"), n + 1
            os.replace(file_info["tmp_path"], path)
            meta_path = os.path.splitext(path)[0] + ".json"
            if metadata_bytes is None:
                metadata_bytes = json.dumps(fields, indent=2, ensure_ascii=False).encode("utf-8")
            with open(meta_path, "wb") as f:
                f.write(metadata_bytes)

            rel = os.path.relpath(path, self.dir)
            duration = fields.get("call_duration_sec")
            self.db.execute(
                """INSERT INTO uploads (client_ref, received_at, device_id, device_model, phone_number,
                   contact_name, call_direction, call_duration_sec, call_started_at, recorded_at,
                   file_name, stored_path, size, fields_json, sha256)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ref, datetime.now(timezone.utc).isoformat(), fields.get("device_id"),
                    fields.get("device_model"), fields.get("phone_number"), fields.get("contact_name"),
                    fields.get("call_direction"), int(duration) if (duration or "").isdigit() else None,
                    fields.get("call_started_at"), fields.get("recorded_at"), name, rel,
                    file_info["size"], json.dumps(fields, ensure_ascii=False), file_info["sha256"],
                ),
            )
            self.db.commit()
            return {
                "status": "ok",
                "stored_as": rel,
                "size": file_info["size"],
                "sha256": file_info["sha256"],
                "metadata_stored_as": os.path.relpath(meta_path, self.dir),
                "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
            }


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------- app releases

def releases_dir(data_dir):
    return os.path.join(data_dir, "releases")


def latest_release(data_dir):
    """Returns the published release metadata, or None. Re-read on each request, so a
    --publish run from another terminal takes effect without restarting the server."""
    path = os.path.join(releases_dir(data_dir), "latest.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        rel = json.load(f)
    return rel if os.path.exists(os.path.join(releases_dir(data_dir), rel["file"])) else None


def publish_release(data_dir, apk, version_code, version_name, notes):
    if not os.path.isfile(apk):
        sys.exit(f"APK not found: {apk}")
    # Gradle writes output-metadata.json next to the APK; use it when versions are not given.
    meta_path = os.path.join(os.path.dirname(os.path.abspath(apk)), "output-metadata.json")
    if os.path.exists(meta_path) and (version_code is None or not version_name):
        with open(meta_path, encoding="utf-8") as f:
            element = json.load(f)["elements"][0]
        version_code = version_code if version_code is not None else element.get("versionCode")
        version_name = version_name or element.get("versionName")
    if version_code is None:
        sys.exit("Could not determine the version. Pass --version-code and --version-name.")
    version_name = version_name or str(version_code)

    current = latest_release(data_dir)
    if current and int(version_code) <= int(current["versionCode"]):
        sys.exit(f"versionCode {version_code} is not newer than the published "
                 f"{current['versionCode']} ({current['versionName']}). Bump versionCode in app/build.gradle.kts.")

    os.makedirs(releases_dir(data_dir), exist_ok=True)
    file_name = f"CallRecordingSync-{version_name}-{version_code}.apk"
    dest = os.path.join(releases_dir(data_dir), file_name)
    shutil.copyfile(apk, dest)
    sha = hashlib.sha256()
    with open(dest, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            sha.update(chunk)
    rel = {
        "versionCode": int(version_code),
        "versionName": version_name,
        "notes": notes or "",
        "size": os.path.getsize(dest),
        "sha256": sha.hexdigest(),
        "file": file_name,
        "publishedAt": datetime.now(timezone.utc).isoformat(),
    }
    tmp = os.path.join(releases_dir(data_dir), "latest.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rel, f, indent=2, ensure_ascii=False)
    os.replace(tmp, os.path.join(releases_dir(data_dir), "latest.json"))
    print(f"Published version {version_name} ({version_code}), {rel['size'] // 1024} KB")
    print("Phones will offer the update next time the app opens or within a few hours.")


def _parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "CallSyncServer/1.0"
    # HTTP/1.1 keep-alive: the client closes the connection after reading Content-Length bytes.
    # With HTTP/1.0 the server closes right after writing, which on some networks (e.g. the Android
    # emulator's NAT) resets the connection and truncates large downloads such as the APK.
    # Every response below sends Content-Length, which HTTP/1.1 requires.
    protocol_version = "HTTP/1.1"
    timeout = 300  # seconds of socket inactivity before a stalled or idle client is dropped

    store = None  # type: Store
    token = ""
    max_bytes = 0

    def log_message(self, fmt, *args):  # quiet default access log; we print our own lines
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _reject(self, code, message):
        # Read (and discard) a not-yet-read upload body first: closing a socket with unread data
        # makes the OS reset the connection, and the client would never see this error response.
        self._drain_body()
        self.close_connection = True  # never reuse a connection after an error
        log(f"{self.client_address[0]}  {code} {message}")
        self._send(code, {"error": message})

    def _drain_body(self, limit=64 * 1024 * 1024):
        if self.command != "POST" or getattr(self, "_body_handled", False):
            return
        self._body_handled = True
        try:
            remaining = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return
        if remaining <= 0 or remaining > limit:
            return
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except (OSError, socket.timeout):
            pass

    def handle_expect_100(self):
        """Clients that send 'Expect: 100-continue' (e.g. curl) are refused before they upload."""
        if self.command == "POST" and self._path() == UPLOAD_PATH and not self._authorized():
            self._body_handled = True  # the client will not send the body
            self._reject(401, "invalid or missing token")
            return False
        return super().handle_expect_100()

    def _authorized(self):
        expected = f"Bearer {self.token}".encode()
        return hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected)

    def _query_token_ok(self):
        token = parse_qs(urlsplit(self.path).query).get("token", [""])[0]
        return hmac.compare_digest(token.encode(), self.token.encode())

    def _path(self):
        return self.path.split("?", 1)[0].rstrip("/") or "/"

    def _send_latest(self):
        if not self._authorized():
            return self._reject(401, "invalid or missing token (update check)")
        rel = latest_release(self.store.dir)
        if not rel:
            return self._send(404, {"error": "no release published"})
        self._send(200, {k: rel[k] for k in ("versionCode", "versionName", "notes", "size", "sha256", "publishedAt")})

    def _send_apk(self):
        if not (self._authorized() or self._query_token_ok()):
            return self._reject(401, "invalid or missing token (app download)")
        rel = latest_release(self.store.dir)
        if not rel:
            return self._send(404, {"error": "no release published"})
        path = os.path.join(releases_dir(self.store.dir), rel["file"])
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.android.package-archive")
        self.send_header("Content-Length", str(os.path.getsize(path)))
        self.send_header("Content-Disposition", f'attachment; filename="{rel["file"]}"')
        self.end_headers()
        try:
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile, CHUNK)
            log(f"{self.client_address[0]}  app download v{rel['versionName']} ({rel['versionCode']})")
        except (OSError, socket.timeout) as e:
            self.close_connection = True
            log(f"{self.client_address[0]}  app download aborted: {e}")

    def do_GET(self):
        path = self._path()
        if path == "/health":
            return self._send(200, {"status": "ok"})
        if path == "/app/latest":
            return self._send_latest()
        if path == "/app/download":
            return self._send_apk()
        if path != UPLOAD_PATH:
            return self._send(404, {"error": "not found"})
        if not self._authorized():
            return self._reject(401, "invalid or missing token (connection test)")
        log(f"{self.client_address[0]}  connection test OK")
        self._send(200, {"status": "ok", "recordings": self.store.count()})

    def do_POST(self):
        if self._path() != UPLOAD_PATH:
            return self._reject(404, "not found")
        if not self._authorized():
            return self._reject(401, "invalid or missing token")
        ctype = self.headers.get("Content-Type", "")
        m = re.search(r'boundary="?([^";]+)"?', ctype)
        if not ctype.lower().startswith("multipart/form-data") or not m:
            return self._reject(400, "expected multipart/form-data")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return self._reject(411, "Content-Length required")
        if length > self.max_bytes:
            return self._reject(413, f"upload larger than {self.max_bytes // (1024 * 1024)} MB")

        self._body_handled = True  # from here on the body is consumed (or the connection dropped)
        try:
            reader = LimitedReader(self.rfile, length)
            fields, file_info = parse_multipart(reader, m.group(1).encode(), self.store.tmp)
        except BadRequest as e:
            return self._reject(400, str(e))
        except (OSError, socket.timeout) as e:
            self.close_connection = True
            log(f"{self.client_address[0]}  upload aborted: {e}")
            return
        if file_info is None:
            return self._reject(400, "missing 'file' part")

        # App v1.2+ sends the metadata as a separate JSON file (part "metadata"); older versions
        # send form fields. Merge the JSON over the fields so both work the same from here on.
        metadata_bytes = None
        if METADATA_PART in fields:
            raw = fields.pop(METADATA_PART)
            try:
                meta = json.loads(raw)
                if not isinstance(meta, dict):
                    raise ValueError("not an object")
            except ValueError:
                os.remove(file_info["tmp_path"])
                return self._reject(400, "metadata file is not a JSON object")
            metadata_bytes = raw.encode("utf-8")
            fields.update({k: ("" if v is None else str(v)) for k, v in meta.items()})

        # The app sends the SHA-256 of its local file; refuse anything that arrived damaged.
        client_sha = (fields.get("sha256") or "").strip().lower()
        if client_sha and client_sha != file_info["sha256"]:
            os.remove(file_info["tmp_path"])
            return self._reject(422, "checksum mismatch: file was damaged in transit, please retry")

        receipt = self.store.save(fields, file_info, metadata_bytes)
        who = " ".join(x for x in (fields.get("contact_name"), fields.get("phone_number")) if x)
        extra = f"  {fields.get('call_direction', '')} {fields.get('call_duration_sec', '?')}s" if who else ""
        log(f"{self.client_address[0]}  {'SAVED' if receipt['status'] == 'ok' else 'DUPLICATE'}  "
            f"{receipt['stored_as']}  ({file_info['size'] // 1024} KB) + metadata"
            f"{'  ' + who if who else ''}{extra}")
        # Receipt: what the server holds. The app deletes its copy only if every value matches.
        self._send(200, receipt)


# ---------------------------------------------------------------- startup

def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_token(data_dir, cli_token, rotate):
    """CLI/env token wins; otherwise reuse the saved one, generating it on first run."""
    cfg_path = os.path.join(data_dir, "server_config.json")
    cfg = {}
    if os.path.exists(cfg_path):
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
    token = cli_token or os.environ.get("CALLSYNC_TOKEN") or ("" if rotate else cfg.get("token", ""))
    if not token:
        token = secrets.token_urlsafe(24)
    if cfg.get("token") != token:
        cfg["token"] = token
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        try:
            os.chmod(cfg_path, 0o600)
        except OSError:
            pass
    return token


def local_addresses():
    ips = []
    try:  # the address of the interface that routes to the internet (no packet is sent)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ips.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        ips += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    seen, result = set(), []
    for ip in ips:
        if ip not in seen and not ip.startswith(("127.", "169.254.")):
            seen.add(ip)
            result.append(ip)
    return result or ["127.0.0.1"]


def main():
    for stream in (sys.stdout, sys.stderr):  # contact names may not be ASCII; never crash on print
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:  # redirected to a log file: keep names readable
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    script_dir = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description="Upload server for the Call Recording Sync Android app")
    p.add_argument("--host", default="0.0.0.0", help="interface to listen on (default: all)")
    p.add_argument("--port", type=int, default=8090, help="port to listen on (default: 8090)")
    p.add_argument("--data-dir", default=os.path.join(script_dir, "callsync_data"), help="where recordings are stored")
    p.add_argument("--token", help="use this auth token instead of the saved/generated one")
    p.add_argument("--new-token", action="store_true", help="generate a fresh token (phones must be updated)")
    p.add_argument("--cert", help="TLS certificate (PEM) to serve HTTPS")
    p.add_argument("--key", help="TLS private key (PEM) to serve HTTPS")
    p.add_argument("--public-url", help="URL phones should use, if behind a domain or reverse proxy")
    p.add_argument("--max-mb", type=int, default=500, help="largest accepted upload in MB (default: 500)")
    p.add_argument("--publish", metavar="APK", help="publish this APK as the latest app version, then exit")
    p.add_argument("--version-code", type=int, help="with --publish: versionCode (read from output-metadata.json if omitted)")
    p.add_argument("--version-name", help="with --publish: versionName (read from output-metadata.json if omitted)")
    p.add_argument("--notes", default="", help="with --publish: release notes shown in the app")
    args = p.parse_args()

    if bool(args.cert) != bool(args.key):
        p.error("--cert and --key must be given together")

    if args.publish:
        data_dir = os.path.abspath(args.data_dir)
        os.makedirs(data_dir, exist_ok=True)
        publish_release(data_dir, args.publish, args.version_code, args.version_name, args.notes)
        return

    store = Store(args.data_dir)
    Handler.store = store
    Handler.token = load_token(store.dir, args.token, args.new_token)
    Handler.max_bytes = args.max_mb * 1024 * 1024

    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        sys.exit(f"Cannot listen on port {args.port}: {e}\nTry another port, e.g. --port 9000")
    httpd.daemon_threads = True

    scheme = "http"
    if args.cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert, args.key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"

    if args.public_url:
        urls = [args.public_url]
    elif args.host not in ("0.0.0.0", ""):
        urls = [f"{scheme}://{args.host}:{args.port}{UPLOAD_PATH}"]
    else:
        urls = [f"{scheme}://{ip}:{args.port}{UPLOAD_PATH}" for ip in local_addresses()]

    line = "=" * 66
    print(line)
    print(" Call Recording Sync server is running")
    print(f" Listening on   : {args.host}:{args.port} ({scheme.upper()})")
    print(f" Recordings in  : {store.dir}")
    print(f" Received so far: {store.count()}")
    if scheme == "http":
        print(" Note: plain HTTP. Use HTTPS (--cert/--key or a reverse proxy) outside your LAN.")
    print(" Press Ctrl+C to stop.")
    rel = latest_release(store.dir)
    print("-" * 66)
    if rel:
        base = urls[0][: -len(UPLOAD_PATH)] if urls[0].endswith(UPLOAD_PATH) else urls[0].rstrip("/")
        print(f" App release    : {rel['versionName']} ({rel['versionCode']})")
        print(" Install on a new phone (open in its browser):")
        print(f"   {base}/app/download?token={Handler.token}")
    else:
        print(" App release    : none published (see --publish)")
    print("-" * 66)
    print(" Enter these in the app (Server card):")
    print()
    print(f"   Upload URL : {urls[0]}")
    for other in urls[1:]:
        print(f"                (or {other})")
    print(f"   Auth token : {Handler.token}")
    print(line, flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
