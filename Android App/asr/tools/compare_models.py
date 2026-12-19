"""Runs task extraction with several Claude models on a folder of transcripts and prints them side by side.

    python tools/compare_models.py DIR [--models claude-opus-5-5 claude-sonnet-5-5 claude-haiku-5-5]

Needs ANTHROPIC_API_KEY (source ~/asr/llm.env). Prints <name>.expected.json next to the results when
present, and writes everything to DIR/model_compare.json. Every run costs money (a few cents).
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from callasr.tasks import extract_tasks, llm_settings, load_metadata  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("dir")
    p.add_argument("--models", nargs="+", default=["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"])
    args = p.parse_args()
    cfg = llm_settings()
    if not cfg or cfg.provider != "anthropic":
        sys.exit("ANTHROPIC_API_KEY is not set (source ~/asr/llm.env first).")

    results, totals = {}, {m: [0.0, 0.0] for m in args.models}
    for path in sorted(glob.glob(os.path.join(args.dir, "*.transcript.json"))):
        base = path[: -len(".transcript.json")]
        name = os.path.basename(base)
        with open(path, encoding="utf-8") as f:
            transcript = json.load(f)
        meta = load_metadata(base)
        expected = None
        if os.path.exists(base + ".expected.json"):
            with open(base + ".expected.json", encoding="utf-8") as f:
                expected = json.load(f)
        print(f"===== {name}")
        if expected is not None:
            for e in expected or ["(no tasks expected)"]:
                print(f"  EXPECTED  {e}")
        results[name] = {"expected": expected}
        for m in args.models:
            try:
                r = extract_tasks(transcript, meta, cfg.with_model(m))
            except Exception as e:  # report and carry on with the other models
                print(f"  {m:18s} ERROR {type(e).__name__}: {str(e)[:200]}")
                results[name][m] = {"error": str(e)}
                continue
            totals[m][0] += r.get("cost_usd") or 0
            totals[m][1] += r.get("llm_sec") or 0
            results[name][m] = r
            print(f"  {m:18s} ${r.get('cost_usd') or 0:.4f}  {r['llm_sec']}s")
            for t in r["tasks"] or []:
                print(f"     due {t['due_date'] or '-':10s} | {t['priority']:6s} | conf {t['confidence']:.2f} | {t['title']}")
            if not r["tasks"]:
                print("     (no tasks)")
    print("\n===== totals")
    for m, (cost, sec) in totals.items():
        print(f"  {m:18s} ${cost:.4f}   {sec:.1f}s")
    with open(os.path.join(args.dir, "model_compare.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
