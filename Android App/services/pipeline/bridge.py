"""The one request per call to H-Connect: PUT /api/bridge/calls/{external_ref}.

Everything H-Connect needs about a call travels together, so there is never a call without its
tasks, or tasks without their call: details, owner, summary, mood, sentiment, transcript and tasks.
Idempotent: sending the same call again updates it (and its tasks, matched by their external_ref).
Contract: docs/hconnect-calls-bridge.md.
"""
import os

EXTERNAL_SYSTEM = "callsync"
# Tasks below this confidence are still sent, flagged review_suggested, so H-Connect can show them apart.
REVIEW_BELOW = float(os.environ.get("HCONNECT_REVIEW_BELOW", "0.6"))
TRANSCRIPT_MAX_CHARS = 20000

PRIORITY = {"high": "HIGH", "medium": "MEDIUM", "low": "LOW"}
# H-Connect validates strictly (422): only these directions. The phone also reports "rejected" / "other".
DIRECTION = {"incoming": "incoming", "outgoing": "outgoing", "missed": "missed", "rejected": "missed"}
MOODS = {"satisfied", "neutral", "confused", "worried", "frustrated", "angry", "unclear"}
RISKS = {"none", "low", "medium", "high"}
SENTIMENT_LABELS = {"positive", "neutral", "negative"}
TRENDS = {"improved", "worsened", "steady"}


def _cut(text, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _clamp(x, lo: float, hi: float):
    try:
        return min(hi, max(lo, float(x)))
    except (TypeError, ValueError):
        return None


ROLES = {"owner", "contact", "other", "unknown"}


def turns(transcript: dict, analysis: dict) -> list:
    """The conversation as speaker turns: consecutive pieces by the same voice are joined.
    Empty when the call was not split by speaker. role comes from the analysis (owner / contact)."""
    roles = {s.get("label"): s.get("role") for s in (analysis.get("speakers") or []) if isinstance(s, dict)}
    out, used = [], 0
    for seg in transcript.get("segments") or []:
        label, text = seg.get("speaker"), str(seg.get("text") or "").strip()
        if not label or not text:
            continue
        if out and out[-1]["speaker"] == label:
            out[-1]["end"] = round(float(seg.get("end", 0)), 2)
            out[-1]["text"] += " " + text
        else:
            out.append({"speaker": label, "role": roles.get(label) if roles.get(label) in ROLES else "unknown",
                        "start": round(float(seg.get("start", 0)), 2), "end": round(float(seg.get("end", 0)), 2),
                        "text": text})
        used += len(text) + 1
        if used > TRANSCRIPT_MAX_CHARS:
            break
    return out


def call_ref(upload_id: int) -> str:
    return f"CALL-{upload_id}"


def build(upload_id: int, meta: dict, transcript: dict, sentiment, analysis: dict) -> dict:
    """Body for H-Connect. Every value is kept inside H-Connect's validation rules (lengths, enums,
    ranges), so a call is never refused with 422 for something we could have fixed here."""
    call = meta.get("call") or {}
    user = meta.get("user")
    ref = call_ref(upload_id)
    overall = (sentiment or {}).get("overall") or {}
    text = (transcript or {}).get("text") or ""
    trend = ((sentiment or {}).get("trend") or {}).get("direction")
    duration = (transcript or {}).get("duration_sec") or call.get("call_duration_sec")
    return {
        "external_system": EXTERNAL_SYSTEM,
        "external_ref": ref,
        # whose call: the H-Connect user who was signed in on the phone (null for old app versions)
        "owner": None if not user else {
            "hconnect_user_id": user.get("id"), "username": user.get("username") or "",
            "email": user.get("email"), "display_name": user.get("name"),
            # the company the phone signed in to (101 / 102); H-Connect keeps the two apart
            "company_code": user.get("company_code"),
        },
        "call": {
            "contact_name": call.get("contact_name"),
            "phone_number": call.get("phone_number"),
            # the user's own number this call used (SIM, or Google's number hint); app 1.7.0+
            "owner_number": _cut((meta.get("metadata") or {}).get("owner_number"), 32) or None,
            "owner_number_source": (meta.get("metadata") or {}).get("owner_number_source")
            if (meta.get("metadata") or {}).get("owner_number_source") in ("sim", "hint") else None,
            "direction": DIRECTION.get(str(call.get("call_direction") or "").lower()),
            "started_at": call.get("call_started_at") or call.get("recorded_at"),
            "duration_sec": _clamp(duration, 0, 86400),
            "received_at": meta.get("received_at"),
        },
        "summary": _cut(analysis.get("summary"), 1000),
        "contact_mood": analysis.get("contact_mood") if analysis.get("contact_mood") in MOODS else "unclear",
        "complaint": bool(analysis.get("complaint")),
        "escalation_risk": analysis.get("escalation_risk") if analysis.get("escalation_risk") in RISKS else "none",
        "mood_reason": _cut(analysis.get("mood_reason"), 300),
        "sentiment": None if overall.get("label") not in SENTIMENT_LABELS else {
            "label": overall.get("label"),
            "score": _clamp(overall.get("score"), -1, 1),
            "negative_share": _clamp((sentiment or {}).get("negative_share"), 0, 1),
            "trend": trend if trend in TRENDS else None,
        },
        "transcript": {
            "language": "mr",
            "text": text[:TRANSCRIPT_MAX_CHARS],
            "truncated": len(text) > TRANSCRIPT_MAX_CHARS,
            "turns": turns(transcript, analysis),
        },
        "tasks": [
            {
                "external_ref": f"{ref}-T{i}",
                "title": _cut(t["title"], 120),
                "description": _cut(t.get("description"), 1000),
                "priority": PRIORITY.get(str(t.get("priority")).lower(), "MEDIUM"),
                "due_date": t.get("due_date"),
                "evidence": _cut(t.get("evidence"), 300),
                "confidence": _clamp(t.get("confidence"), 0, 1) or 0.0,
                "review_suggested": (_clamp(t.get("confidence"), 0, 1) or 0) < REVIEW_BELOW,
            }
            for i, t in enumerate((analysis.get("tasks") or [])[:10], start=1)
        ],
        "generated_by": {"model": analysis.get("model"), "sentiment_model": (sentiment or {}).get("model")},
    }
