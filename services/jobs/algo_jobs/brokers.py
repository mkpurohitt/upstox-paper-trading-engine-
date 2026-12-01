"""Broker instrument masters: refresh after a login and every trading morning for every broker in use."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from algo_common.logging import get_logger
from algo_db.models import BrokerConnection
from algo_db.session import session_scope
from algo_jobs.registry import cron, job
from broker_gateway import masters
from broker_gateway.connections import build_adapter

log = get_logger("jobs.brokers")


@job("refresh_broker_master")
async def refresh_broker_master(ctx: dict[str, Any], connection_id: int, force: bool = False) -> dict[str, Any]:
    async with session_scope() as db:
        conn = await db.get(BrokerConnection, connection_id)
        if conn is None:
            return {"status": "missing"}
        adapter = build_adapter(conn)
    if adapter.master_spec is None:
        return {"status": "no_master"}
    try:
        status = await masters.refresh(adapter, force=force)
        return {"status": "ok", "rows": status.get("rows")}
    except Exception as exc:
        log.warning("brokers.master_refresh_failed", broker=adapter.name, error=str(exc))
        return {"status": "failed", "error": str(exc)[:300]}
    finally:
        await adapter.close()


@job("refresh_broker_masters")
async def refresh_broker_masters(ctx: dict[str, Any]) -> dict[str, Any]:
    """One refresh per broker that has a connected account (masters are shared by everyone on that broker)."""
    async with session_scope() as db:
        rows = (await db.execute(select(BrokerConnection.id, BrokerConnection.broker)
                                 .where(BrokerConnection.status == "connected").order_by(BrokerConnection.id))).all()
    seen: dict[str, int] = {}
    for conn_id, broker in rows:
        seen.setdefault(broker, conn_id)
    done = {}
    for broker, conn_id in seen.items():
        done[broker] = (await refresh_broker_master(ctx, conn_id))["status"]
    return done


cron("refresh_broker_masters", hour={2, 3}, minute={5})  # 07:35-08:35 IST window (UTC hours)
