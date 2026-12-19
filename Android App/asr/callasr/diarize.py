"""Speaker separation ("diarization"): who speaks when, so each transcript piece gets a speaker.

Phone recordings are mono (both people mixed in one channel), so the voices are told apart by
sound, not by channel: pyannote's speaker-diarization-community-1 finds "Speaker A 0.9-4.1 s,
Speaker B 4.3-9.8 s, ...". The speech pieces from Silero VAD are then cut at speaker changes, so
every piece sent to speech-to-text has one speaker.

Labels are A, B, C in order of first speaking. Which one is our team member and which is the
contact is decided later, from what they say (analysis-api).

Model: a gated Hugging Face repo (accept its terms once with the account whose token is used);
downloaded into CALLASR_MODELS/pyannote-community-1 and loaded from there (no internet at runtime).
Off when CALLASR_DIARIZE=0, or when the model is not present: transcripts then have no speakers.
"""
import logging
import os

import numpy as np

from .audio import SAMPLE_RATE, Segment

log = logging.getLogger("callasr.diarize")

REPO = os.environ.get("CALLASR_DIARIZE_MODEL", "pyannote/speaker-diarization-community-1")
MAX_SPEAKERS = int(os.environ.get("CALLASR_MAX_SPEAKERS", "3"))
# A phone call has two sides. Left free (1), pyannote often merges two voices on narrow-band phone
# audio into one (2 of our first 3 calls); asking for at least 2 split them sensibly.
MIN_SPEAKERS = int(os.environ.get("CALLASR_MIN_SPEAKERS", "2"))
MIN_PIECE_SEC = 0.4      # shorter slivers at a speaker change are merged into the neighbour

_pipeline = None
_failed = None


def model_dir() -> str:
    from .engines import MODELS_DIR
    return os.path.join(MODELS_DIR, "pyannote-" + REPO.split("/")[-1].replace("speaker-diarization-", ""))


def download() -> str:
    """One-time, with network and an accepted-terms HF token: fetch the model into the models folder."""
    from huggingface_hub import snapshot_download
    path = model_dir()
    snapshot_download(REPO, local_dir=path)
    return path


def enabled() -> bool:
    return os.environ.get("CALLASR_DIARIZE", "1") != "0" and os.path.exists(os.path.join(model_dir(), "config.yaml"))


def _load():
    global _pipeline, _failed
    if _pipeline is not None or _failed:
        return _pipeline
    try:
        import torch
        from pyannote.audio import Pipeline
        p = Pipeline.from_pretrained(model_dir())
        if torch.cuda.is_available():
            p.to(torch.device("cuda"))
        _pipeline = p
        log.info(f"speaker separation ready ({REPO}, {'GPU' if torch.cuda.is_available() else 'CPU'})")
    except Exception as e:  # never stop transcription because of this step
        _failed = f"{type(e).__name__}: {e}"
        log.exception("speaker separation unavailable; transcripts will have no speakers")
    return _pipeline


def status() -> dict:
    """For /health: is speaker separation on, loaded, or why not."""
    if not enabled():
        return {"enabled": False, "reason": "off (CALLASR_DIARIZE=0)" if os.environ.get("CALLASR_DIARIZE") == "0"
                else f"model not found in {model_dir()}"}
    return {"enabled": True, "model": REPO, "loaded": _pipeline is not None, "error": _failed}


def turns(wav: np.ndarray) -> list:
    """[(start, end, "A"|"B"|...)] sorted by time, without overlaps. [] when off or on failure."""
    if not enabled() or _load() is None:
        return []
    import torch
    try:
        out = _pipeline({"waveform": torch.from_numpy(wav).unsqueeze(0), "sample_rate": SAMPLE_RATE},
                        min_speakers=MIN_SPEAKERS, max_speakers=MAX_SPEAKERS)
    finally:
        # The GPU is shared with other services: hand back the memory this call used.
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    # pyannote 4 returns an object with both views; "exclusive" has no overlapping speech
    ann = getattr(out, "exclusive_speaker_diarization", None) or getattr(out, "speaker_diarization", None) or out
    raw = sorted(((float(s.start), float(s.end), str(lbl)) for s, _, lbl in ann.itertracks(yield_label=True)),
                 key=lambda t: t[0])
    names = {}
    for _, _, lbl in raw:
        names.setdefault(lbl, chr(ord("A") + len(names)))
    return [(s, e, names[lbl]) for s, e, lbl in raw if e > s]


def _speaker_at(start: float, end: float, spk_turns: list):
    """Speaker with the most overlap with [start, end], or None."""
    best, best_overlap = None, 0.0
    for s, e, lbl in spk_turns:
        if e <= start:
            continue
        if s >= end:
            break
        overlap = min(e, end) - max(s, start)
        if overlap > best_overlap:
            best, best_overlap = lbl, overlap
    return best


def split(segments: list, spk_turns: list, wav: np.ndarray) -> list:
    """Cut speech pieces at speaker changes and label them. Without turns, pieces pass through unlabelled."""
    if not spk_turns:
        return segments
    out = []
    for seg in segments:
        cuts = sorted({seg.start, seg.end} | {b for s, e, _ in spk_turns for b in (s, e) if seg.start < b < seg.end})
        pieces = []
        for a, b in zip(cuts, cuts[1:]):
            lbl = _speaker_at(a, b, spk_turns)
            if pieces and (lbl == pieces[-1][2] or b - a < MIN_PIECE_SEC or lbl is None):
                pieces[-1][1] = b                      # same speaker, or a sliver: extend the previous piece
            else:
                pieces.append([a, b, lbl])
        if len(pieces) > 1 and pieces[0][1] - pieces[0][0] < MIN_PIECE_SEC:   # sliver at the start
            pieces[1][0] = pieces[0][0]
            pieces.pop(0)
        for a, b, lbl in pieces:
            i, j = int(a * SAMPLE_RATE), int(b * SAMPLE_RATE)
            out.append(Segment(a, b, wav[i:j], lbl or _speaker_at(seg.start, seg.end, spk_turns)))
    return out
