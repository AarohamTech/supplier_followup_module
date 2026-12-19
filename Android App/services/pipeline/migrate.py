"""One-time import of results made by the old single worker (callasr worker, pipeline.db + JSON files
next to the recordings), so nothing is transcribed or paid for twice.

    docker compose run --rm -v <upload data>:/legacy:ro pipeline python migrate.py /legacy

Imports finished transcripts and task results; sentiment is new, so it is computed by the pipeline.
Safe to run again: existing rows are left alone.
"""
import json
import os
import sqlite3
import sys

from store import Store, now


def main(legacy: str) -> None:
    old_path = os.path.join(legacy, "pipeline.db")
    if not os.path.exists(old_path):
        sys.exit(f"no old pipeline.db in {legacy}")
    # immutable: the folder is mounted read-only and the old worker is stopped, so no -wal/-shm files are needed
    old = sqlite3.connect(f"file:{old_path}?mode=ro&immutable=1", uri=True)
    store = Store(os.environ.get("PIPELINE_DB", "/data/pipeline.db"))
    c = store.conn()
    imported = {"transcribe": 0, "analysis": 0}

    def put(upload_id, stage, path, service, cost):
        if not path:
            return
        try:
            with open(os.path.join(legacy, path), encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError) as e:
            print(f"  skip {stage} {upload_id}: {e}")
            return
        if stage == "analysis":  # fields analysis-api adds
            result.setdefault("contact_mood", "unclear")
            result.setdefault("complaint", False)
            result.setdefault("escalation_risk", "none")
            result.setdefault("mood_reason", "")
        cur = c.execute(
            "INSERT OR IGNORE INTO stages (upload_id, stage, status, attempts, result_json, service, cost_usd, updated_at) "
            "VALUES (?, ?, 'done', 1, ?, ?, ?, ?)",
            (upload_id, stage, json.dumps(result, ensure_ascii=False), service, cost, now()))
        imported[stage] += cur.rowcount

    for upload_id, path, engine in old.execute(
            "SELECT upload_id, transcript_path, engine FROM transcripts WHERE status='done'"):
        put(upload_id, "transcribe", path, engine, None)
    try:
        rows = old.execute("SELECT upload_id, tasks_path, model, cost_usd FROM call_tasks WHERE status='done'").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for upload_id, path, model, cost in rows:
        put(upload_id, "analysis", path, model, cost)
    print(f"imported {imported['transcribe']} transcripts and {imported['analysis']} analyses")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/legacy")
