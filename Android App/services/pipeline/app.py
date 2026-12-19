"""pipeline: runs every uploaded call through transcription, sentiment and task generation, and
serves the results.

    GET /health                       200 when the database is readable
    GET /v1/status                    per-stage counts (pending / done / failed / skipped) and cost
    GET /v1/calls?after=0&limit=50    calls with short results (preview, sentiment, summary, mood)
    GET /v1/calls/{upload_id}         everything for one call: transcript, sentiment, tasks
    DELETE /v1/calls/{upload_id}      forget a call its owner deleted

Auth on /v1/*: "Authorization: Bearer <SERVICE_TOKEN>". One process: the worker threads live here.
"""
import hmac
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from store import Store
from worker import Pipeline

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
logging.getLogger("httpx").setLevel(logging.WARNING)
TOKEN = os.environ.get("SERVICE_TOKEN", "")
store = Store(os.environ.get("PIPELINE_DB", "/data/pipeline.db"))
pipeline = Pipeline(store)


@asynccontextmanager
async def lifespan(_app):
    pipeline.start()
    yield
    pipeline.stop()  # finishes the step in progress (compose gives it time)


app = FastAPI(title="pipeline", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def _authorized(request: Request) -> bool:
    header = request.headers.get("authorization", "")
    return not TOKEN or (header.startswith("Bearer ") and hmac.compare_digest(header[7:].strip().encode(), TOKEN.encode()))


@app.get("/health")
async def health():
    try:
        await run_in_threadpool(store.last_upload_id)
    except Exception as e:
        return JSONResponse({"status": "error", "error": str(e)}, status_code=503)
    return {"status": "ok"}


@app.get("/v1/status")
async def status(request: Request):
    if not _authorized(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {"stages": await run_in_threadpool(store.status), "last_upload_id": await run_in_threadpool(store.last_upload_id)}


@app.get("/v1/calls")
async def calls(request: Request, after: int = 0, limit: int = 50):
    if not _authorized(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {"calls": await run_in_threadpool(store.calls, max(0, after), max(1, min(limit, 500)))}


@app.get("/v1/calls/{upload_id}")
async def call(request: Request, upload_id: int):
    if not _authorized(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    view = await run_in_threadpool(store.call_view, upload_id)
    return view if view else JSONResponse({"error": "no such call"}, status_code=404)


@app.delete("/v1/calls/{upload_id}")
async def delete_call(request: Request, upload_id: int):
    """The owner deleted the call (upload-api DELETE /me/calls/{id}): drop its transcript and results."""
    if not _authorized(request):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    deleted = await run_in_threadpool(store.delete_call, upload_id)
    return {"ok": True, "deleted": deleted}
