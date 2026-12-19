"""Marathi call transcription (IndicConformer on the GPU).

    python -m callasr transcribe CALL.m4a [...] [--engine multi-rnnt] [--out DIR]
    python -m callasr compare CALL.m4a [...]                 # every engine side by side
    python -m callasr evaluate GOLD_DIR [--engines ...]      # accuracy against checked transcripts
    python -m callasr tasks CALL.transcript.json [--models M ...]  # follow-up tasks from a transcript
    python -m callasr worker --data-dir DIR [--once]          # transcribe every upload, continuously
    python -m callasr status --data-dir DIR                   # what the worker has done
    python -m callasr serve [--host H --port 8100]            # transcription HTTP API (the container)
    python -m callasr worker --data-dir DIR --asr-url http://127.0.0.1:8100   # worker using that API

GOLD_DIR holds recordings plus a hand-checked transcript for each, same name with .txt
("Call X.m4a" + "Call X.txt"). evaluate prints WER and CER per file and overall.
"""
import argparse
import glob
import json
import logging
import os
import re
import sys
import unicodedata

from .engines import ENGINES, load_engine
from .transcribe import transcribe_file

AUDIO_EXT = (".m4a", ".mp3", ".wav", ".amr", ".3gp", ".aac", ".ogg", ".opus", ".flac")


# ------------------------------------------------------------------ scoring

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalize(text: str) -> str:
    """Make transcripts comparable: same Unicode form, no punctuation, no zero-width joiners,
    Devanagari digits as 0-9, Latin in lower case."""
    text = unicodedata.normalize("NFC", text).translate(_DEV_DIGITS).lower()
    text = text.replace("‌", "").replace("‍", "")
    text = re.sub(r"[^\w\s]|_", " ", text)  # punctuation incl. । ॥ , . ? !
    return " ".join(text.split())


def scores(reference: str, hypothesis: str):
    import jiwer
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return None, None
    return jiwer.wer(ref, hyp), jiwer.cer(ref, hyp)


# ------------------------------------------------------------------ commands

def cmd_transcribe(args):
    engine = load_engine(args.engine)
    for path in args.files:
        result = transcribe_file(engine, path)
        result["engine"] = args.engine
        out_dir = args.out or os.path.dirname(os.path.abspath(path))
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, os.path.splitext(os.path.basename(path))[0] + ".transcript.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"== {result['file']}  ({result['duration_sec']}s audio, {result['processing_sec']}s)")
        for p in result["segments"]:
            print(f"  [{p['start']:6.1f}-{p['end']:6.1f}] {p['text']}")


def cmd_compare(args):
    for name in args.engines:
        engine = load_engine(name)
        for path in args.files:
            r = transcribe_file(engine, path)
            print(f"== {name:10s} {r['file']}  ({r['processing_sec']}s for {r['duration_sec']}s)")
            print("   " + r["text"])
        del engine


def cmd_evaluate(args):
    pairs = []
    for audio in sorted(glob.glob(os.path.join(args.gold_dir, "*"))):
        if audio.lower().endswith(AUDIO_EXT):
            ref = os.path.splitext(audio)[0] + ".txt"
            if os.path.exists(ref):
                pairs.append((audio, ref))
    if not pairs:
        sys.exit(f"No recording + .txt pairs found in {args.gold_dir}")
    print(f"{len(pairs)} checked recordings")

    import jiwer
    for name in args.engines:
        engine = load_engine(name)
        refs, hyps, audio_sec, proc_sec = [], [], 0.0, 0.0
        print(f"\n== {name}")
        for audio, ref_path in pairs:
            with open(ref_path, encoding="utf-8") as f:
                ref = f.read()
            r = transcribe_file(engine, audio)
            wer, cer = scores(ref, r["text"])
            refs.append(normalize(ref))
            hyps.append(normalize(r["text"]))
            audio_sec += r["duration_sec"]
            proc_sec += r["processing_sec"]
            print(f"  WER {wer:6.1%}  CER {cer:6.1%}  {r['file']}")
        print(f"  OVERALL  WER {jiwer.wer(refs, hyps):.1%}  CER {jiwer.cer(refs, hyps):.1%}  "
              f"speed {audio_sec / max(proc_sec, 1e-6):.0f}x real time")
        del engine


