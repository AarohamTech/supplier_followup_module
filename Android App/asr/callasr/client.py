"""Client for the transcription API (callasr/server.py, normally in the callasr-api container)."""
import os

import httpx


class AsrUnavailable(Exception):
    """The API is down, restarting, still loading the model or busy: try again later, not the recording's fault."""


class AsrRejected(Exception):
    """The API refused this recording for good (cannot decode it, too large, bad token)."""


class RemoteASR:
    def __init__(self, url: str, token: str = "", timeout: float = 900):
        self.url = url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        # long read timeout: an hour-long call takes a minute or two on the GPU, plus any queue in front of it
        self.timeout = httpx.Timeout(timeout, connect=10)

    def health(self) -> dict:
        try:
            r = httpx.get(f"{self.url}/health", timeout=10)
        except httpx.HTTPError as e:
            raise AsrUnavailable(f"{type(e).__name__}: {e}") from e
        if r.status_code != 200:
            raise AsrUnavailable(f"HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def transcribe_file(self, path: str) -> dict:
        try:
            with open(path, "rb") as f:
                r = httpx.post(f"{self.url}/v1/transcribe", headers=self.headers, timeout=self.timeout,
                               files={"file": (os.path.basename(path), f, "application/octet-stream")})
        except httpx.HTTPError as e:
            raise AsrUnavailable(f"{type(e).__name__}: {e}") from e
        if r.status_code == 200:
            return r.json()
        message = f"HTTP {r.status_code}: {r.text[:300]}"
        # 401/403 is a set-up problem (token mismatch), not the recording's: pause rather than fail every call
        if r.status_code in (401, 403, 408, 429) or r.status_code >= 500:
            raise AsrUnavailable(message)
        raise AsrRejected(message)
