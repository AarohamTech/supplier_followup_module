# Call Recording Sync server

FastAPI server that receives call recordings from the Android app, stores them with their metadata,
and serves app updates. Package: [callsync/](callsync/).

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt      # exact tested versions (or requirements.txt)
.venv/bin/python -m callsync serve                   # port 8090, 4 workers, data in ./callsync_data
```

On start it prints the Upload URL and Auth token to enter in the app (Server card).

| Command | What it does |
|---|---|
| `python -m callsync serve --port 8090 --workers 4` | run the server |
| `python -m callsync serve --public-url https://callsync.example.com/upload` | behind Cloudflare Tunnel / a proxy |
| `python -m callsync serve --docs` | also serve interactive API docs at `/docs` (off by default) |
| `python -m callsync publish app-release.apk --notes "..."` | publish an app update (no restart needed) |
| `python -m callsync token [--new]` | show / rotate the token (restart after rotating; update every phone) |

All commands take `--data-dir` (default `./callsync_data`).

## Production (Harmony server)

Runs as a systemd **user** service: [deploy/callsync.service](deploy/callsync.service), installed at
`~/.config/systemd/user/callsync.service`, code in `~/callsync`, venv in `~/callsync/.venv`.

```bash
systemctl --user restart callsync          # after updating the code
journalctl --user -u callsync -f           # live log: one line per upload
```

Updating the code: copy `callsync/` (and `requirements*.txt` if changed) to `~/callsync/`, then restart.
A restart lets uploads in progress finish (up to 60 s); phones retry anything cut off.

## API

| Endpoint | Auth | Purpose |
|---|---|---|
| `POST /upload` | Bearer token | recording (part `file`) + metadata JSON file (part `metadata`); app v1.1 sends form fields instead |
| `GET /upload` | Bearer token | connection test ("Test connection" in the app) |
| `GET /app/latest` | Bearer token | newest published app version |
| `GET /app/download` | Bearer token or `?token=` | the newest APK |
| `GET /health` | none | 200 when the database works and the disk is not full, else 503 |

Errors are JSON `{"error": "..."}`. The receipt for an upload is
`{"status": "ok"|"duplicate", "stored_as", "size", "sha256", "metadata_stored_as", "metadata_sha256"}`.
The app deletes its copy only when size and both SHA-256 values match what it sent.

| Status | Meaning | App does |
|---|---|---|
| 200 | stored (or already stored: `duplicate`) | verifies receipt, then deletes its copy |
| 400 / 413 | malformed / too large | marks failed, retries a few times |
| 401 | wrong token | marks failed |
| 408 | phone stopped sending | retries later |
| 422 | checksum mismatch (damaged in transit) | retries |
| 503 + `Retry-After` | busy, or disk nearly full | keeps the file, retries later |

## Reliability

- **Idempotent:** every upload carries `client_ref`. A retry of something already stored returns
  `duplicate` with the same receipt; it is never stored twice, even when two copies arrive at once.
- **Durable before receipt:** recording and metadata are fsynced, renamed into place and indexed
  (SQLite, `synchronous=FULL`) before the receipt is sent, so a power cut after the phone deleted its
  copy cannot lose the recording.
- **Streaming:** uploads go straight to disk with the SHA-256 computed on the way; memory stays flat.
- **Back-pressure:** 200 uploads in progress per worker (`--max-uploads-per-worker`); below 2 GB free
  disk (`--min-free-mb`) uploads are refused with 503 so phones keep their recordings.
- **Stalled phones** are dropped after 120 s of silence (`--idle-timeout`).
- **Several workers** share the data folder safely: saves are serialised by SQLite's write lock (WAL mode).

Load test (Harmony server, 4 workers), [tools/loadtest.py](tools/loadtest.py) simulating phones exactly
like the app:

| Test | Result |
|---|---|
| 200 phones at once × 5 recordings of 600 KB | 1000/1000 receipts verified, ~72 uploads/s, median 0.05 s |
| 200 phones at once × 2 recordings of 5 MB | 400/400 verified, ~250 MB/s |
| 200 retries of stored uploads, all at once | 200/200 `duplicate`, nothing stored twice |
| server stopped mid-test | every saved file intact and indexed; cut-off uploads get no receipt, so phones retry |

Run it against a test instance with its own data folder, never against production data:

```bash
.venv/bin/python -m callsync serve --port 8095 --data-dir /tmp/lt --token TEST &
.venv/bin/pip install httpx && .venv/bin/python tools/loadtest.py http://127.0.0.1:8095/upload TEST --phones 200
```

## Storage layout

```
callsync_data/
  <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.m4a    recording
  <device model>_<device id>/<YYYY-MM-DD>/Call X_261208.json   its metadata, as uploaded
  index.db             SQLite index of every upload
  releases/            published APKs + latest.json
  server_config.json   the auth token (keep private)
```

## Old server

`callsync_server.py` is the previous standard-library server (same API, same data folder). It is kept
only as a fallback: point `ExecStart` back at it to roll back.
