"""sentiment-api: Marathi sentiment of a call transcript, with L3Cube MahaBERT (marathi-sentiment-md).

    GET  /health
    POST /v1/sentiment   {"segments": [{"start": 0.9, "end": 2.5, "text": "..."}, ...]}
      -> {"model", "overall": {"label", "score", "probs": {negative, neutral, positive}},
          "negative_share", "peak_negative": {...} | null, "trend": {...}, "segments": [...]}

score = P(positive) - P(negative), from -1 to +1. Segment results are combined weighted by how long
each segment lasts. The model reads text only: it cannot tell who is speaking.

Auth: "Authorization: Bearer <SERVICE_TOKEN>" on /v1/*. Runs on the CPU (the GPU is for speech).
"""
import hmac
import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

MODEL_ID = os.environ.get("SENTIMENT_MODEL", "l3cube-pune/marathi-sentiment-md")
MODEL_DIR = os.environ.get("SENTIMENT_MODEL_DIR", "/models/marathi-sentiment-md")
TOKEN = os.environ.get("SERVICE_TOKEN", "")
NEGATIVE_AT = 0.35        # a segment counts as negative from this P(negative) on
BATCH = 32

log = logging.getLogger("sentiment")
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
state = {"model": None, "tok": None, "labels": None, "error": None}
lock = threading.Lock()


def load():
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        torch.set_num_threads(int(os.environ.get("SENTIMENT_THREADS", "4")))
        t0 = time.monotonic()
        state["tok"] = AutoTokenizer.from_pretrained(MODEL_DIR)
        state["model"] = AutoModelForSequenceClassification.from_pretrained(MODEL_DIR).eval()
        state["labels"] = {i: l.lower() for i, l in state["model"].config.id2label.items()}
        log.info(f"{MODEL_ID} ready in {time.monotonic() - t0:.1f}s, labels {state['labels']}")
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"
        log.exception("model failed to load; exiting so the container restarts")
        logging.shutdown()
        os._exit(3)


@asynccontextmanager
async def lifespan(_app):
    threading.Thread(target=load, daemon=True).start()
    yield


app = FastAPI(title="sentiment-api", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


class Segment(BaseModel):
    start: float = 0
    end: float = 0
    text: str = ""


class SentimentRequest(BaseModel):
    segments: list[Segment] = Field(default_factory=list, max_length=5000)


def _err(status: int, msg: str, retry_after: int = 0):
    return JSONResponse({"error": msg}, status_code=status, headers={"Retry-After": str(retry_after)} if retry_after else None)


@app.get("/health")
def health():
    if state["model"] is None:
        return _err(503, state["error"] or "model loading", 10)
    return {"status": "ok", "model": MODEL_ID}


@app.post("/v1/sentiment")
async def sentiment(request: Request, body: SentimentRequest):
    header = request.headers.get("authorization", "")
    if TOKEN and not (header.startswith("Bearer ") and hmac.compare_digest(header[7:].strip().encode(), TOKEN.encode())):
        return _err(401, "unauthorized")
    if state["model"] is None:
        return _err(503, "model loading", 10)
    return await run_in_threadpool(analyse, [s for s in body.segments if s.text.strip()])


def _probs(texts: list) -> list:
    import torch
    out = []
    with lock, torch.inference_mode():
        for i in range(0, len(texts), BATCH):
            enc = state["tok"](texts[i:i + BATCH], padding=True, truncation=True, max_length=256, return_tensors="pt")
            for row in state["model"](**enc).logits.softmax(-1).tolist():
                out.append({state["labels"][k]: v for k, v in enumerate(row)})
    return out


def _label(p: dict) -> str:
    return max(p, key=p.get)


def analyse(segments: list) -> dict:
    if not segments:
        return {"model": MODEL_ID, "overall": {"label": "neutral", "score": 0.0,
                "probs": {"negative": 0.0, "neutral": 1.0, "positive": 0.0}},
                "negative_share": 0.0, "peak_negative": None, "trend": None, "segments": [], "note": "no speech"}
    probs = _probs([s.text for s in segments])
    weights = [max(s.end - s.start, 0.5) for s in segments]
    total = sum(weights)
    avg = {k: sum(p[k] * w for p, w in zip(probs, weights)) / total for k in ("negative", "neutral", "positive")}
    score = lambda p: round(p["positive"] - p["negative"], 3)  # noqa: E731

    seg_out = [{"start": s.start, "end": s.end, "label": _label(p), "score": score(p),
                "negative": round(p["negative"], 3)} for s, p in zip(segments, probs)]
    neg_time = sum(w for p, w in zip(probs, weights) if p["negative"] >= NEGATIVE_AT)
    worst = max(range(len(segments)), key=lambda i: probs[i]["negative"])

    trend = None
    if len(segments) >= 3:
        third = max(1, len(segments) // 3)
        first = sum(score(p) for p in probs[:third]) / third
        last = sum(score(p) for p in probs[-third:]) / third
        trend = {"start_score": round(first, 3), "end_score": round(last, 3),
                 "direction": "improved" if last - first > 0.2 else "worsened" if first - last > 0.2 else "steady"}

    return {
        "model": MODEL_ID,
        "overall": {"label": _label(avg), "score": score(avg), "probs": {k: round(v, 3) for k, v in avg.items()}},
        "negative_share": round(neg_time / total, 3),
        "peak_negative": None if probs[worst]["negative"] < NEGATIVE_AT else {
            "start": segments[worst].start, "end": segments[worst].end, "text": segments[worst].text,
            "negative": round(probs[worst]["negative"], 3)},
        "trend": trend,
        "segments": seg_out,
    }
