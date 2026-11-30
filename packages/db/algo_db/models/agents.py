"""Thesis agents: a plain-English market view turned into researched, validated, monitored rules.

An agent owns the whole lifecycle of one idea: research brief -> rules (strategy DSL) -> validation backtest ->
paper/notify deployment -> decision journal and periodic reviews (thesis invalidation, live-vs-backtest drift,
mandate limits). Desks group agents into a portfolio with an allocation method.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from algo_db.base import Base, BigIntId, IdMixin, TimestampMixin, utcnow


class Agent(IdMixin, TimestampMixin, Base):
    __tablename__ = "agents"

    user_id: Mapped[int] = mapped_column(BigIntId, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    thesis: Mapped[str] = mapped_column(Text)
    # draft | validating | ready | weak | failed | running | paused | stopped | invalidated | expired
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    spec: Mapped[dict[str, Any]] = mapped_column(default=dict)  # parsed thesis: direction, symbols, horizon, invalidation
    mandate: Mapped[dict[str, Any]] = mapped_column(default=dict)  # capital, max loss, mode, days, auto-pause
    research: Mapped[dict[str, Any]] = mapped_column(default=dict)  # evidence items + alignment score + brief
    dsl: Mapped[dict[str, Any]] = mapped_column(default=dict)
    rules_summary: Mapped[str] = mapped_column(Text, default="")
    validation: Mapped[dict[str, Any]] = mapped_column(default=dict)  # in/out-of-sample stats, Monte Carlo, confidence
    backtest_id: Mapped[int | None] = mapped_column(BigIntId, ForeignKey("backtests.id", ondelete="SET NULL"))
    strategy_id: Mapped[int | None] = mapped_column(BigIntId, ForeignKey("strategies.id", ondelete="SET NULL"))
    deployment_id: Mapped[int | None] = mapped_column(BigIntId, ForeignKey("deployments.id", ondelete="SET NULL"))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    pnl: Mapped[float] = mapped_column(Float, default=0.0)
    review: Mapped[dict[str, Any]] = mapped_column(default=dict)  # last review: drift, invalidation, notes
    launched_at: Mapped[datetime | None] = mapped_column()
    expires_at: Mapped[datetime | None] = mapped_column()
    last_review_at: Mapped[datetime | None] = mapped_column()
    journal_cursor: Mapped[int] = mapped_column(BigIntId, default=0)  # last deployment log id narrated


class AgentEvent(IdMixin, Base):
    """One entry of an agent's decision journal (plain English, newest first in the UI)."""

    __tablename__ = "agent_events"

    agent_id: Mapped[int] = mapped_column(BigIntId, ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    # research | rules | validation | launch | decision | review | drift | invalidation | mandate | control | note
    kind: Mapped[str] = mapped_column(String(16), default="note")
    level: Mapped[str] = mapped_column(String(8), default="info")  # info | good | warn | bad
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)


class AgentDesk(IdMixin, TimestampMixin, Base):
    """A portfolio of agents with an allocation method (equal weight / inverse volatility / confidence weighted)."""

    __tablename__ = "agent_desks"

    user_id: Mapped[int] = mapped_column(BigIntId, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    allocation: Mapped[str] = mapped_column(String(16), default="equal")  # equal | inverse_vol | confidence
    capital: Mapped[float] = mapped_column(Float, default=1_000_000.0)
    agent_ids: Mapped[list[Any]] = mapped_column(default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
