"""Speech-recognition accuracy on Google FLEURS Marathi (public read speech with checked transcripts),
through the running transcription API, as recorded and degraded to sound like a phone call.

    python tools/eval_asr.py [--limit N] [--split test]

Downloads the FLEURS Marathi split once into samples/fleurs_mr/. Needs CALLASR_API_TOKEN
(source ~/asr/api.env) and the callasr-api container. Prints WER/CER for both conditions and the
worst examples; writes out/fleurs_eval.json.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from callasr.__main__ import normalize  # noqa: E402
from callasr.client import RemoteASR  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "samples", "fleurs_mr")
# Phone channel: 8 kHz narrow band (300-3400 Hz), mono, low-bitrate AAC like a dialer's call recording.
PHONE_FILTER = "highpass=f=300,lowpass=f=3400,aresample=8000"


def download(split: str) -> list:
    from huggingface_hub import hf_hub_download
    os.makedirs(DATA, exist_ok=True)
    tsv = hf_hub_download("google/fleurs", f"data/mr_in/{split}.tsv", repo_type="dataset", local_dir=DATA)
    audio_dir = os.path.join(DATA, "audio", split)
    if not os.path.isdir(audio_dir):
        tar = hf_hub_download("google/fleurs", f"data/mr_in/audio/{split}.tar.gz", repo_type="dataset", local_dir=DATA)
        os.makedirs(os.path.dirname(audio_dir), exist_ok=True)
        with tarfile.open(tar) as t:
            t.extractall(os.path.dirname(audio_dir), filter="data")
    rows = []
    with open(tsv, encoding="utf-8") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            # id, file_name, raw_transcription, transcription, phonemes, num_samples, gender
            path = os.path.join(audio_dir, r[1])
            if os.path.exists(path):
                rows.append({"file": path, "ref": r[2]})
    return rows


def to_phone(src: str, dst: str) -> None:
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-af", PHONE_FILTER,
                    "-ac", "1", "-c:a", "aac", "-b:a", "24k", dst], check=True)


def main():
    import jiwer
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--split", default="test")
    args = p.parse_args()

    rows = download(args.split)
    if args.limit:
        rows = rows[: args.limit]
    asr = RemoteASR(os.environ.get("CALLASR_API_URL", "http://127.0.0.1:8100"), os.environ.get("CALLASR_API_TOKEN", ""))
    print(f"{len(rows)} FLEURS Marathi recordings ({args.split})", flush=True)

    results = {"clean": [], "phone": []}
    audio_sec = {"clean": 0.0, "phone": 0.0}
    proc_sec = {"clean": 0.0, "phone": 0.0}
    tmp = tempfile.mkdtemp(prefix="fleurs-")
    started = time.monotonic()
    for i, r in enumerate(rows, 1):
        phone = os.path.join(tmp, "phone.m4a")
        to_phone(r["file"], phone)
        for cond, path in (("clean", r["file"]), ("phone", phone)):
            out = asr.transcribe_file(path)
            audio_sec[cond] += out["duration_sec"]
            proc_sec[cond] += out["processing_sec"]
            results[cond].append({"file": os.path.basename(r["file"]), "ref": r["ref"], "hyp": out["text"]})
        if i % 25 == 0:
            print(f"  {i}/{len(rows)}  ({time.monotonic() - started:.0f}s)", flush=True)

    summary = {}
    for cond, items in results.items():
        refs = [normalize(x["ref"]) for x in items]
        hyps = [normalize(x["hyp"]) for x in items]
        keep = [k for k, ref in enumerate(refs) if ref]
        refs, hyps = [refs[k] for k in keep], [hyps[k] for k in keep]
        for k, x in zip(keep, [items[k] for k in keep]):
            x["wer"] = jiwer.wer(refs[keep.index(k)], hyps[keep.index(k)])
        summary[cond] = {
            "utterances": len(refs),
            "hours": round(audio_sec[cond] / 3600, 2),
            "wer": round(jiwer.wer(refs, hyps), 4),
            "cer": round(jiwer.cer(refs, hyps), 4),
            "speed_x_realtime": round(audio_sec[cond] / max(proc_sec[cond], 1e-6)),
        }
    print("\n=== FLEURS Marathi, IndicConformer 600M (multi-rnnt)")
    for cond, s in summary.items():
        print(f"  {cond:6s} WER {s['wer']:.1%}  CER {s['cer']:.1%}   {s['utterances']} utts, "
              f"{s['hours']} h, {s['speed_x_realtime']}x real time")

    print("\n=== examples (phone quality): best, median, worst")
    scored = sorted((x for x in results["phone"] if "wer" in x), key=lambda x: x["wer"])
    for label, x in (("best", scored[0]), ("median", scored[len(scored) // 2]), ("worst", scored[-1])):
        print(f"  [{label}] WER {x['wer']:.0%}\n    REF: {x['ref']}\n    ASR: {x['hyp']}")

    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    with open(os.path.join(ROOT, "out", "fleurs_eval.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "results": results}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
