"""Published app versions: <data dir>/releases/latest.json plus the APK it names.

latest.json is re-read on every request, so `python -m callsync publish` takes effect without a
restart. It is replaced atomically, so a request never sees half a file. The APK and latest.json are
fsynced before publish returns: Harmony has lost power before, and an unsynced copy came back empty.
"""
import hashlib
import json
import os
import shutil

from .storage import fsync_dir, fsync_file
from datetime import datetime, timezone

PUBLIC_FIELDS = ("versionCode", "versionName", "notes", "size", "sha256", "publishedAt")


def releases_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "releases")


def latest_release(data_dir: str):
    path = os.path.join(releases_dir(data_dir), "latest.json")
    try:
        with open(path, encoding="utf-8") as f:
            rel = json.load(f)
    except (OSError, ValueError):
        return None
    apk = os.path.join(releases_dir(data_dir), rel.get("file", ""))
    # Never offer a file that does not match its record (e.g. emptied by a power cut): the phone would
    # only fail the checksum. With no valid release the server says so, and the phone stays as it is.
    try:
        return rel if os.path.getsize(apk) == rel.get("size") else None
    except OSError:
        return None


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_release(data_dir: str, apk: str, version_code, version_name, notes, replace: bool = False) -> dict:
    """replace=True republishes the same versionCode (to repair a damaged release file)."""
    if not os.path.isfile(apk):
        raise SystemExit(f"APK not found: {apk}")
    # Gradle writes output-metadata.json next to the APK; use it when versions are not given.
    meta_path = os.path.join(os.path.dirname(os.path.abspath(apk)), "output-metadata.json")
    if os.path.exists(meta_path) and (version_code is None or not version_name):
        with open(meta_path, encoding="utf-8") as f:
            element = json.load(f)["elements"][0]
        version_code = version_code if version_code is not None else element.get("versionCode")
        version_name = version_name or element.get("versionName")
    if version_code is None:
        raise SystemExit("Could not determine the version. Pass --version-code and --version-name.")
    version_name = version_name or str(version_code)

    current = _recorded_release(data_dir)
    newer_needed = int(version_code) < int(current["versionCode"]) if (current and replace) else True
    if current and newer_needed and int(version_code) <= int(current["versionCode"]):
        raise SystemExit(
            f"versionCode {version_code} is not newer than the published {current['versionCode']} "
            f"({current['versionName']}). Bump versionCode in app/build.gradle.kts."
        )

    rdir = releases_dir(data_dir)
    os.makedirs(rdir, exist_ok=True)
    file_name = f"CallRecordingSync-{version_name}-{version_code}.apk"
    dest = os.path.join(rdir, file_name)
    source_sha = _sha256(apk)
    shutil.copyfile(apk, dest + ".tmp")
    fsync_file(dest + ".tmp")
    os.replace(dest + ".tmp", dest)
    fsync_dir(rdir)
    stored_sha = _sha256(dest)
    if stored_sha != source_sha:
        raise SystemExit(f"stored copy does not match {apk} ({stored_sha} != {source_sha}); not published")
    rel = {
        "versionCode": int(version_code),
        "versionName": version_name,
        "notes": notes or "",
        "size": os.path.getsize(dest),
        "sha256": stored_sha,
        "file": file_name,
        "publishedAt": datetime.now(timezone.utc).isoformat(),
    }
    tmp = os.path.join(rdir, "latest.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rel, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(rdir, "latest.json"))
    fsync_dir(rdir)
    return rel


def _recorded_release(data_dir: str):
    """latest.json as written, even if its APK is damaged (for the version check when republishing)."""
    try:
        with open(os.path.join(releases_dir(data_dir), "latest.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
