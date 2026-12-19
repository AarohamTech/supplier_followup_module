"""Coordinates the services for every uploaded call:

    upload-api ──(new uploads)──► transcribe (asr-api) ──► sentiment (sentiment-api)
                                                      └──► analysis  (analysis-api: summary, tasks, mood)

One thread finds new uploads; one thread per stage works through that stage's queue, so a slow or
unavailable service only holds up its own stage. A service that is down pauses its stage
(10 s doubling to 5 min) without using up the job's attempts. Other failures are retried with
growing delays and marked failed after MAX_ATTEMPTS; later stages of a failed call are skipped.
"""
import logging
import os
import shutil
import threading
import time

import bridge
from clients import AsrApi, AttemptFailed, HConnectBridge, Rejected, Service, Unavailable, UploadApi
from store import STAGES, Store

log = logging.getLogger("pipeline")

MAX_ATTEMPTS = {"transcribe": 5, "sentiment": 3, "analysis": 3, "hconnect": 5}
RETRY_BASE_SEC = 60
PAUSE_MAX_SEC = 300


class Pipeline:
    def __init__(self, store: Store):
        token = os.environ.get("SERVICE_TOKEN", "")
        self.store = store
        self.uploads = UploadApi(os.environ.get("UPLOAD_API_URL", "http://upload-api:8090"), token, 120)
        self.asr = AsrApi(os.environ.get("ASR_API_URL", "http://asr-api:8100"), token, 900)
        self.sentiment = Service(os.environ.get("SENTIMENT_API_URL", "http://sentiment-api:8200"), token, 120)
        self.analysis = Service(os.environ.get("ANALYSIS_API_URL", "http://analysis-api:8300"), token, 300)
        # H-Connect: off until its bridge URL and secret are configured; calls queue up meanwhile.
        url, secret = os.environ.get("HCONNECT_BRIDGE_URL", "").strip(), os.environ.get("HCONNECT_BRIDGE_SECRET", "").strip()
        self.hconnect = HConnectBridge(url, secret) if url and secret else None
        self.poll_sec = float(os.environ.get("POLL_SEC", "5"))
        self.stopping = threading.Event()
        self.threads = []

    def start(self) -> None:
        active = [s for s in STAGES if s != "hconnect" or self.hconnect]
        self.threads = [threading.Thread(target=self._discover_loop, name="discover", daemon=True)]
        self.threads += [threading.Thread(target=self._stage_loop, args=(s,), name=s, daemon=True) for s in active]
        for t in self.threads:
            t.start()
        log.info("pipeline running: " + " -> ".join(active))
        if not self.hconnect:
            log.info("H-Connect push off (HCONNECT_BRIDGE_URL / HCONNECT_BRIDGE_SECRET not set): calls wait in the queue")

    def stop(self, timeout: float = 120) -> None:
        self.stopping.set()
        for t in self.threads:
            t.join(timeout=timeout)

    # ------------------------------------------------------------------ discovery

    def _discover_loop(self) -> None:
        pause = 0
        while not self.stopping.is_set():
            try:
                # long poll: upload-api holds the request until a call arrives (or 25 s pass)
                new = self.uploads.uploads_after(self.store.last_upload_id(), wait=25)
                for up in new:
                    self.store.add_call(up)
                if new:
                    log.info(f"queued {len(new)} new call(s), up to upload {new[-1]['id']}")
                if pause:
                    log.info("upload-api reachable again")
                pause = 0
            except Unavailable as e:
                pause = min(PAUSE_MAX_SEC, max(10, pause * 2))
                log.warning(f"cannot list uploads ({e}); retrying in {pause}s")
                self.stopping.wait(pause)
            # no sleep: the long poll itself is the wait

    # ------------------------------------------------------------------ stages

    def _stage_loop(self, stage: str) -> None:
        pause = 0
        while not self.stopping.is_set():
            job = self.store.next_job(stage)
            if not job:
                self.stopping.wait(self.poll_sec)
                continue
            upload_id, attempts = job
            started = time.monotonic()
            try:
                result, service, cost = getattr(self, f"_run_{stage}")(upload_id)
            except Unavailable as e:
                pause = min(PAUSE_MAX_SEC, max(10, pause * 2))
                log.warning(f"{stage} paused {pause}s: {e}")
                self.stopping.wait(pause)
                continue
            except Rejected as e:
                self.store.failed(upload_id, stage, attempts + 1, str(e), final=True, retry_in=0)
                log.error(f"{stage} upload {upload_id}: rejected for good: {e}")
                continue
            except Exception as e:  # AttemptFailed and anything unexpected: retry with backoff
                if not isinstance(e, AttemptFailed):
                    log.exception(f"{stage} upload {upload_id}: unexpected error")
                n = attempts + 1
                final = n >= MAX_ATTEMPTS[stage]
                delay = RETRY_BASE_SEC * 2 ** (n - 1)
                self.store.failed(upload_id, stage, n, f"{type(e).__name__}: {e}", final=final, retry_in=delay)
                log.warning(f"{stage} upload {upload_id}: attempt {n} failed ({e})" + (" - giving up" if final else f"; retry in {delay}s"))
                continue
            if pause:
                log.info(f"{stage}: service reachable again")
            pause = 0
            took = round(time.monotonic() - started, 2)
            self.store.done(upload_id, stage, attempts + 1, result, service, cost, took)
            log.info(f"{stage.upper()} upload {upload_id} done in {took}s ({self._describe(stage, result)})")

    @staticmethod
    def _describe(stage: str, r: dict) -> str:
        if stage == "transcribe":
            return f"{r.get('duration_sec')}s audio: {(r.get('text') or '(no speech)')[:60]}"
        if stage == "sentiment":
            o = r.get("overall") or {}
            return f"{o.get('label')} {o.get('score')}"
        if stage == "hconnect":
            return f"H-Connect call {r.get('call_id')}, {len(r.get('tasks') or [])} task(s)"
        return f"{len(r.get('tasks') or [])} task(s), mood {r.get('contact_mood')}, ${r.get('cost_usd') or 0:.4f}"

    def _run_transcribe(self, upload_id: int):
        meta = self.store.call(upload_id) or {}
        path = self.uploads.download_recording(upload_id, meta.get("file_name"))
        try:
            result = self.asr.transcribe(path)
        finally:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        return result, result.get("engine", "asr-api"), None

    def _run_sentiment(self, upload_id: int):
        transcript = self.store.result(upload_id, "transcribe")
        result = self.sentiment.post_json("/v1/sentiment", {"segments": transcript.get("segments", [])})
        return result, result.get("model", "sentiment-api"), None

    def _run_analysis(self, upload_id: int):
        transcript = self.store.result(upload_id, "transcribe")
        meta = self.store.call(upload_id) or {}
        result = self.analysis.post_json("/v1/analyse", {
            "transcript": {k: transcript.get(k) for k in ("text", "segments", "duration_sec")},
            "call": {k: (meta.get("call") or {}).get(k) for k in
                     ("contact_name", "phone_number", "call_direction", "call_started_at", "recorded_at")},
        })
        return result, result.get("model") or "analysis-api", result.get("cost_usd")

    def _run_hconnect(self, upload_id: int):
        """One request: the call with its summary, mood, sentiment, transcript and all its tasks."""
        body = bridge.build(
            upload_id,
            self.store.call(upload_id) or {},
            self.store.result(upload_id, "transcribe"),
            self.store.result(upload_id, "sentiment"),   # may be None if sentiment failed
            self.store.result(upload_id, "analysis") or {},
        )
        result = self.hconnect.put_call(bridge.call_ref(upload_id), body)
        return result, "hconnect-bridge", None
