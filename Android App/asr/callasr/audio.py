"""Audio loading and speech segmentation.

Calls are decoded with ffmpeg to 16 kHz mono (what the models were trained on), cleaned up a little,
then cut into speech segments at pauses. Conformer models are most accurate on short utterances; long
stretches of audio, silence and hold music make them drift or invent words.
"""
import subprocess
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000


def load_audio(path: str) -> np.ndarray:
    """Any format ffmpeg reads -> float32 mono 16 kHz. An 80 Hz high-pass removes handling noise and
    hum; gentle dynamic normalisation evens out the near (loud) and far (quiet) sides of the call."""
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", path,
        "-af", "highpass=f=80,dynaudnorm=f=250:g=15:p=0.9",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


@dataclass
class Segment:
    start: float  # seconds
    end: float
    audio: np.ndarray
    speaker: str | None = None   # "A", "B", ... when speaker separation ran (diarize.py)


_vad = None


def speech_segments(wav: np.ndarray, max_sec: float = 20.0) -> list:
    """Silero VAD: speech regions, split at pauses, none longer than max_sec."""
    global _vad
    import torch
    from silero_vad import get_speech_timestamps, load_silero_vad

    if _vad is None:
        _vad = load_silero_vad()
    stamps = get_speech_timestamps(
        torch.from_numpy(wav), _vad, sampling_rate=SAMPLE_RATE,
        threshold=0.4,                 # phone audio: a little more sensitive than the default 0.5
        min_speech_duration_ms=250,
        min_silence_duration_ms=300,   # split at short pauses between phrases
        max_speech_duration_s=max_sec,
        speech_pad_ms=200,             # keep word edges
    )
    return [
        Segment(s["start"] / SAMPLE_RATE, s["end"] / SAMPLE_RATE, wav[s["start"]:s["end"]])
        for s in stamps
    ]
