"""Live orders follow the broker's own order book (fills, cancels and rejections that happen after the order was sent)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from tests.conftest import register


def _run(client, fn):
    from algo_db.session import session_scope

    async def go():
        async with session_scope() as db:
            return await fn(db)

    return client.portal.call(go)


def _setup(client):
    from algo_db.models import BrokerConnection, Order, User

    email = f"sync-{uuid.uuid4().hex[:8]}@example.com"
    register(client, email)

    async def make(db):
        from sqlalchemy import select

        from algo_common.timeutils import utcnow

        user = (await db.execute(select(User).where(User.email == email))).scalar_one()
        a = BrokerConnection(user_id=user.id, broker="xts", label="A", client_id="CA", status="connected")
        b = BrokerConnection(user_id=user.id, broker="xts", label="B", client_id="CB", status="connected")
        db.add_all([a, b])
        await db.flush()

        def order(conn, status, mode="live", **kw):
            return Order(user_id=user.id, broker="xts", broker_connection_id=conn.id if conn else None, mode=mode,
                         client_order_id=uuid.uuid4().hex[:20], broker_order_id=kw.pop("boid", uuid.uuid4().hex[:8]),
                         symbol="NSE:SBIN", exchange="NSE", side="BUY", quantity=10, status=status, algo_id="ALGO-T", **kw)

        rows = [order(a, "pending", boid="A1"), order(a, "complete"), order(b, "open", boid="B1"), order(None, "pending", mode="paper"),
                order(a, "pending", created_at=utcnow() - timedelta(days=2))]
        db.add_all(rows)
        await db.flush()
        return user.id, a.id, b.id, rows[0].id

    return _run(client, make)


def test_sync_job_reconciles_each_account_and_survives_a_broken_one(client, monkeypatch):
    from algo_jobs.brokers import sync_live_orders
    from broker_gateway.base import BrokerError
    from broker_gateway.router import OrderRouter

    uid, a, b, _ = _setup(client)
    calls = []

    async def fake_sync(self, db, user_id, connection_id):
        calls.append((user_id, connection_id))
        if connection_id == b:
            raise BrokerError("broker down")
        return 1

    monkeypatch.setattr(OrderRouter, "sync_live", fake_sync)
    out = client.portal.call(sync_live_orders, {})
    mine = {c for u, c in calls if u == uid}
    assert mine == {a, b}  # paper, finished and old orders do not trigger a sync
    assert out[str(a)] == 1 and out[str(b)] == "failed"


def test_sync_live_applies_fills_and_status_from_the_broker_book(client, monkeypatch):
    from algo_db.models import Order, Trade
    from broker_gateway.models import Order as BrokerOrder
    from broker_gateway.models import OrderStatus, Side
    from broker_gateway.router import OrderRouter

    uid, a, _, row_id = _setup(client)

    class Book:
        name = "xts"

        async def get_order_book(self):
            return [BrokerOrder(broker_order_id="A1", symbol="NSE:SBIN", side=Side.BUY, quantity=10, filled_quantity=10,
                                average_price=966.5, status=OrderStatus.COMPLETE)]

    async def fake_adapter(self, db, user_id, mode, connection_id):
        return Book(), "xts", connection_id

    monkeypatch.setattr(OrderRouter, "adapter", fake_adapter)

    async def check(db):
        from sqlalchemy import select

        changed = await OrderRouter().sync_live(db, uid, a)
        row = await db.get(Order, row_id)
        trades = (await db.execute(select(Trade).where(Trade.order_id == row_id))).scalars().all()
        return changed, row.status, row.filled_quantity, row.average_price, [(t.quantity, t.price) for t in trades]

    changed, status, filled, avg, trades = _run(client, check)
    assert changed >= 1 and status == "complete" and filled == 10 and avg == 966.5 and trades == [(10, 966.5)]
    # running it again changes nothing (idempotent)
    assert _run(client, lambda db: OrderRouter().sync_live(db, uid, a)) == 0


def test_positions_without_a_broker_ltp_are_priced_from_market_data(client):
    from broker_gateway.models import Position
    from broker_gateway.router import OrderRouter

    class Prices:
        async def ltp(self, symbols):
            return {s: 980.0 for s in symbols}

    class Broker:
        async def get_positions(self):
            return [Position(symbol="NSE:SBIN", quantity=2, average_price=966.45, realised_pnl=5.0),
                    Position(symbol="NSE:TCS", quantity=0, average_price=3000.0, realised_pnl=-12.0),
                    Position(symbol="NSE:INFY", quantity=1, average_price=1500.0, last_price=1510.0, unrealised_pnl=10.0)]

    out = client.portal.call(OrderRouter(provider=Prices()).priced_positions, Broker())
    sbin, tcs, infy = out
    assert sbin.last_price == 980.0 and sbin.unrealised_pnl == round((980.0 - 966.45) * 2, 2) and sbin.realised_pnl == 5.0
    assert tcs.last_price == 0 and tcs.pnl == -12.0  # flat: nothing to price
    assert infy.last_price == 1510.0 and infy.unrealised_pnl == 10.0  # the broker's own price wins
