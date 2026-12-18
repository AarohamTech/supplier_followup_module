"""analysis-api: summary, follow-up tasks and the contact's mood for one call, using Claude.

    GET  /health
    POST /v1/analyse   {"transcript": {"text", "segments": [{start, end, text, speaker?}], "duration_sec"},
                        "call": {"contact_name", "phone_number", "call_direction", "call_started_at"}}
      200 -> {"summary", "tasks": [...], "contact_mood", "complaint", "escalation_risk", "mood_reason",
              "model", "usage", "cost_usd", "llm_sec"}
      422 -> Claude's answer was unusable or it declined (the caller may retry a few times)
      503 -> Claude API unreachable, rate-limited or out of credit (retry later, Retry-After)

Auth: "Authorization: Bearer <SERVICE_TOKEN>". The Claude API key never leaves this service.
"""
import hmac
import logging
import os

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import analysis

TOKEN = os.environ.get("SERVICE_TOKEN", "")
log = logging.getLogger("analysis")
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
logging.getLogger("httpx").setLevel(logging.WARNING)
app = FastAPI(title="analysis-api", docs_url=None, redoc_url=None, openapi_url=None)


class Segment(BaseModel):
    start: float = 0
    end: float = 0
    text: str = ""
    speaker: str | None = Field(default=None, max_length=8)   # "A", "B"... from speaker separation


class Transcript(BaseModel):
    text: str = ""
    segments: list[Segment] = Field(default_factory=list, max_length=5000)
    duration_sec: float | None = None


class Call(BaseModel):
    contact_name: str | None = None
    phone_number: str | None = None
    call_direction: str | None = None
    call_started_at: str | None = None
    recorded_at: str | None = None


class AnalyseRequest(BaseModel):
    transcript: Transcript
    call: Call = Field(default_factory=Call)


def _err(status: int, msg: str, retry_after: int = 0):
    return JSONResponse({"error": msg}, status_code=status, headers={"Retry-After": str(retry_after)} if retry_after else None)


@app.get("/health")
def health():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return _err(503, "ANTHROPIC_API_KEY is not set")
    return {"status": "ok", "model": analysis.MODEL}


@app.post("/v1/analyse")
async def analyse(request: Request, body: AnalyseRequest):
    header = request.headers.get("authorization", "")
    if TOKEN and not (header.startswith("Bearer ") and hmac.compare_digest(header[7:].strip().encode(), TOKEN.encode())):
        return _err(401, "unauthorized")
    try:
        result = await run_in_threadpool(analysis.analyse, body.transcript.model_dump(), body.call.model_dump())
    except analysis.TemporaryLLMError as e:
        log.warning(f"Claude unavailable: {e}")
        return _err(503, f"Claude unavailable: {str(e)[:300]}", 120)
    except analysis.BadLLMOutput as e:
        log.warning(f"unusable answer: {e}")
        return _err(422, str(e)[:500])
    log.info(f"analysed: {len(result['tasks'])} task(s), mood {result['contact_mood']}, "
             f"${result.get('cost_usd') or 0:.4f}, {result['llm_sec']}s")
    return result
