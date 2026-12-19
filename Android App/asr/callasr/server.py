"""HTTP API around the transcription model, so it can run in its own container.

    GET  /health                 200 when the model is loaded and the GPU is in use
    POST /v1/transcribe          multipart form, field "file" = the recording (any format ffmpeg reads)
                                 -> {"file", "duration_sec", "processing_sec", "text", "segments": [...], "engine"}

Auth: "Authorization: Bearer <CALLASR_API_TOKEN>" on every request except /health, when the token is set.

Errors (JSON {"error": ...}):
    400  not a usable recording (ffmpeg cannot decode it): permanent, don't send it again
    401  wrong or missing token
    413  file too large (CALLASR_MAX_MB, default 500)
    503  busy (CALLASR_MAX_QUEUE recordings already waiting) or model still loading: retry later

One model on one GPU: requests are transcribed one at a time, in arrival order; the rest wait in the
queue. Settings come from the environment: CALLASR_ENGINE (multi-rnnt), CALLASR_MODELS (model folder).

    python -m callasr serve --host 0.0.0.0 --port 8100
"""
import hmac
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

log = logging.getLogger("callasr.server")

ENGINE_NAME = os.environ.get("CALLASR_ENGINE", "multi-rnnt")
TOKEN = os.environ.get("CALLASR_API_TOKEN", "")
MAX_BYTES = int(os.environ.get("CALLASR_MAX_MB", "500")) * 1024 * 1024
MAX_QUEUE = int(os.environ.get("CALLASR_MAX_QUEUE", "20"))

state = {"engine": None, "error": None, "loaded_at": None, "waiting": 0, "done": 0}
gpu_lock = threading.Lock()
count_lock = threading.Lock()


def _load():
    try:
        from .engines import load_engine
        t0 = time.monotonic()
        state["engine"] = load_engine(ENGINE_NAME)
        state["loaded_at"] = time.time()
        log.info(f"model {ENGINE_NAME} ready in {time.monotonic() - t0:.1f}s")
        from . import diarize
        if diarize.enabled():
            diarize._load()  # optional: on failure transcripts just have no speakers
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"
        log.exception("model failed to load; exiting so the container restarts")
        logging.shutdown()
        os._exit(3)  # a process without a model is useless; Docker's restart policy brings it back


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=_load, name="load-model", daemon=True).start()
    yield


app = FastAPI(title="callasr", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def _err(status: int, message: str, retry_after: int = 0) -> JSONResponse:
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse({"error": message}, status_code=status, headers=headers)


def _authorized(request: Request) -> bool:
    if not TOKEN:
        return True
    header = request.headers.get("authorization", "")
    return header.startswith("Bearer ") and hmac.compare_digest(header[7:].strip().encode(), TOKEN.encode())


@app.get("/health")
def health():
    if state["engine"] is None:
        return _err(503, state["error"] or "model loading", retry_after=10)
    providers = []
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
    except Exception:
        pass
    return {"status": "ok", "engine": ENGINE_NAME, "gpu": "CUDAExecutionProvider" in providers,
            "waiting": state["waiting"], "transcribed": state["done"], "diarization": _diarize_status()}


def _diarize_status() -> dict:
    from . import diarize
    return diarize.status()


@app.post("/v1/transcribe")
async def transcribe(request: Request, file: UploadFile):
    if not _authorized(request):
        return _err(401, "unauthorized")
    if state["engine"] is None:
        return _err(503, state["error"] or "model loading", retry_after=15)
    with count_lock:
        if state["waiting"] >= MAX_QUEUE:
            return _err(503, "busy", retry_after=30)
        state["waiting"] += 1
    tmp_dir = tempfile.mkdtemp(prefix="callasr-")
    try:
        name = os.path.basename(file.filename or "recording") or "recording"
        path = os.path.join(tmp_dir, name)
        size = 0
        with open(path, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    return _err(413, f"file larger than {MAX_BYTES // (1024 * 1024)} MB")
                out.write(chunk)
        if size == 0:
            return _err(400, "empty file")
        try:
            result = await run_in_threadpool(_run, path)
        except _BadAudio as e:
            return _err(400, f"cannot decode recording: {e}")
        result["engine"] = ENGINE_NAME
        return result
    finally:
        with count_lock:
            state["waiting"] -= 1
        shutil.rmtree(tmp_dir, ignore_errors=True)


class _BadAudio(Exception):
    pass


def _run(path: str) -> dict:
    from .transcribe import transcribe_file
    with gpu_lock:  # one recording at a time on the GPU
        try:
            result = transcribe_file(state["engine"], path)
        except subprocess.CalledProcessError as e:  # ffmpeg could not decode it
            raise _BadAudio((e.stderr or b"").decode(errors="replace").strip()[:300] or "ffmpeg failed") from e
    state["done"] += 1
    log.info(f"transcribed {result['file']} ({result['duration_sec']}s audio in {result['processing_sec']}s)")
    return result
