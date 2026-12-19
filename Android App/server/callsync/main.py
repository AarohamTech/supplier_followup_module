"""FastAPI app: the HTTP API between the Android app and the server.

Endpoints (unchanged from the old server, so every app version keeps working):
    POST /upload        recording + metadata, multipart/form-data   (Authorization: Bearer <token>)
    GET  /upload        connection test used by the app's "Test connection" button   (token)
    GET  /app/latest    newest published app version, JSON   (token)
    GET  /app/download  the newest APK   (token header, or ?token=... for phone browsers)
    GET  /me/recordings/{upload_id}  the caller's own recording, for playback (H-Connect token)
    GET  /me/calls[/{upload_id}]     the caller's own calls: transcript, summary, AI tasks (H-Connect token)
    DELETE /me/calls/{upload_id}     delete one of the caller's own calls: recording, metadata, analysis
    GET  /get           public download page for the latest app version; /get/app.apk the APK   (no token)
    GET  /health        liveness + readiness: database reachable and disk not full   (no token)

Token: the phone user's H-Connect sign-in token (app 1.3.0+), checked with H-Connect (hconnect.py),
so each upload is stored with its H-Connect user. The old shared token is still accepted for uploads
while CALLSYNC_ALLOW_SHARED_TOKEN=1 (rollout), and always for app updates.

Errors are JSON {"error": "..."}. Status codes the app relies on:
    200  receipt {"status": "ok"|"duplicate", "size", "sha256", "metadata_sha256", ...}
    401  token missing/expired   403  account type may not upload (app 1.3.0+: sign in again)
    400  malformed upload        413  too large
    422  checksum mismatch (damaged in transit: the app retries)
    503  busy, disk nearly full, or H-Connect unreachable, with Retry-After (the app keeps the file
         and retries later)
"""
import asyncio
import hmac
import json
import logging
import os
import shutil

import httpx
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from python_multipart.multipart import parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect

from . import __version__
from .config import get_settings
from .hconnect import HConnectUnavailable, Identity, Rejected, Verifier
from .releases import PUBLIC_FIELDS, latest_release, releases_dir
from .storage import Store, parse_time
from datetime import datetime, timedelta, timezone
from .upload_parser import METADATA_PART, BadUpload, UploadParser

