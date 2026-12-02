"""Manual order ticket, order / trade books, positions, funds (paper and live)."""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select

from algo_common.errors import RiskRejectedError
from algo_common.timeutils import IST, now_ist, utcnow
from algo_db.models import Order as OrderRow
from algo_db.models import Trade as TradeRow
from app.core.deps import DB, CurrentUser, client_ip, verify_step_up
from app.schemas.trading import FundsOut, LiveUnlockIn, ModifyIn, OrderIn, OrderOut, PositionOut, TradeOut
from broker_gateway.base import BrokerError
from broker_gateway.models import ModifyRequest, OrderRequest
from broker_gateway.router import OrderRouter

router = APIRouter(prefix="/api", tags=["orders"])

LIVE_UNLOCK_S = 15 * 60


async def live_step_up(db: DB, user: Any, code: str | None) -> None:
    """Live orders need 2FA. A fresh code unlocks live trading for 15 minutes, so an active trader is not asked for a
    new authenticator code (one per 30-second step) before every order; without a code an unexpired unlock is required."""
    from algo_common.kv import get_kv

    kv = get_kv()
    if code:
        await verify_step_up(db, user, code)
        await kv.set(f"live_unlock:{user.id}", str(utcnow().timestamp() + LIVE_UNLOCK_S), ttl=LIVE_UNLOCK_S)
        return
    if not user.totp_enabled:
        raise HTTPException(403, "Enable two-factor authentication to trade live")
    if not await kv.get(f"live_unlock:{user.id}"):
        raise HTTPException(401, "A fresh 2FA code is required for live trading")


@router.post("/orders/live-unlock")
async def live_unlock(body: LiveUnlockIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    await live_step_up(db, user, body.totp_code)
    return {"unlocked": True, "seconds": LIVE_UNLOCK_S}


@router.get("/orders/live-unlock")
async def live_unlock_status(user: CurrentUser) -> dict[str, Any]:
    from algo_common.kv import get_kv

    until = await get_kv().get(f"live_unlock:{user.id}")
    left = max(0, int(float(until) - utcnow().timestamp())) if until else 0
    return {"unlocked": left > 0, "seconds": left}


@router.post("/orders/live-lock")
async def live_lock(user: CurrentUser) -> dict[str, Any]:
    from algo_common.kv import get_kv

    await get_kv().delete(f"live_unlock:{user.id}")
    return {"unlocked": False}


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, RiskRejectedError):
        return HTTPException(409, {"message": exc.message, "decision": exc.details})
    if isinstance(exc, BrokerError):
        return HTTPException(exc.status_code if exc.status_code != 502 else 400, exc.message)
    raise exc


@router.post("/orders", response_model=list[OrderOut], status_code=201)
async def place(body: OrderIn, user: CurrentUser, db: DB, request: Request) -> list[OrderRow]:
    if body.mode == "live":
        await live_step_up(db, user, body.totp_code)
    try:
        req = OrderRequest(symbol=body.symbol, side=body.side, quantity=body.quantity, order_type=body.order_type,
                           product=body.product, price=body.price, trigger_price=body.trigger_price, tag="manual")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    try:
        rows = await OrderRouter().place(db, user, req, mode=body.mode, connection_id=body.connection_id, ip=client_ip(request))
    except (RiskRejectedError, BrokerError) as exc:
        await db.commit()  # keep the rejected order row + audit entry
        raise _err(exc)
    return rows


@router.get("/orders", response_model=list[OrderOut])
async def orders(user: CurrentUser, db: DB, mode: str | None = None, deployment_id: int | None = None,
                 today: bool = False, limit: int = Query(200, le=1000)) -> list[OrderRow]:
    q = select(OrderRow).where(OrderRow.user_id == user.id)
    if mode:
        q = q.where(OrderRow.mode == mode)
    if deployment_id:
        q = q.where(OrderRow.deployment_id == deployment_id)
    if today:
        q = q.where(OrderRow.created_at >= datetime.combine(now_ist().date(), time(0, 0), tzinfo=IST))
    return list((await db.execute(q.order_by(OrderRow.id.desc()).limit(limit))).scalars())


@router.patch("/orders/{order_id}", response_model=OrderOut)
async def modify(order_id: int, body: ModifyIn, user: CurrentUser, db: DB) -> OrderRow:
    try:
        return await OrderRouter().modify(db, user.id, order_id, ModifyRequest(**body.model_dump()))
    except BrokerError as exc:
        raise _err(exc)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
async def cancel(order_id: int, user: CurrentUser, db: DB) -> OrderRow:
    try:
        return await OrderRouter().cancel(db, user.id, order_id)
    except BrokerError as exc:
        raise _err(exc)


@router.get("/trades", response_model=list[TradeOut])
async def trades(user: CurrentUser, db: DB, mode: str | None = None, deployment_id: int | None = None,
                 limit: int = Query(500, le=5000)) -> list[TradeRow]:
    q = select(TradeRow).where(TradeRow.user_id == user.id)
    if mode:
        q = q.where(TradeRow.mode == mode)
    if deployment_id:
        q = q.where(TradeRow.deployment_id == deployment_id)
    return list((await db.execute(q.order_by(TradeRow.ts.desc()).limit(limit))).scalars())


@router.get("/positions", response_model=list[PositionOut])
async def positions(user: CurrentUser, db: DB, mode: str = "paper", connection_id: int | None = None) -> list[dict[str, Any]]:
    try:
        router_ = OrderRouter()
        adapter, _, _ = await router_.adapter(db, user.id, mode, connection_id)
        return [p.model_dump(mode="json") for p in await router_.priced_positions(adapter)]
    except BrokerError as exc:
        raise _err(exc)


@router.post("/positions/square-off", response_model=list[OrderOut])
async def square_off(user: CurrentUser, db: DB, mode: str = "paper", connection_id: int | None = None,
                     totp_code: str | None = None) -> list[OrderRow]:
    if mode == "live":
        await live_step_up(db, user, totp_code)
    return await OrderRouter().square_off(db, user.id, mode=mode, connection_id=connection_id, actor="user")


@router.get("/funds", response_model=FundsOut)
async def funds(user: CurrentUser, db: DB, mode: str = "paper", connection_id: int | None = None) -> FundsOut:
    try:
        adapter, _, _ = await OrderRouter().adapter(db, user.id, mode, connection_id)
        f = await adapter.get_funds()
    except BrokerError as exc:
        raise _err(exc)
    return FundsOut(**f.model_dump(), mode=mode)
