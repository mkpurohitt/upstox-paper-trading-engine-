"""Thesis agents, their decision journal and agent desks.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-30
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _id() -> sa.types.TypeEngine:  # type: ignore[type-arg]
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _json() -> sa.types.TypeEngine:  # type: ignore[type-arg]
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def _stamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("user_id", _id(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("thesis", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("spec", _json(), nullable=False),
        sa.Column("mandate", _json(), nullable=False),
        sa.Column("research", _json(), nullable=False),
        sa.Column("dsl", _json(), nullable=False),
        sa.Column("rules_summary", sa.Text(), nullable=False),
        sa.Column("validation", _json(), nullable=False),
        sa.Column("backtest_id", _id(), nullable=True),
        sa.Column("strategy_id", _id(), nullable=True),
        sa.Column("deployment_id", _id(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("pnl", sa.Float(), nullable=False),
        sa.Column("review", _json(), nullable=False),
        sa.Column("launched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("journal_cursor", _id(), nullable=False),
        sa.Column("id", _id(), autoincrement=True, nullable=False),
        *_stamps(),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_agents_user_id_users"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["backtest_id"], ["backtests.id"], name=op.f("fk_agents_backtest_id_backtests"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["strategy_id"], ["strategies.id"], name=op.f("fk_agents_strategy_id_strategies"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["deployment_id"], ["deployments.id"], name=op.f("fk_agents_deployment_id_deployments"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agents")),
    )
    op.create_index(op.f("ix_agents_user_id"), "agents", ["user_id"], unique=False)
    op.create_index(op.f("ix_agents_status"), "agents", ["status"], unique=False)

    op.create_table(
        "agent_events",
        sa.Column("agent_id", _id(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("level", sa.String(length=8), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("data", _json(), nullable=False),
        sa.Column("id", _id(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], name=op.f("fk_agent_events_agent_id_agents"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_events")),
    )
    op.create_index(op.f("ix_agent_events_agent_id"), "agent_events", ["agent_id"], unique=False)
    op.create_index(op.f("ix_agent_events_ts"), "agent_events", ["ts"], unique=False)

    op.create_table(
        "agent_desks",
        sa.Column("user_id", _id(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("allocation", sa.String(length=16), nullable=False),
        sa.Column("capital", sa.Float(), nullable=False),
        sa.Column("agent_ids", _json(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("id", _id(), autoincrement=True, nullable=False),
        *_stamps(),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_agent_desks_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_desks")),
    )
    op.create_index(op.f("ix_agent_desks_user_id"), "agent_desks", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_desks_user_id"), table_name="agent_desks")
    op.drop_table("agent_desks")
    op.drop_index(op.f("ix_agent_events_ts"), table_name="agent_events")
    op.drop_index(op.f("ix_agent_events_agent_id"), table_name="agent_events")
    op.drop_table("agent_events")
    op.drop_index(op.f("ix_agents_status"), table_name="agents")
    op.drop_index(op.f("ix_agents_user_id"), table_name="agents")
    op.drop_table("agents")
