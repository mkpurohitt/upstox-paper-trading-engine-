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


OPEN_STATES = ("pending", "open", "trigger_pending")


@job("sync_live_orders")
async def sync_live_orders(ctx: dict[str, Any]) -> dict[str, Any]:
    """Reconcile today's unfinished live orders with each broker's order book (fills, cancels, rejections placed or
    reported at the broker), so AlgoDesk's order log, trades and P&L follow what actually happened."""
    from datetime import datetime, time

    from algo_common.timeutils import IST, now_ist
    from algo_db.models import Order
    from broker_gateway.router import OrderRouter

    start = datetime.combine(now_ist().date(), time(0, 0), tzinfo=IST)
    async with session_scope() as db:
        pairs = (await db.execute(select(Order.user_id, Order.broker_connection_id).where(
            Order.mode == "live", Order.status.in_(OPEN_STATES), Order.created_at >= start,
            Order.broker_connection_id.is_not(None)).distinct())).all()
    done: dict[str, Any] = {}
    for user_id, conn_id in pairs:
        try:
            async with session_scope() as db:
                done[str(conn_id)] = await OrderRouter().sync_live(db, user_id, conn_id)
        except Exception as exc:  # one broker being down must not stop the others
            log.warning("brokers.order_sync_failed", connection=conn_id, error=str(exc)[:200])
            done[str(conn_id)] = "failed"
    return done


cron("sync_live_orders", second={0, 15, 30, 45})