def cmd_tasks(args):
    from .tasks import extract_tasks, llm_settings, load_metadata
    cfg = llm_settings()
    if not cfg:
        sys.exit("Neither ANTHROPIC_API_KEY nor OPENROUTER_API_KEY is set (source ~/asr/llm.env first).")
    for path in args.transcripts:
        with open(path, encoding="utf-8") as f:
            transcript = json.load(f)
        recording = path[: -len(".transcript.json")] if path.endswith(".transcript.json") else path
        for m in args.models or [cfg.model]:
            r = extract_tasks(transcript, load_metadata(recording), cfg.with_model(m))
            cost = r.get("cost_usd")
            print(f"== {os.path.basename(path)}  [{m}]  {r['llm_sec']}s"
                  + (f"  ${cost:.4f}" if cost is not None else "")
                  + (f"  skipped: {r['skipped']}" if r.get("skipped") else ""))
            print(f"   summary: {r['summary']}")
            for t in r["tasks"]:
                print(f"   - [{t['priority']}, {t['confidence']}] {t['title']}  (due {t['due_date']})")
                print(f"     {t['description']}")
                print(f"     evidence: {t['evidence']}")


def cmd_worker(args):
    from .worker import Worker
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    for noisy in ("httpx", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    Worker(args.data_dir, args.engine, args.poll, asr_url=args.asr_url,
           asr_token=os.environ.get("CALLASR_API_TOKEN", "")).run(once=args.once)


def cmd_serve(args):
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    for noisy in ("httpx", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # one process: the model is loaded once and owns the GPU
    uvicorn.run("callasr.server:app", host=args.host, port=args.port, workers=1,
                timeout_keep_alive=30, access_log=False, log_level="warning")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="python -m callasr")
    sub = p.add_subparsers(dest="command", required=True)

    t = sub.add_parser("transcribe", help="transcribe recordings, write <name>.transcript.json")
    t.add_argument("files", nargs="+")
    t.add_argument("--engine", default="multi-rnnt", choices=ENGINES)
    t.add_argument("--out", help="folder for the .transcript.json files (default: next to each recording)")
    t.set_defaults(func=cmd_transcribe)

    c = sub.add_parser("compare", help="run several engines on the same recordings")
    c.add_argument("files", nargs="+")
    c.add_argument("--engines", nargs="+", default=list(ENGINES), choices=ENGINES)
    c.set_defaults(func=cmd_compare)

    e = sub.add_parser("evaluate", help="WER/CER against hand-checked transcripts")
    e.add_argument("gold_dir")
    e.add_argument("--engines", nargs="+", default=list(ENGINES), choices=ENGINES)
    e.set_defaults(func=cmd_evaluate)

    k = sub.add_parser("tasks", help="write follow-up tasks from transcripts (Claude API or OpenRouter)")
    k.add_argument("transcripts", nargs="+", help="<name>.transcript.json files")
    k.add_argument("--models", nargs="+", help="OpenRouter model ids to try (default: CALLASR_LLM_MODEL)")
    k.set_defaults(func=cmd_tasks)

    w = sub.add_parser("worker", help="transcribe every uploaded call, continuously")
    w.add_argument("--data-dir", required=True, help="the upload server's data folder (has index.db)")
    w.add_argument("--engine", default="multi-rnnt", choices=ENGINES)
    w.add_argument("--poll", type=float, default=5.0, help="seconds between checks for new uploads")
    w.add_argument("--once", action="store_true", help="work through the backlog, then exit")
    w.add_argument("--asr-url", default=os.environ.get("CALLASR_API_URL", ""),
                   help="transcribe through this API (the callasr-api container) instead of loading the model "
                        "here; token from CALLASR_API_TOKEN")
    w.set_defaults(func=cmd_worker)

    v = sub.add_parser("serve", help="HTTP API around the model (what the container runs)")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8100)
    v.set_defaults(func=cmd_serve)

    s = sub.add_parser("status", help="what the transcription worker has done")
    s.add_argument("--data-dir", required=True)
    s.set_defaults(func=lambda a: __import__("callasr.worker", fromlist=["status"]).status(a.data_dir))

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
