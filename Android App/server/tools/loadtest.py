#!/usr/bin/env python3
"""Load test: many phones uploading at once, exactly like the app does.

    python tools/loadtest.py http://127.0.0.1:8095/upload TOKEN --phones 200 --uploads 3

Each simulated phone sends --uploads recordings (random bytes, --kb in size) as the app does
(part "file" + part "metadata" JSON), then checks the receipt: status, size, SHA-256 of the
recording and of the metadata. It then re-sends some uploads to check duplicate handling.
Run it against a test server with its own --data-dir, never against production data.

Needs: pip install httpx
"""
import argparse
import asyncio
import hashlib
import json
import os
import statistics
import time
import uuid

import httpx


def make_upload(phone: int, n: int, kb: int):
    data = os.urandom(kb * 1024)
    sha = hashlib.sha256(data).hexdigest()
    name = f"Call LoadTest {phone:03d}_{n:03d}.m4a"
    meta = {
        "client_ref": uuid.uuid4().hex,
        "file_name": name,
        "file_size": len(data),
        "sha256": sha,
        "recorded_at": "2026-12-11T10:00:00Z",
        "device_id": f"loadtest{phone:04d}",
        "device_model": "LoadTest Phone",
        "app_version": "loadtest",
        "phone_number": f"+9190000{phone:05d}",
        "contact_name": f"Test Contact {phone}",
        "call_direction": "outgoing",
        "call_duration_sec": 42,
    }
    meta_bytes = json.dumps(meta, indent=2).encode()
    return name, data, sha, meta_bytes, hashlib.sha256(meta_bytes).hexdigest()


async def send(client, url, token, upload):
    name, data, sha, meta_bytes, meta_sha = upload
    files = {
        "file": (name, data, "audio/mp4"),
        "metadata": (name.rsplit(".", 1)[0] + ".json", meta_bytes, "application/json"),
    }
    t0 = time.perf_counter()
    try:
        r = await client.post(url, files=files, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as e:
        return "network:" + type(e).__name__, time.perf_counter() - t0, None
    elapsed = time.perf_counter() - t0
    if r.status_code != 200:
        return f"http{r.status_code}", elapsed, None
    body = r.json()
    ok = (body.get("size") == len(data) and body.get("sha256") == sha
          and body.get("metadata_sha256") == meta_sha)
    return (body.get("status") if ok else "bad-receipt"), elapsed, body


async def phone(client, url, token, idx, count, kb, results, keep):
    for n in range(count):
        upload = make_upload(idx, n, kb)
        status, elapsed, _ = await send(client, url, token, upload)
        results.append((status, elapsed))
        if n == 0:
            keep.append(upload)


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("token")
    p.add_argument("--phones", type=int, default=200)
    p.add_argument("--uploads", type=int, default=3, help="recordings per phone")
    p.add_argument("--kb", type=int, default=600, help="size of each recording in KB")
    args = p.parse_args()

    limits = httpx.Limits(max_connections=args.phones, max_keepalive_connections=args.phones)
    async with httpx.AsyncClient(timeout=httpx.Timeout(120), limits=limits) as client:
        results, keep = [], []
        t0 = time.perf_counter()
        await asyncio.gather(*(phone(client, args.url, args.token, i, args.uploads, args.kb, results, keep)
                               for i in range(args.phones)))
        wall = time.perf_counter() - t0

        # Retries of already-stored uploads, all at once: each must come back "duplicate".
        dups = await asyncio.gather(*(send(client, args.url, args.token, u) for u in keep))

    statuses = {}
    for s, _ in results:
        statuses[s] = statuses.get(s, 0) + 1
    times = sorted(e for _, e in results)
    total_mb = len(results) * args.kb / 1024
    print(f"{args.phones} phones x {args.uploads} uploads of {args.kb} KB = {len(results)} uploads, "
          f"{total_mb:.0f} MB in {wall:.1f}s ({total_mb / wall:.1f} MB/s)")
    print(f"results: {statuses}")
    print(f"latency: median {statistics.median(times):.2f}s  p95 {times[int(len(times) * 0.95) - 1]:.2f}s  "
          f"max {times[-1]:.2f}s")
    dup_status = {}
    for s, _, _ in dups:
        dup_status[s] = dup_status.get(s, 0) + 1
    print(f"re-sent {len(dups)} already-stored uploads concurrently: {dup_status}")
    ok = statuses.get("ok", 0) == len(results) and dup_status.get("duplicate", 0) == len(dups)
    print("PASS" if ok else "FAIL")
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
