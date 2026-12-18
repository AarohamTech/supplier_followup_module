"""Speaker separation test on calls that are already transcribed, on the CPU only.

Runs pyannote on each recording and labels the stored transcript pieces with the voice that speaks
most during each piece (no re-transcription, so the GPU is not touched).

    CUDA_VISIBLE_DEVICES= CALLASR_MODELS=~/asr/models SERVICE_TOKEN=... \
        python tools/diarize_existing.py 1=/path/a.m4a 2=/path/b.m4a ...
"""
import json, os, sys, time, urllib.request

from callasr import diarize
from callasr.audio import load_audio, SAMPLE_RATE


def stored_transcript(upload_id: int) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:8400/v1/calls/{upload_id}",
                                 headers={"Authorization": "Bearer " + os.environ["SERVICE_TOKEN"]})
    view = json.load(urllib.request.urlopen(req, timeout=30))
    return view.get("transcribe") or {}


for arg in sys.argv[1:]:
    uid, path = arg.split("=", 1)
    wav = load_audio(path)
    t0 = time.monotonic()
    turns = diarize.turns(wav)
    took = time.monotonic() - t0
    print(f"\n=== upload {uid}: {os.path.basename(path)}  ({len(wav)/SAMPLE_RATE:.1f}s audio, separation {took:.1f}s on CPU)")
    print("voices:", sorted({t[2] for t in turns}) or "none found")
    print("raw turns:", ", ".join(f"{s:.1f}-{e:.1f}s {l}" for s, e, l in turns))
    tr = stored_transcript(int(uid))
    for seg in tr.get("segments", []):
        lbl = diarize._speaker_at(seg["start"], seg["end"], turns) if turns else None
        print(f"  [{seg['start']:5.1f}-{seg['end']:5.1f}s] {lbl or '?'}: {seg['text']}")
