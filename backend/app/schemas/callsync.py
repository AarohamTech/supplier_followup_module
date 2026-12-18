"""Wire types for `PUT /api/bridge/calls/{external_ref}` (Call Recording Sync).

One request carries one recorded call and every task the AI found in it. The
contract is HCONNECT_HANDOFF.md §3. Unknown extra fields are ignored, not
rejected: callsync may add some later (call category, speaker labels).

The HELI-style analysis fields (`title`, `summary_points`, `decisions`,
`transcript.turns[].text_en`, and the task hints) are optional. Text that is too
long or lists that are too long are cut to size here instead of rejected, so an
over-long AI answer never makes callsync lose the whole call.
"""
from datetime import date, datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

Mood = Literal["satisfied", "neutral", "confused", "worried", "frustrated", "angry", "unclear"]
Risk = Literal["none", "low", "medium", "high"]
Role = Literal["owner", "contact", "other", "unknown"]


def _clip(limit: int):
    """Trim a string (None → "") to `limit` characters instead of rejecting it."""
    def run(value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, str):
            value = " ".join(value.split())
            return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"
        return value
    return BeforeValidator(run)


def _first(limit: int):
    """Keep the first `limit` list items (None → [])."""
    def run(value: Any) -> Any:
        if value is None:
            return []
        return value[:limit] if isinstance(value, list) else value
    return BeforeValidator(run)


def _role(value: Any) -> Any:
    return value if value in ("owner", "contact", "other", "unknown") else "unknown"


Point = Annotated[str, _clip(300)]


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CallOwner(_In):
    #: `user.id` from /api/auth/me on the phone that recorded the call.
    hconnect_user_id: Optional[int] = None
    username: Optional[str] = Field(default=None, max_length=128)
    email: Optional[str] = Field(default=None, max_length=255)
    display_name: Optional[str] = Field(default=None, max_length=128)
    #: Company the person signed in to on the phone (101 / 102). Decides which
    #: company's data the call is stored in; see `routers/bridge_calls.py`.
    company_code: Optional[str] = Field(default=None, max_length=16)


class CallDetails(_In):
    contact_name: Optional[str] = Field(default=None, max_length=255)
    phone_number: Optional[str] = Field(default=None, max_length=32)
    direction: Optional[Literal["incoming", "outgoing", "missed"]] = None
    started_at: Optional[datetime] = None
    duration_sec: Optional[float] = Field(default=None, ge=0)
    received_at: Optional[datetime] = None


class CallSentiment(_In):
    label: Optional[Literal["positive", "neutral", "negative"]] = None
    score: Optional[float] = Field(default=None, ge=-1, le=1)
    negative_share: Optional[float] = Field(default=None, ge=0, le=1)
    trend: Optional[Literal["improved", "worsened", "steady"]] = None


class CallTurn(_In):
    """One speaker's turn (HCONNECT_SPEAKER_TURNS.md), plus its English translation."""
    speaker: Annotated[str, _clip(8)] = ""
    role: Annotated[Role, BeforeValidator(_role)] = "unknown"
    start: Optional[float] = Field(default=None, ge=0)
    end: Optional[float] = Field(default=None, ge=0)
    #: What was said, as transcribed (Marathi, Devanagari).
    text: Annotated[str, _clip(4000)] = ""
    #: English translation of `text`; empty when callsync did not translate.
    text_en: Annotated[str, _clip(4000)] = ""


class CallTranscript(_In):
    language: Optional[str] = Field(default=None, max_length=8)
    text: str = Field(default="", max_length=20000)
    truncated: bool = False
    #: The conversation split by voice, in time order; [] when not split.
    turns: Annotated[list[CallTurn], _first(400)] = Field(default_factory=list)


class CallTaskIn(_In):
    external_ref: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    priority: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    due_date: Optional[date] = None
    evidence: str = Field(default="", max_length=300)
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    review_suggested: bool = False
    #: Who the call says should do it ("Prasad"), when that is not the owner.
    #: Matched to an H-Connect user; the owner keeps the task when it does not match.
    assignee_hint: Annotated[str, _clip(128)] = ""
    #: Supplier and PO number mentioned for this task, used to link the task.
    supplier_hint: Annotated[str, _clip(255)] = ""
    po_hint: Annotated[str, _clip(64)] = ""


class BridgeCallIn(_In):
    external_system: Literal["callsync"]
    external_ref: str = Field(min_length=1, max_length=64)
    owner: Optional[CallOwner] = None
    call: CallDetails = Field(default_factory=CallDetails)
    #: Short title for the call (HELI style, 5-8 words).
    title: Annotated[str, _clip(120)] = ""
    summary: str = Field(default="", max_length=1000)
    #: 3-6 bullet points on what was discussed.
    summary_points: Annotated[list[Point], _first(8)] = Field(default_factory=list)
    #: Decisions, numbers and dates agreed in the call.
    decisions: Annotated[list[Point], _first(8)] = Field(default_factory=list)
    #: The supplier and the PO number the call was mostly about, if said.
    supplier_hint: Annotated[str, _clip(255)] = ""
    po_hint: Annotated[str, _clip(64)] = ""
    contact_mood: Mood = "unclear"
    complaint: bool = False
    escalation_risk: Risk = "none"
    mood_reason: str = Field(default="", max_length=300)
    sentiment: Optional[CallSentiment] = None
    transcript: Optional[CallTranscript] = None
    tasks: list[CallTaskIn] = Field(default_factory=list, max_length=10)
    generated_by: Optional[dict] = None


class BridgeCallTaskOut(BaseModel):
    external_ref: str
    task_id: int
    created: bool


class BridgeCallOut(BaseModel):
    call_id: int
    created: bool
    tasks: list[BridgeCallTaskOut]
    #: True when the owner was missing or matched no active account here: the
    #: call is stored and its tasks sit unassigned on the staff board.
    unmapped_owner: bool
