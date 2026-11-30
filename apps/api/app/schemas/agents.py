"""Thesis agents and agent desks."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORM

AgentMode = Literal["paper", "notify"]
Allocation = Literal["equal", "inverse_vol", "confidence"]


class MandateIn(BaseModel):
    capital: float = Field(default=500_000, ge=10_000, le=100_000_000, description="₹ the agent may deploy")
    max_loss: float | None = Field(default=None, gt=0, description="₹ loss budget; the agent pauses itself when reached")
    mode: AgentMode = Field(default="paper", description="paper = simulated fills, notify = signals only")
    days: int = Field(default=30, ge=1, le=365, description="term; the agent stops (and squares off) when it ends")
    auto_pause: bool = Field(default=True, description="pause when the thesis is invalidated")
    square_off_on_stop: bool = True


class MandatePatch(BaseModel):
    capital: float | None = Field(default=None, ge=10_000, le=100_000_000)
    max_loss: float | None = Field(default=None, gt=0)
    days: int | None = Field(default=None, ge=1, le=365)
    auto_pause: bool | None = None
    square_off_on_stop: bool | None = None


class AgentCreate(BaseModel):
    thesis: str = Field(min_length=12, max_length=2000, description="your market view in plain English")
    name: str | None = Field(default=None, max_length=120)
    mandate: MandateIn = Field(default_factory=MandateIn)


class AgentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    mandate: MandatePatch | None = None


class AgentRevise(BaseModel):
    thesis: str = Field(min_length=12, max_length=2000)


class AgentLaunch(BaseModel):
    mode: AgentMode | None = None
    acknowledge_risk: bool = Field(description="user confirmed the risk disclosure")
    accept_weak: bool = Field(default=False, description="required to launch an agent whose validation was weak")


class AgentSummary(ORM):
    id: int
    name: str
    thesis: str
    status: str
    confidence: float
    pnl: float
    deployment_id: int | None = None
    strategy_id: int | None = None
    backtest_id: int | None = None
    created_at: datetime
    launched_at: datetime | None = None
    expires_at: datetime | None = None
    last_review_at: datetime | None = None
    direction: str = ""
    symbols: list[str] = []
    mode: str = "paper"
    capital: float = 0.0
    drift_status: str | None = None


class AgentOut(AgentSummary):
    spec: dict[str, Any]
    mandate: dict[str, Any]
    research: dict[str, Any]
    dsl: dict[str, Any]
    rules_summary: str
    validation: dict[str, Any]
    review: dict[str, Any]
    backtest_status: str | None = None
    backtest_progress: float | None = None
    backtest_error: str | None = None
    equity_curve: list[dict[str, Any]] = []
    deployment_status: str | None = None


class AgentEventOut(ORM):
    id: int
    ts: datetime
    kind: str
    level: str
    title: str
    body: str
    data: dict[str, Any]


class ThesisExample(BaseModel):
    title: str
    thesis: str
    style: str


class DeskIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    allocation: Allocation = "equal"
    capital: float = Field(default=1_000_000, ge=10_000, le=500_000_000)
    agent_ids: list[int] = Field(min_length=1, max_length=12)
    notes: str = Field(default="", max_length=2000)


class DeskOut(ORM):
    id: int
    name: str
    allocation: str
    capital: float
    agent_ids: list[int]
    notes: str
    created_at: datetime
    agents: list[AgentSummary] = []
    analysis: dict[str, Any] = {}


class DeskLaunchResult(BaseModel):
    launched: list[int]
    skipped: list[dict[str, Any]]
