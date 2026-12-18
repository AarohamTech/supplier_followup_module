"""HTTP clients for the other services. Every failure is sorted into one of three kinds:

    Unavailable  the service is down, starting, busy, rate-limited or misconfigured (401/403):
                 pause this stage and retry later; the job keeps its attempts
    Rejected     the service looked at this job and refused it for good (400, 404, 413)
    other        (e.g. 422 unusable answer) counts as a failed attempt, retried with backoff
"""
import os
import shutil
import tempfile

import httpx


class Unavailable(Exception):
    pass


class Rejected(Exception):
    pass


class AttemptFailed(Exception):
    pass


def _raise_for(r: httpx.Response, what: str) -> None:
    if r.status_code < 300:
        return
    msg = f"{what}: HTTP {r.status_code}: {r.text[:300]}"
    if r.status_code in (401, 403, 408, 429) or r.status_code >= 500:
        raise Unavailable(msg)
    if r.status_code in (400, 404, 413):
        raise Rejected(msg)
    raise AttemptFailed(msg)


class Service:
    def __init__(self, base_url: str, token: str, timeout: float):
        self.base = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.timeout = httpx.Timeout(timeout, connect=10)

    def get_json(self, path: str, **params):
        try:
            r = httpx.get(self.base + path, params=params, headers=self.headers, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise Unavailable(f"{self.base}: {type(e).__name__}: {e}") from e
        _raise_for(r, self.base + path)
        return r.json()

    def post_json(self, path: str, body: dict):
        return self._send("POST", path, body)

    def put_json(self, path: str, body: dict):
        return self._send("PUT", path, body)

    def _send(self, method: str, path: str, body: dict):
        try:
            r = httpx.request(method, self.base + path, json=body, headers=self.headers, timeout=self.timeout)
        except httpx.HTTPError as e:
            raise Unavailable(f"{self.base}: {type(e).__name__}: {e}") from e
        _raise_for(r, self.base + path)
        return r.json()


class HConnectBridge(Service):
    """H-Connect's bridge API: one PUT per call carries the summary and all of its tasks."""

    def __init__(self, base_url: str, secret: str, timeout: float = 60):
        super().__init__(base_url, "", timeout)
        self.headers = {"X-Webhook-Secret": secret}

    def put_call(self, external_ref: str, body: dict) -> dict:
        return self.put_json(f"/api/bridge/calls/{external_ref}", body)


class UploadApi(Service):
    def uploads_after(self, after: int, limit: int = 100, wait: int = 0) -> list:
        return self.get_json("/internal/v1/uploads", after=after, limit=limit, wait=wait)["uploads"]

    def download_recording(self, upload_id: int, file_name: str) -> str:
        """Streams the recording to a temp folder; the caller removes the folder."""
        folder = tempfile.mkdtemp(prefix="rec-")
        path = os.path.join(folder, os.path.basename(file_name or "recording.m4a"))
        try:
            with httpx.stream("GET", f"{self.base}/internal/v1/uploads/{upload_id}/recording",
                              headers=self.headers, timeout=self.timeout) as r:
                if r.status_code != 200:
                    r.read()
                    _raise_for(r, "recording download")
                with open(path, "wb") as f:
                    for chunk in r.iter_bytes(1024 * 1024):
                        f.write(chunk)
        except httpx.HTTPError as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise Unavailable(f"recording download: {type(e).__name__}: {e}") from e
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return path


class AsrApi(Service):
    def transcribe(self, path: str) -> dict:
        try:
            with open(path, "rb") as f:
                r = httpx.post(self.base + "/v1/transcribe", headers=self.headers, timeout=self.timeout,
                               files={"file": (os.path.basename(path), f, "application/octet-stream")})
        except httpx.HTTPError as e:
            raise Unavailable(f"asr-api: {type(e).__name__}: {e}") from e
        _raise_for(r, "asr-api")
        return r.json()
