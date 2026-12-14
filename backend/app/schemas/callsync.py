"""Wire types for `PUT /api/bridge/calls/{external_ref}` (Call Recording Sync).

One request carries one recorded call and every task the AI found in it. The
contract is HCONNECT_HANDOFF.md §3. Unknown extra fields are ignored, not
rejected: callsync may add some later (call category, speaker labels).
"""
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Mood = Literal["satisfied", "neutral", "confused", "worried", "frustrated", "angry", "unclear"]
Risk = Literal["none", "low", "medium", "high"]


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


class CallTranscript(_In):
    language: Optional[str] = Field(default=None, max_length=8)
    text: str = Field(default="", max_length=20000)
    truncated: bool = False


class CallTaskIn(_In):
    external_ref: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    priority: Literal["LOW", "MEDIUM", "HIGH"] = "MEDIUM"
    due_date: Optional[date] = None
    evidence: str = Field(default="", max_length=300)
    confidence: Optional[float] = Field(default=None, ge=0, le=1)
    review_suggested: bool = False


class BridgeCallIn(_In):
    external_system: Literal["callsync"]
    external_ref: str = Field(min_length=1, max_length=64)
    owner: Optional[CallOwner] = None
    call: CallDetails = Field(default_factory=CallDetails)
    summary: str = Field(default="", max_length=1000)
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
