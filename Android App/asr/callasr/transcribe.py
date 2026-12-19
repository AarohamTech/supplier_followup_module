"""One recording in, one transcript out (timestamped speech segments + full text, with speakers)."""
import logging
import os
import time

from . import diarize
from .audio import SAMPLE_RATE, load_audio, speech_segments

log = logging.getLogger("callasr.transcribe")


def transcribe_file(engine, path: str) -> dict:
    t0 = time.perf_counter()
    wav = load_audio(path)
    segments = speech_segments(wav)
    spk_turns, diarize_sec = [], 0.0
    if segments:
        t1 = time.perf_counter()
        try:
            spk_turns = diarize.turns(wav)
        except Exception:  # a speaker-separation failure must never lose the transcript
            log.exception(f"speaker separation failed for {os.path.basename(path)}; continuing without")
        diarize_sec = time.perf_counter() - t1
        segments = diarize.split(segments, spk_turns, wav)
    texts = engine.transcribe([s.audio for s in segments])
    parts = []
    for s, t in zip(segments, texts):
        if t:
            part = {"start": round(s.start, 2), "end": round(s.end, 2), "text": t}
            if s.speaker:
                part["speaker"] = s.speaker
            parts.append(part)
    speakers = sorted({p["speaker"] for p in parts if "speaker" in p})
    return {
        "file": os.path.basename(path),
        "duration_sec": round(len(wav) / SAMPLE_RATE, 1),
        "processing_sec": round(time.perf_counter() - t0, 2),
        "text": " ".join(p["text"] for p in parts),
        "segments": parts,
        "speakers": speakers,                           # ["A", "B"]; [] when separation is off
        "diarization": {"model": diarize.REPO if spk_turns else None, "seconds": round(diarize_sec, 2)},
    }
