"""Server settings.

`python -m callsync serve` turns its command-line options into CALLSYNC_* environment variables,
so every uvicorn worker process reads the same values from here.
"""
import json
import os
import secrets
from dataclasses import dataclass
from functools import lru_cache

DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "callsync_data")


def _int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


@dataclass(frozen=True)
class Settings:
    data_dir: str
    token: str
    max_upload_bytes: int        # largest accepted upload (recording + metadata)
    max_uploads_per_worker: int  # uploads in progress at once, per worker; beyond this: 503 + Retry-After
    min_free_bytes: int          # refuse uploads (503) when the disk has less free space than this
    idle_timeout_sec: int        # drop an upload when the phone sends nothing for this long
    docs: bool                   # serve /docs (interactive API docs)
    hconnect_url: str            # H-Connect base URL; phones' sign-in tokens are checked there ("" = off)
    allow_shared_token: bool     # also accept the old shared token (phones on app < 1.3.0)
    service_token: str           # other services (the pipeline) use /internal/* with this ("" = internal API off)


@lru_cache
def get_settings() -> Settings:
    data_dir = os.path.abspath(os.environ.get("CALLSYNC_DATA_DIR") or DEFAULT_DATA_DIR)
    os.makedirs(data_dir, exist_ok=True)
    return Settings(
        data_dir=data_dir,
        token=load_token(data_dir),
        max_upload_bytes=_int("CALLSYNC_MAX_MB", 500) * 1024 * 1024,
        max_uploads_per_worker=max(1, _int("CALLSYNC_MAX_UPLOADS_PER_WORKER", 200)),
        min_free_bytes=_int("CALLSYNC_MIN_FREE_MB", 2048) * 1024 * 1024,
        idle_timeout_sec=max(10, _int("CALLSYNC_IDLE_TIMEOUT", 120)),
        docs=os.environ.get("CALLSYNC_DOCS", "") == "1",
        hconnect_url=os.environ.get("CALLSYNC_HCONNECT_URL", "https://h-connect.harmonytech.in").strip().rstrip("/"),
        allow_shared_token=os.environ.get("CALLSYNC_ALLOW_SHARED_TOKEN", "1") != "0",
        service_token=os.environ.get("CALLSYNC_SERVICE_TOKEN", "").strip(),
    )


def config_path(data_dir: str) -> str:
    return os.path.join(data_dir, "server_config.json")


def load_token(data_dir: str, override: str = "", rotate: bool = False) -> str:
    """CALLSYNC_TOKEN / --token wins; otherwise the saved token, generated on first run.
    Same file and format as the old server, so phones keep working after the switch."""
    path = config_path(data_dir)
    cfg = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    token = override or os.environ.get("CALLSYNC_TOKEN") or ("" if rotate else cfg.get("token", ""))
    if not token:
        token = secrets.token_urlsafe(24)
    if cfg.get("token") != token:
        cfg["token"] = token
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    return token