log = logging.getLogger("callsync")
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("[%(asctime)s] %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

settings = get_settings()
store = Store(settings.data_dir)
verifier = Verifier(settings.hconnect_url) if settings.hconnect_url else None
DRAIN_LIMIT = 64 * 1024 * 1024


class _Load:
    active_uploads = 0


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await run_in_threadpool(store.init)
    await run_in_threadpool(store.clean_tmp)
    log.info(f"worker {os.getpid()} ready (callsync {__version__})")
    yield
    if verifier:
        await verifier.close()


app = FastAPI(
    title="Call Recording Sync",
    version=__version__,
    lifespan=lifespan,
    docs_url="/docs" if settings.docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.docs else None,
)


# ---------------------------------------------------------------------------- plumbing

@app.middleware("http")
async def strip_trailing_slash(request: Request, call_next):
    """'/upload/' works like '/upload' (the old server accepted both)."""
    path = request.scope["path"]
    if len(path) > 1 and path.endswith("/"):
        request.scope["path"] = path.rstrip("/") or "/"
    return await call_next(request)


@app.exception_handler(StarletteHTTPException)
async def http_error(_request: Request, exc: StarletteHTTPException):
    message = "not found" if exc.status_code == 404 else str(exc.detail)
    return JSONResponse({"error": message}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.exception(f"{client_ip(request)}  500 on {request.method} {request.url.path}")
    return JSONResponse({"error": "internal server error"}, status_code=500)


def client_ip(request: Request) -> str:
    """The phone's address. Behind Cloudflare Tunnel every request comes from cloudflared on this
    machine; Cloudflare then puts the real address in CF-Connecting-IP (trusted only from localhost)."""
    peer = request.client.host if request.client else "?"
    if peer in ("127.0.0.1", "::1"):
        return request.headers.get("cf-connecting-ip") or request.headers.get("x-real-ip") or peer
    return peer


def _token_ok(value: str) -> bool:
    return hmac.compare_digest(value.encode(), settings.token.encode())


def _bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[len("Bearer "):].strip() if header.startswith("Bearer ") else ""


SHARED = "shared-token"  # caller used the old shared token: no H-Connect user attached


async def authenticate(request: Request, token: str = "", for_updates: bool = False):
    """Who is calling: (Identity, None) for an H-Connect sign-in, (SHARED, None) for the old shared
    token, or (None, error response). H-Connect unreachable -> 503, so phones retry instead of
    signing their users out."""
    token = token or _bearer(request)
    if not token:
        return None, error(request, 401, "missing token")
    if (settings.allow_shared_token or for_updates) and _token_ok(token):
        return SHARED, None
    if verifier is None:
        return None, error(request, 401, "invalid token")
    try:
        result = await verifier.verify(token)
    except HConnectUnavailable as e:
        log.warning(f"{client_ip(request)}  cannot check H-Connect sign-in: {e}")
        return None, error(request, 503, "can't check your H-Connect sign-in right now; the phone will retry", 60)
    if isinstance(result, Rejected):
        return None, error(request, result.status, result.reason)
    return result, None


def error(request: Request, status: int, message: str, retry_after: int = 0) -> JSONResponse:
    log.info(f"{client_ip(request)}  {status} {message}")
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse({"error": message}, status_code=status, headers=headers)


async def drain(request: Request) -> None:
    """Reads and discards an upload body we are refusing. Answering before the phone finished
    sending makes the connection reset, and the phone would never see the error message."""
    total = 0
    try:
        stream = request.stream().__aiter__()
        while total <= DRAIN_LIMIT:
            chunk = await asyncio.wait_for(stream.__anext__(), 15)
            total += len(chunk)
    except (StopAsyncIteration, asyncio.TimeoutError, ClientDisconnect):
        pass


# ---------------------------------------------------------------------------- endpoints

@app.get("/health")
async def health():
    try:
        await run_in_threadpool(store.ping)
    except Exception as e:
        log.error(f"health: database error: {e}")
        return JSONResponse({"status": "error", "error": "database unavailable"}, status_code=503)
    if shutil.disk_usage(settings.data_dir).free < settings.min_free_bytes:
        return JSONResponse({"status": "error", "error": "disk nearly full"}, status_code=503)
    return {"status": "ok"}


@app.get("/upload")
async def connection_test(request: Request):
    caller, refused = await authenticate(request)
    if refused:
        return refused
    count = await run_in_threadpool(store.count)
    user = caller.label if isinstance(caller, Identity) else None
    log.info(f"{client_ip(request)}  connection test OK{' (' + user + ')' if user else ''}")
    return {"status": "ok", "recordings": count, "user": user}


@app.post("/upload")
async def upload(request: Request):
    caller, refused = await authenticate(request)
    if refused:
        await drain(request)
        return refused
    identity = caller if isinstance(caller, Identity) else None

    content_type = request.headers.get("content-type", "")
    _, options = parse_options_header(content_type)
    boundary = options.get(b"boundary")
    if not content_type.lower().startswith("multipart/form-data") or not boundary:
        await drain(request)
        return error(request, 400, "expected multipart/form-data")

    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > settings.max_upload_bytes:
        return error(request, 413, f"upload larger than {settings.max_upload_bytes // (1024 * 1024)} MB")

    # Back-pressure. 503 + Retry-After: the phone keeps the recording and tries again later.
    if shutil.disk_usage(settings.data_dir).free < settings.min_free_bytes:
        log.error("DISK NEARLY FULL: refusing uploads until space is freed")
        return error(request, 503, "server storage is nearly full; the phone will retry later", 600)
    if _Load.active_uploads >= settings.max_uploads_per_worker:
        return error(request, 503, "server busy; the phone will retry shortly", 30)

    _Load.active_uploads += 1
    parser = UploadParser(boundary, store.tmp)
    try:
        return await _receive(request, parser, identity)
    finally:
        parser.discard()
        _Load.active_uploads -= 1


OLD_APP_BEFORE = (1, 7, 5)          # versions before this may upload old recordings
OLD_APP_MAX_AGE = timedelta(days=2)  # ...so from them, only recordings up to this old are accepted


def _version(text: str) -> tuple:
    try:
        return tuple(int(x) for x in (text or "").strip().split(".")[:3])
    except ValueError:
        return ()


def _old_recording_from_old_app(fields: dict) -> str:
    """Reason to refuse, or "" to accept. Only apps older than 1.7.5 (no version = very old app)."""
    if _version(fields.get("app_version", "")) >= OLD_APP_BEFORE:
        return ""
    when = parse_time(fields.get("recorded_at")) or parse_time(fields.get("call_started_at"))
    if when is None:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - when <= OLD_APP_MAX_AGE:
        return ""
    return "recording is more than 2 days old: update the app (only recent calls are uploaded)"


async def _receive(request: Request, parser: UploadParser, identity):
    ip = client_ip(request)
    total = 0
    try:
        stream = request.stream().__aiter__()
        while True:
            try:
                chunk = await asyncio.wait_for(stream.__anext__(), settings.idle_timeout_sec)
            except StopAsyncIteration:
                break
            total += len(chunk)
            if total > settings.max_upload_bytes:
                return error(request, 413, f"upload larger than {settings.max_upload_bytes // (1024 * 1024)} MB")
            parser.write(chunk)
        parser.finish()
    except BadUpload as e:
        return error(request, 400, str(e))
    except asyncio.TimeoutError:
        log.info(f"{ip}  upload dropped: nothing received for {settings.idle_timeout_sec}s")
        return error(request, 408, "upload stalled")
    except ClientDisconnect:
        log.info(f"{ip}  upload aborted by the phone (connection lost after {total // 1024} KB)")
        return JSONResponse({"error": "client disconnected"}, status_code=400)

    if parser.file_info is None:
        return error(request, 400, "missing 'file' part")
    fields = parser.fields

    # App v1.2+ sends the metadata as a separate JSON file (part "metadata"); older versions send
    # form fields. Merge the JSON over the fields so both work the same from here on.
    metadata_bytes = None
    if METADATA_PART in fields:
        raw = fields.pop(METADATA_PART)
        try:
            meta = json.loads(raw)
            if not isinstance(meta, dict):
                raise ValueError("not an object")
        except ValueError:
            return error(request, 400, "metadata file is not a JSON object")
        metadata_bytes = raw.encode("utf-8")
        fields.update({k: ("" if v is None else str(v)) for k, v in meta.items()})

    # The app sends the SHA-256 of its local file; refuse anything that arrived damaged.
    file_info = parser.file_info
    client_sha = (fields.get("sha256") or "").strip().lower()
    if client_sha and client_sha != file_info["sha256"]:
        return error(request, 422, "checksum mismatch: file was damaged in transit, please retry")

    # App versions before 1.7.5 could upload a phone's whole recording history. Refuse their old
    # recordings: 422 is final for the phone (it keeps the file, stops retrying, deletes nothing).
    too_old = _old_recording_from_old_app(fields)
    if too_old:
        return error(request, 422, too_old)

    receipt = await run_in_threadpool(store.save, fields, parser.take_file(), metadata_bytes, identity)

    who = " ".join(x for x in (fields.get("contact_name"), fields.get("phone_number")) if x)
    extra = f"  {fields.get('call_direction', '')} {fields.get('call_duration_sec', '?')}s" if who else ""
    owner = f"  [{identity.label}]" if identity else "  [shared token]"
    log.info(
        f"{ip}  {'SAVED' if receipt['status'] == 'ok' else 'DUPLICATE'}  {receipt['stored_as']}  "
        f"({file_info['size'] // 1024} KB) + metadata{'  ' + who if who else ''}{extra}{owner}"
    )
    # Receipt: what the server holds. The app deletes its copy only if every value matches.
    return receipt


#  ---------------------------------------------------------------------------- internal API
#  For the other services (the pipeline), never for phones. Off unless CALLSYNC_SERVICE_TOKEN is set.

def _service_ok(request: Request) -> bool:
    # Never through the public Cloudflare tunnel: Cloudflare adds cf-ray to everything it forwards.
    if "cf-ray" in request.headers:
        return False
    return bool(settings.service_token) and hmac.compare_digest(
        _bearer(request).encode(), settings.service_token.encode())


@app.get("/internal/v1/uploads")
async def internal_uploads(request: Request, after: int = 0, limit: int = 100, wait: int = 0):
    """New uploads after a given id, oldest first, with call details and the verified H-Connect user.

    wait=N (seconds, max 30): long poll. When nothing is new, the answer is held until an upload
    arrives or N seconds pass, so the pipeline learns of a call at once without asking every few
    seconds. Checked against the local database once a second (any worker may have stored it)."""
    if not _service_ok(request):
        return error(request, 401, "service token required")
    after, limit = max(0, after), max(1, min(limit, 500))
    deadline = asyncio.get_running_loop().time() + max(0, min(wait, 30))
    while True:
        rows = await run_in_threadpool(store.uploads_after, after, limit)
        if rows or asyncio.get_running_loop().time() >= deadline or await request.is_disconnected():
            return {"uploads": rows}
        await asyncio.sleep(1)


@app.get("/internal/v1/uploads/{upload_id}")
async def internal_upload(request: Request, upload_id: int):
    if not _service_ok(request):
        return error(request, 401, "service token required")
    row = await run_in_threadpool(store.upload, upload_id)
    return row if row else JSONResponse({"error": "no such upload"}, status_code=404)


@app.get("/internal/v1/uploads/{upload_id}/recording")
async def internal_recording(request: Request, upload_id: int):
    """The recording file itself, streamed."""
    if not _service_ok(request):
        return error(request, 401, "service token required")
    row = await run_in_threadpool(store.upload, upload_id)
    path = os.path.join(store.dir, row["stored_path"]) if row else None
    if not path or not os.path.isfile(path):
        return JSONResponse({"error": "recording not found"}, status_code=404)
    return FileResponse(path, media_type="application/octet-stream", filename=row["file_name"])


@app.get("/me/recordings/{upload_id}")
async def my_recording(request: Request, upload_id: int):
    """A signed-in user's own recording, for playback in the app (Call details) after the phone's copy
    was deleted. Only the H-Connect user who uploaded it gets it; anyone else gets 404, so the id of
    someone else's call reveals nothing. Range requests are supported (seeking)."""
    caller, refused = await authenticate(request)
    if refused:
        return refused
    if caller is SHARED:
        return error(request, 403, "sign in to H-Connect to play recordings")
    row = await run_in_threadpool(store.upload, upload_id)
    owner = (row or {}).get("user") or {}
    path = os.path.join(store.dir, row["stored_path"]) if row else None
    if not row or owner.get("id") != caller.user_id or not os.path.isfile(path):
        return JSONResponse({"error": "recording not found"}, status_code=404)
    log.info(f"{client_ip(request)}  playback upload {upload_id} by user {caller.user_id}")
    return FileResponse(path, media_type="audio/mp4")


#  ---------------------------------------------------------------------------- the user's own calls
#  Transcript, summary and AI tasks for the app's Calls page, read from the pipeline. Used by the app
#  while H-Connect's /api/me/calls is not available. Same JSON shape as H-Connect's, plus
#  "source": "callsync" (its tasks are suggestions: ticked in H-Connect, not here).

PIPELINE_URL = os.environ.get("CALLSYNC_PIPELINE_URL", "").rstrip("/")


async def _pipeline_view(client, upload_id: int):
    if not PIPELINE_URL or not settings.service_token:
        return None
    try:
        r = await client.get(f"{PIPELINE_URL}/v1/calls/{upload_id}",
                             headers={"Authorization": f"Bearer {settings.service_token}"}, timeout=10)
        return r.json() if r.status_code == 200 else None
    except Exception:   # pipeline down: the call is shown without its analysis
        return None


def _turns(transcript: dict, analysis: dict) -> list:
    roles = {s.get("label"): s.get("role") for s in (analysis.get("speakers") or []) if isinstance(s, dict)}
    out = []
    for seg in transcript.get("segments") or []:
        label, text = seg.get("speaker"), str(seg.get("text") or "").strip()
        if not label or not text:
            continue
        if out and out[-1]["speaker"] == label:
            out[-1]["text"] += " " + text
        else:
            out.append({"speaker": label, "role": roles.get(label) or "unknown",
                        "start": round(float(seg.get("start", 0)), 2), "text": text})
    return out


def _app_call(row: dict, view, full: bool) -> dict:
    call, view = row.get("call") or {}, view or {}
    analysis, transcript = view.get("analysis") or {}, view.get("transcribe") or {}
    tasks = analysis.get("tasks") or []
    stages = view.get("stages") or {}
    out = {
        "id": row["id"], "external_ref": f"CALL-{row['id']}", "source": "callsync",
        "contact_name": call.get("contact_name"), "phone_number": call.get("phone_number"),
        "direction": call.get("call_direction"),
        "started_at": call.get("call_started_at") or call.get("recorded_at") or row.get("received_at"),
        "duration_sec": transcript.get("duration_sec") or call.get("call_duration_sec"),
        "summary": analysis.get("summary"), "task_count": len(tasks),
        "status": "ready" if (stages.get("analysis") or {}).get("status") == "done" else "processing",
    }
    if full:
        out.update({
            "contact_mood": analysis.get("contact_mood"), "complaint": bool(analysis.get("complaint")),
            "escalation_risk": analysis.get("escalation_risk"),
            "transcript": {"text": transcript.get("text"), "turns": _turns(transcript, analysis)},
            "tasks": [{"id": i + 1, "title": t.get("title"), "description": t.get("description"),
                       "due_date": t.get("due_date"), "priority": str(t.get("priority") or "medium").upper(),
                       "status": "TODO", "task_source": "CALL"} for i, t in enumerate(tasks)],
        })
    return out


async def _own_call_rows(request: Request):
    caller, refused = await authenticate(request)
    if refused:
        return None, refused
    if caller is SHARED:
        return None, error(request, 403, "sign in to H-Connect to see your calls")
    return caller, None


@app.get("/me/calls")
async def my_calls(request: Request, limit: int = 100):
    caller, refused = await _own_call_rows(request)
    if refused:
        return refused
    rows = await run_in_threadpool(store.uploads_for_user, caller.user_id, max(1, min(limit, 200)))
    async with httpx.AsyncClient() as client:
        views = await asyncio.gather(*(_pipeline_view(client, r["id"]) for r in rows))
    return [_app_call(r, v, full=False) for r, v in zip(rows, views)]


@app.get("/me/calls/{upload_id}")
async def my_call(request: Request, upload_id: int):
    """One of the caller's own calls in full. Anyone else's id gets 404, like recordings."""
    caller, refused = await _own_call_rows(request)
    if refused:
        return refused
    row = await run_in_threadpool(store.upload, upload_id)
    if not row or ((row.get("user") or {}).get("id")) != caller.user_id:
        return JSONResponse({"error": "call not found"}, status_code=404)
    async with httpx.AsyncClient() as client:
        view = await _pipeline_view(client, upload_id)
    return _app_call(row, view, full=True)


@app.delete("/me/calls/{upload_id}")
async def delete_my_call(request: Request, upload_id: int):
    """Delete one of the caller's own calls: the recording and its metadata file are removed, and the
    pipeline drops its transcript and analysis. Anyone else's id gets 404. H-Connect's copy of the
    call is deleted by the app with DELETE /api/me/calls/{id} (it keeps a tombstone, so a later push
    from the pipeline cannot bring it back)."""
    caller, refused = await _own_call_rows(request)
    if refused:
        return refused
    if not await run_in_threadpool(store.delete_upload, upload_id, caller.user_id):
        return JSONResponse({"error": "call not found"}, status_code=404)
    if PIPELINE_URL and settings.service_token:
        try:
            async with httpx.AsyncClient() as client:
                await client.delete(f"{PIPELINE_URL}/v1/calls/{upload_id}",
                                    headers={"Authorization": f"Bearer {settings.service_token}"}, timeout=10)
        except Exception as e:   # pipeline down: the recording is gone, its results stay until cleaned
            log.warning(f"pipeline could not drop upload {upload_id}: {e}")
    log.info(f"{client_ip(request)}  DELETED upload {upload_id} by user {caller.user_id}")
    return {"ok": True, "id": upload_id}


@app.get("/app/latest")
async def app_latest(request: Request):
    _caller, refused = await authenticate(request, for_updates=True)
    if refused:
        return refused
    rel = latest_release(settings.data_dir)
    if not rel:
        return JSONResponse({"error": "no release published"}, status_code=404)
    return {k: rel[k] for k in PUBLIC_FIELDS}


#  ---------------------------------------------------------------------------- public download page
#  /get: a page with the latest version and a download button, no key. The app itself still needs an
#  H-Connect sign-in, so the APK alone gives access to nothing.

_GET_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Call Recording Sync</title>
<style>
 body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#F7F8FA;color:#111827}}
 main{{max-width:440px;margin:0 auto;padding:40px 22px}}
 .card{{background:#fff;border:1px solid #E5E7EB;border-radius:24px;padding:28px 24px}}
 .mark{{width:64px;height:64px;border-radius:18px;background:#E11D2E;color:#fff;display:grid;place-items:center;font-weight:800;font-size:28px}}
 h1{{font-size:26px;margin:18px 0 4px}} .ver{{color:#6B7280;margin:0 0 18px}}
 .notes{{background:#F3F4F6;border-radius:14px;padding:12px 14px;margin:0 0 22px;line-height:1.45}}
 a.btn{{display:block;text-align:center;background:#E11D2E;color:#fff;text-decoration:none;font-weight:700;font-size:18px;padding:16px;border-radius:16px}}
 ol{{color:#374151;line-height:1.6;padding-left:20px;margin:22px 0 0}} small{{color:#6B7280}}
</style></head><body><main><div class="card">
<div class="mark">H</div><h1>Call Recording Sync</h1>
<p class="ver">Version {name} &middot; {size} MB &middot; Android 8 or newer</p>
<p class="notes">{notes}</p>
<a class="btn" href="/get/app.apk">Download for Android</a>
<ol><li>Tap <b>Download</b>, then open the downloaded file.</li>
<li>If asked, allow <b>Install unknown apps</b> for your browser.</li>
<li>Tap <b>Install</b>, open the app and sign in with your H-Connect account.</li></ol>
<p><small>Already installed? Updates arrive inside the app: Profile &amp; settings &rarr; Check for updates.</small></p>
</div></main></body></html>"""


@app.get("/get")
async def public_page():
    from html import escape
    from fastapi.responses import HTMLResponse
    rel = latest_release(settings.data_dir)
    if not rel:
        return HTMLResponse("<p>No app version is available right now.</p>", status_code=404)
    return HTMLResponse(_GET_PAGE.format(name=escape(str(rel["versionName"])), size=round(rel["size"] / 1048576, 1),
                                         notes=escape(rel.get("notes") or "")),
                        headers={"Cache-Control": "no-cache"})


@app.get("/get/app.apk")
async def public_apk(request: Request):
    rel = latest_release(settings.data_dir)
    if not rel:
        return JSONResponse({"error": "no release published"}, status_code=404)
    log.info(f"{client_ip(request)}  public app download v{rel['versionName']}")
    return FileResponse(os.path.join(releases_dir(settings.data_dir), rel["file"]),
                        media_type="application/vnd.android.package-archive",
                        filename=f"CallRecordingSync-{rel['versionName']}.apk", headers={"Cache-Control": "no-cache"})


@app.get("/app/download")
async def app_download(request: Request, token: str = ""):
    _caller, refused = await authenticate(request, token=token, for_updates=True)
    if refused:
        return refused
    rel = latest_release(settings.data_dir)
    if not rel:
        return JSONResponse({"error": "no release published"}, status_code=404)
    log.info(f"{client_ip(request)}  app download v{rel['versionName']} ({rel['versionCode']})")
    return FileResponse(
        os.path.join(releases_dir(settings.data_dir), rel["file"]),
        media_type="application/vnd.android.package-archive",
        filename=rel["file"],
    )
