from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AnalysisMode = Literal["auto", "workplace", "dating"]
ResolvedMode = Literal["workplace", "dating"]
RadarLevel = Literal["low", "medium", "high"]


class RadarItem(BaseModel):
    label: str
    score: int = Field(ge=0, le=100)
    level: RadarLevel
    note: str | None = None


class SuggestedReply(BaseModel):
    style: str
    text: str


class SubtextBriefing(BaseModel):
    detected_mode: ResolvedMode
    truth: str
    core_intent: str
    action_items: list[str]
    radar: list[RadarItem]
    suggested_replies: list[SuggestedReply]


class RouterResult(BaseModel):
    mode: ResolvedMode
    confidence: int = Field(ge=0, le=100)
    reason: str


class AnalysisOutput(BaseModel):
    briefing: SubtextBriefing
    router: RouterResult | None = None
    provider: str
    model_label: str
    latency_ms: int
    window_turns_used: int


class SimulateRequest(BaseModel):
    platform: Literal["line", "slack", "telegram"] = "line"
    platform_user_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=4000)


class SimulateResponse(BaseModel):
    platform: str
    platform_user_id: str
    reply: str
