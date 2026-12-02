"""External order API (OpenAlgo-compatible request/response shapes) + API-key management + approval queue.

TradingView / Chartink / Amibroker / Excel / Python clients that already speak the OpenAlgo REST format can point at
``/api/v1/*`` unchanged: ``{"apikey", "strategy", "exchange", "symbol", "action", "quantity", "pricetype", "product",
"price", "trigger_price"}`` -> ``{"status": "success", "orderid": ...}``. Every order still goes through the
``OrderRouter`` - risk engine, kill switches, freeze-quantity slicing, Algo-ID tagging and the hash-chained audit log.

Keys are random, shown once, stored as SHA-256. A key is either *paper* or *live*; creating a live key needs a fresh
2FA code, can be locked to source IPs, and can require one-click approval of every order in the action centre.
"""

from __future__ import annotations

import hashlib
import ipaddress
import secrets
from datetime import datetime, time
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select

from algo_common.errors import RiskRejectedError
from algo_common.ratelimit import SlidingWindowLimiter
from algo_common.settings import get_settings
from algo_common.timeutils import IST, now_ist, utcnow
from algo_db.audit import audit
from algo_db.models import ApiKey, BrokerConnection, PendingOrder, User
from algo_db.models import Order as OrderRow
from app.core.deps import DB, CurrentUser, client_ip, verify_step_up
from app.schemas.common import Message
from broker_gateway.base import BrokerError
from broker_gateway.models import ModifyRequest, OrderRequest, OrderType, Product, Side
from broker_gateway.notify import notify
from broker_gateway.router import OrderRouter

router = APIRouter(tags=["external-api"])

PRICETYPE = {"MARKET": OrderType.MARKET, "LIMIT": OrderType.LIMIT, "SL": OrderType.SL, "SL-M": OrderType.SL_M,
             "SLM": OrderType.SL_M}
EXCHANGES = ("NSE", "BSE", "NFO", "BFO", "MCX", "CDS", "BCD")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


# ===================================================================== request shapes
class _Base(BaseModel):
    apikey: str = Field(min_length=8, max_length=256)
    strategy: str = Field(default="API", max_length=64)


class OrderBody(_Base):
    exchange: str
    symbol: str = Field(min_length=1, max_length=64)
    action: str
    quantity: float = Field(gt=0)
    pricetype: str = "MARKET"
    product: Literal["MIS", "CNC", "NRML"] = "MIS"
    price: float = 0
    trigger_price: float = 0
    disclosed_quantity: int = 0

    @field_validator("exchange", "symbol", "action", "pricetype", mode="before")
    @classmethod
    def _upper(cls, v: Any) -> Any:
        return str(v).strip().upper() if v is not None else v


class SmartOrderBody(OrderBody):
    quantity: float = Field(default=0, ge=0)
    position_size: float


class SplitOrderBody(OrderBody):
    splitsize: int = Field(gt=0)


class BasketItem(BaseModel):
    exchange: str
    symbol: str
    action: str
    quantity: float = Field(gt=0)
    pricetype: str = "MARKET"
    product: Literal["MIS", "CNC", "NRML"] = "MIS"
    price: float = 0
    trigger_price: float = 0


class BasketBody(_Base):
    orders: list[BasketItem] = Field(min_length=1, max_length=50)


class ModifyBody(_Base):
    orderid: str
    exchange: str = ""
    symbol: str = ""
    action: str = ""
    product: str = ""
    pricetype: str = "LIMIT"
    price: float = 0
    quantity: float = 0
    trigger_price: float = 0


class OrderIdBody(_Base):
    orderid: str


class PositionBody(_Base):
    exchange: str
    symbol: str
    product: Literal["MIS", "CNC", "NRML"] = "MIS"


# ===================================================================== helpers
def ok(**data: Any) -> dict[str, Any]:
    return {"status": "success", **data}


def fail(message: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"status": "error", "message": message}, status_code=code)


_limiter: SlidingWindowLimiter | None = None


def _key_limiter() -> SlidingWindowLimiter:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowLimiter(get_settings().external_api_rate_limit_per_min, 60.0, prefix="rl:apikey")
    return _limiter


def source_ip(request: Request) -> str:
    """Caller IP for the allow-list. ``X-Forwarded-For`` is only believed when the TCP peer is a private/loopback
    address (our own reverse proxy), and then only its last hop - the one that proxy appended - so a caller on the
    internet cannot claim an allowed address by sending the header themselves."""
    peer = request.client.host if request.client else ""
    try:
        private = ipaddress.ip_address(peer).is_private or ipaddress.ip_address(peer).is_loopback
    except ValueError:
        private = peer in ("testclient", "")
    fwd = request.headers.get("x-forwarded-for", "")
    if private and fwd:
        return fwd.split(",")[-1].strip()
    return peer or client_ip(request)


async def _key(db: DB, request: Request, raw: str) -> tuple[ApiKey, User]:
    k = (await db.execute(select(ApiKey).where(ApiKey.key_hash == _hash(raw)))).scalar_one_or_none()
    if k is None or k.revoked_at is not None:
        raise HTTPException(403, "Invalid API key")
    ip = source_ip(request)
    if k.allowed_ips and ip not in k.allowed_ips:
        raise HTTPException(403, f"This API key does not accept requests from {ip}")
    user = await db.get(User, k.user_id)
    if user is None or not user.is_active:
        raise HTTPException(403, "Account disabled")
    ok_, _ = await _key_limiter().hit(str(k.id))
    if not ok_:
        raise HTTPException(429, "Too many requests for this API key - slow down and retry")
    k.last_used_at = utcnow()
    return k, user


async def _parse(request: Request, model: type[BaseModel]) -> Any:
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "Body must be JSON")
    if isinstance(payload, dict) and "apikey" not in payload and request.headers.get("x-api-key"):
        payload["apikey"] = request.headers["x-api-key"]
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise HTTPException(400, f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}")


def canonical(exchange: str, symbol: str) -> str:
    ex = exchange.upper()
    if ex not in EXCHANGES:
        raise HTTPException(400, f"Unsupported exchange {exchange} (use {', '.join(EXCHANGES)})")
    return f"{ex}:{symbol.upper()}"


def to_request(b: OrderBody | BasketItem, strategy: str, qty: float | None = None, side: str | None = None) -> OrderRequest:
    pt = PRICETYPE.get(b.pricetype.upper())
    if pt is None:
        raise HTTPException(400, "pricetype must be MARKET, LIMIT, SL or SL-M")
    action = (side or b.action).upper()
    if action not in ("BUY", "SELL"):
        raise HTTPException(400, "action must be BUY or SELL")
    q = int(qty if qty is not None else b.quantity)
    if q <= 0:
        raise HTTPException(400, "quantity must be positive")
    try:
        return OrderRequest(symbol=canonical(b.exchange, b.symbol), side=Side(action), quantity=q, order_type=pt,
                            product=Product(b.product), price=b.price or None, trigger_price=b.trigger_price or None,
                            tag=strategy[:20] or "API")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


async def _place(db: DB, user: User, key: ApiKey, req: OrderRequest, ip: str) -> list[OrderRow]:
    try:
        return await OrderRouter().place(db, user, req, mode=key.mode, connection_id=key.connection_id, actor="api", ip=ip)
    except RiskRejectedError as exc:  # the rejected order + audit rows stay: the session commits on a normal return
        raise HTTPException(409, f"Rejected by the risk engine: {exc.message}")
    except BrokerError as exc:
        raise HTTPException(400, exc.message)


async def _queue(db: DB, key: ApiKey, kind: str, payload: dict[str, Any], ip: str) -> dict[str, Any]:
    p = PendingOrder(user_id=key.user_id, api_key_id=key.id, kind=kind, payload={k: v for k, v in payload.items() if k != "apikey"},
                     source_ip=ip)
    db.add(p)
    await db.flush()
    await audit(db, "api.order_queued", user_id=key.user_id, actor="api", entity_type="pending_order", entity_id=p.id, ip=ip,
                payload={"kind": kind})
    await notify(db, key.user_id, "Order waiting for approval", f"{kind} order from API key '{key.name or key.prefix}'",
                 kind="approval", data={"pending_order_id": p.id, "href": "/action-center"})
    return ok(orderid=f"PENDING-{p.id}", message="Queued for approval in the action centre")


def _first_id(rows: list[OrderRow]) -> str:
    row = rows[0]
    if row.status == "rejected":
        raise HTTPException(400, row.status_message or "Order rejected")
    return str(row.broker_order_id or row.client_order_id)


async def _net_position(db: DB, user: User, key: ApiKey, symbol: str, product: str) -> int:
    adapter, _, _ = await OrderRouter().adapter(db, user.id, key.mode, key.connection_id)
    return sum(p.quantity for p in await adapter.get_positions() if p.symbol == symbol and p.product.value == product)


async def run_place(db: DB, user: User, key: ApiKey, body: OrderBody, ip: str) -> dict[str, Any]:
    return ok(orderid=_first_id(await _place(db, user, key, to_request(body, body.strategy), ip)))


async def run_smart(db: DB, user: User, key: ApiKey, body: SmartOrderBody, ip: str) -> dict[str, Any]:
    """Trade only the difference between the current net position and ``position_size`` (OpenAlgo semantics)."""
    sym = canonical(body.exchange, body.symbol)
    current = await _net_position(db, user, key, sym, body.product)
    target = int(body.position_size)
    delta = target - current
    if delta == 0:
        if body.quantity and target == 0 and current == 0:
            return ok(message="No open position and position_size is 0 - nothing to do")
        return ok(message=f"Position already {current}; no action needed")
    req = to_request(body, body.strategy, qty=abs(delta), side="BUY" if delta > 0 else "SELL")
    return ok(orderid=_first_id(await _place(db, user, key, req, ip)), position_before=current, position_after=target)


async def run_basket(db: DB, user: User, key: ApiKey, body: BasketBody, ip: str) -> dict[str, Any]:
    # BUY legs first, so hedged option structures are margin-friendly (same order OpenAlgo uses)
    out = []
    for item in sorted(body.orders, key=lambda o: 0 if o.action.upper() == "BUY" else 1):
        try:
            rows = await _place(db, user, key, to_request(item, body.strategy), ip)
            out.append({"symbol": item.symbol, "status": "success", "orderid": _first_id(rows)})
        except HTTPException as exc:
            out.append({"symbol": item.symbol, "status": "error", "message": exc.detail})
    return ok(results=out)


async def run_split(db: DB, user: User, key: ApiKey, body: SplitOrderBody, ip: str) -> dict[str, Any]:
    total, size = int(body.quantity), int(body.splitsize)
    if size > total:
        raise HTTPException(400, "splitsize is larger than quantity")
    parts = [size] * (total // size) + ([total % size] if total % size else [])
    if len(parts) > 100:
        raise HTTPException(400, "Too many slices (max 100)")
    results = []
    for i, q in enumerate(parts, 1):
        try:
            rows = await _place(db, user, key, to_request(body, body.strategy, qty=q), ip)
            results.append({"order_num": i, "quantity": q, "status": "success", "orderid": _first_id(rows)})
        except HTTPException as exc:
            results.append({"order_num": i, "quantity": q, "status": "error", "message": exc.detail})
    return ok(split_size=size, total_quantity=total, results=results)


RUNNERS: dict[str, tuple[type[BaseModel], Any]] = {"place": (OrderBody, run_place), "smart": (SmartOrderBody, run_smart), "basket": (BasketBody, run_basket),
           "split": (SplitOrderBody, run_split)}


async def _order_entry(kind: str, request: Request, db: DB) -> Any:
    model, runner = RUNNERS[kind]
    try:
        body = await _parse(request, model)
        key, user = await _key(db, request, body.apikey)
        ip = source_ip(request)
        if key.require_approval:
            return await _queue(db, key, kind, body.model_dump(), ip)
        return await runner(db, user, key, body, ip)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


# ===================================================================== /api/v1 endpoints
@router.post("/api/v1/placeorder")
async def placeorder(request: Request, db: DB) -> Any:
    return await _order_entry("place", request, db)


@router.post("/api/v1/placesmartorder")
async def placesmartorder(request: Request, db: DB) -> Any:
    return await _order_entry("smart", request, db)


@router.post("/api/v1/basketorder")
async def basketorder(request: Request, db: DB) -> Any:
    return await _order_entry("basket", request, db)


@router.post("/api/v1/splitorder")
async def splitorder(request: Request, db: DB) -> Any:
    return await _order_entry("split", request, db)


async def _owned_order(db: DB, user: User, key: ApiKey, orderid: str) -> OrderRow:
    """An order of this user *in this key's mode* - a paper key can never touch a live order."""
    q = select(OrderRow).where(OrderRow.user_id == user.id, OrderRow.mode == key.mode,
                               (OrderRow.broker_order_id == orderid) | (OrderRow.client_order_id == orderid))
    row = (await db.execute(q.order_by(OrderRow.id.desc()))).scalars().first()
    if row is None:
        raise HTTPException(404, f"Order {orderid} not found")
    return row


@router.post("/api/v1/modifyorder")
async def modifyorder(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, ModifyBody)
        key, user = await _key(db, request, body.apikey)
        row = await _owned_order(db, user, key, body.orderid)
        pt = PRICETYPE.get(body.pricetype.upper()) if body.pricetype else None
        await OrderRouter().modify(db, user.id, row.id, ModifyRequest(quantity=int(body.quantity) or None, price=body.price or None,
                                                                    trigger_price=body.trigger_price or None, order_type=pt),
                                   actor="api")
        return ok(orderid=body.orderid)
    except BrokerError as exc:
        return fail(exc.message)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/cancelorder")
async def cancelorder(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, OrderIdBody)
        key, user = await _key(db, request, body.apikey)
        row = await _owned_order(db, user, key, body.orderid)
        await OrderRouter().cancel(db, user.id, row.id, actor="api")
        return ok(orderid=body.orderid)
    except BrokerError as exc:
        return fail(exc.message)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/cancelallorder")
async def cancelallorder(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, _Base)
        key, user = await _key(db, request, body.apikey)
        n = await OrderRouter().cancel_open(db, user.id, mode=key.mode, actor="api")
        return ok(message=f"Cancelled {n} open order(s)", canceled_orders=n)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/closeposition")
async def closeposition(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, _Base)
        key, user = await _key(db, request, body.apikey)
        rows = await OrderRouter().square_off(db, user.id, mode=key.mode, connection_id=key.connection_id, actor="api",
                                              products=("MIS", "NRML", "CNC"))
        return ok(message=f"Placed {len(rows)} closing order(s)")
    except BrokerError as exc:
        return fail(exc.message)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/orderstatus")
async def orderstatus(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, OrderIdBody)
        key, user = await _key(db, request, body.apikey)
        r = await _owned_order(db, user, key, body.orderid)
        if r.mode == "live" and r.status in ("pending", "open", "trigger_pending") and r.broker_connection_id:
            try:  # ask the broker now rather than waiting for the 15-second reconciliation
                await OrderRouter().sync_live(db, user.id, r.broker_connection_id)
            except BrokerError:
                pass
        ex, sym = r.symbol.split(":", 1)
        return ok(data={"orderid": body.orderid, "symbol": sym, "exchange": ex, "action": r.side, "quantity": r.quantity,
                        "price": r.price or 0, "trigger_price": r.trigger_price or 0, "average_price": r.average_price or 0,
                        "pricetype": r.order_type, "product": r.product, "order_status": r.status,
                        "timestamp": r.created_at.astimezone(IST).strftime("%d-%b-%Y %H:%M:%S")})
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/openposition")
async def openposition(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, PositionBody)
        key, user = await _key(db, request, body.apikey)
        qty = await _net_position(db, user, key, canonical(body.exchange, body.symbol), body.product)
        return ok(quantity=str(qty))
    except BrokerError as exc:
        return fail(exc.message)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


async def _book(request: Request, db: DB, kind: str) -> Any:
    try:
        body = await _parse(request, _Base)
        key, user = await _key(db, request, body.apikey)
        if kind == "orderbook":
            start = datetime.combine(now_ist().date(), time(0, 0), tzinfo=IST)
            rows = (await db.execute(select(OrderRow).where(OrderRow.user_id == user.id, OrderRow.mode == key.mode,
                                                            OrderRow.created_at >= start).order_by(OrderRow.id.desc()))).scalars()
            data = [{"orderid": r.broker_order_id or r.client_order_id, "symbol": r.symbol.split(":", 1)[1],
                     "exchange": r.symbol.split(":", 1)[0], "action": r.side, "quantity": r.quantity, "price": r.price or 0,
                     "trigger_price": r.trigger_price or 0, "pricetype": r.order_type, "product": r.product,
                     "order_status": r.status, "timestamp": r.created_at.astimezone(IST).strftime("%d-%b-%Y %H:%M:%S")} for r in rows]
            return ok(data={"orders": data})
        adapter, _, _ = await OrderRouter().adapter(db, user.id, key.mode, key.connection_id)
        if kind == "tradebook":
            return ok(data=[t.model_dump(mode="json") for t in await adapter.get_trade_book()])
        if kind == "positionbook":
            return ok(data=[{"symbol": p.symbol.split(":", 1)[-1], "exchange": p.symbol.split(":", 1)[0], "product": p.product.value,
                             "quantity": str(p.quantity), "average_price": f"{p.average_price:.2f}", "ltp": round(p.last_price, 2),
                             "pnl": round(p.pnl, 2)} for p in await OrderRouter().priced_positions(adapter)])
        if kind == "holdings":
            return ok(data={"holdings": [h.model_dump(mode="json") for h in await adapter.get_holdings()]})
        f = await adapter.get_funds()
        return ok(data={"availablecash": f"{f.available:.2f}", "utiliseddebits": f"{f.used:.2f}", "collateral": "0.00",
                        "m2mrealized": "0.00", "m2munrealized": "0.00"})
    except BrokerError as exc:
        return fail(exc.message)
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


@router.post("/api/v1/orderbook")
async def orderbook(request: Request, db: DB) -> Any:
    return await _book(request, db, "orderbook")


@router.post("/api/v1/tradebook")
async def tradebook(request: Request, db: DB) -> Any:
    return await _book(request, db, "tradebook")


@router.post("/api/v1/positionbook")
async def positionbook(request: Request, db: DB) -> Any:
    return await _book(request, db, "positionbook")


@router.post("/api/v1/holdings")
async def holdings(request: Request, db: DB) -> Any:
    return await _book(request, db, "holdings")


@router.post("/api/v1/funds")
async def funds(request: Request, db: DB) -> Any:
    return await _book(request, db, "funds")


@router.post("/api/v1/ping")
async def ping(request: Request, db: DB) -> Any:
    try:
        body = await _parse(request, _Base)
        key, _ = await _key(db, request, body.apikey)
        broker = "paper"
        if key.mode == "live":
            if key.connection_id:
                conn = await db.get(BrokerConnection, key.connection_id)
            else:
                conn = (await db.execute(select(BrokerConnection).where(BrokerConnection.user_id == key.user_id)
                                         .order_by(BrokerConnection.is_default.desc(), BrokerConnection.id))).scalars().first()
            broker = (conn.label or conn.broker) if conn else "no broker connected"
        return ok(data={"message": "pong", "broker": broker, "mode": key.mode})
    except HTTPException as exc:
        return fail(str(exc.detail), exc.status_code)


# ===================================================================== key management (logged-in users)
class ApiKeyIn(BaseModel):
    name: str = Field(default="", max_length=64)
    mode: Literal["paper", "live"] = "paper"
    connection_id: int | None = None
    require_approval: bool = False
    allowed_ips: list[str] = Field(default_factory=list, max_length=20)
    totp_code: str | None = None


class ApiKeyOut(BaseModel):
    id: int
    name: str
    prefix: str
    mode: str
    connection_id: int | None
    require_approval: bool
    allowed_ips: list[str]
    last_used_at: datetime | None
    created_at: datetime
    revoked_at: datetime | None
    key: str | None = None  # only in the create response


def _key_out(k: ApiKey, raw: str | None = None) -> ApiKeyOut:
    return ApiKeyOut(id=k.id, name=k.name, prefix=k.prefix, mode=k.mode, connection_id=k.connection_id,
                     require_approval=k.require_approval, allowed_ips=list(k.allowed_ips or []), last_used_at=k.last_used_at,
                     created_at=k.created_at, revoked_at=k.revoked_at, key=raw)


@router.get("/api/account/api-keys", response_model=list[ApiKeyOut])
async def list_keys(user: CurrentUser, db: DB) -> list[ApiKeyOut]:
    rows = (await db.execute(select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.id.desc()))).scalars().all()
    return [_key_out(k) for k in rows]


@router.post("/api/account/api-keys", response_model=ApiKeyOut, status_code=201)
async def create_key(body: ApiKeyIn, user: CurrentUser, db: DB, request: Request) -> ApiKeyOut:
    active = (await db.execute(select(ApiKey.id).where(ApiKey.user_id == user.id, ApiKey.revoked_at.is_(None)))).all()
    if len(active) >= 10:
        raise HTTPException(409, "Revoke an old key first (10 active keys max)")
    if body.mode == "live":
        await verify_step_up(db, user, body.totp_code)
        if body.connection_id is not None:
            conn = await db.get(BrokerConnection, body.connection_id)
            if conn is None or conn.user_id != user.id:
                raise HTTPException(422, "Choose one of your broker connections")
    raw = "ak_" + secrets.token_urlsafe(32)
    k = ApiKey(user_id=user.id, name=body.name or f"{body.mode} key", prefix=raw[:10], key_hash=_hash(raw), mode=body.mode,
               connection_id=body.connection_id if body.mode == "live" else None, require_approval=body.require_approval,
               allowed_ips=[ip.strip() for ip in body.allowed_ips if ip.strip()])
    db.add(k)
    await db.flush()
    await audit(db, "api_key.create", user_id=user.id, entity_type="api_key", entity_id=k.id, ip=client_ip(request),
                payload={"mode": k.mode, "approval": k.require_approval, "ips": k.allowed_ips})
    return _key_out(k, raw)


@router.delete("/api/account/api-keys/{key_id}", response_model=Message)
async def revoke_key(key_id: int, user: CurrentUser, db: DB, request: Request) -> Message:
    k = await db.get(ApiKey, key_id)
    if k is None or k.user_id != user.id:
        raise HTTPException(404, "Key not found")
    k.revoked_at = k.revoked_at or utcnow()
    await audit(db, "api_key.revoke", user_id=user.id, entity_type="api_key", entity_id=k.id, ip=client_ip(request))
    return Message(message="Key revoked")


# ===================================================================== action centre
class PendingOut(BaseModel):
    id: int
    kind: str
    payload: dict[str, Any]
    status: str
    result: dict[str, Any]
    source_ip: str | None
    created_at: datetime
    decided_at: datetime | None
    key_name: str = ""


@router.get("/api/account/pending-orders", response_model=list[PendingOut])
async def pending_orders(user: CurrentUser, db: DB, status: str = "pending") -> list[PendingOut]:
    q = select(PendingOrder).where(PendingOrder.user_id == user.id)
    if status != "all":
        q = q.where(PendingOrder.status == status)
    rows = (await db.execute(q.order_by(PendingOrder.id.desc()).limit(200))).scalars().all()
    names = {k.id: k.name for k in (await db.execute(select(ApiKey).where(ApiKey.user_id == user.id))).scalars()}
    return [PendingOut(id=p.id, kind=p.kind, payload=p.payload, status=p.status, result=p.result or {}, source_ip=p.source_ip,
                       created_at=p.created_at, decided_at=p.decided_at, key_name=names.get(p.api_key_id or 0, "")) for p in rows]


@router.post("/api/account/pending-orders/{pending_id}/{decision}", response_model=PendingOut)
async def decide(pending_id: int, decision: Literal["approve", "reject"], user: CurrentUser, db: DB, request: Request) -> PendingOut:
    p = await db.get(PendingOrder, pending_id)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Pending order not found")
    if p.status != "pending":
        raise HTTPException(409, f"Already {p.status}")
    key = await db.get(ApiKey, p.api_key_id) if p.api_key_id else None
    if key is None or key.revoked_at is not None:
        raise HTTPException(409, "The API key that sent this order was revoked")
    p.decided_at = utcnow()
    if decision == "reject":
        p.status, p.result = "rejected", {"message": "Rejected by you"}
    else:
        model, runner = RUNNERS[p.kind]
        if key.mode == "live" and not user.totp_enabled:
            raise HTTPException(403, "Enable two-factor authentication to trade live")
        try:
            body = model.model_validate({**p.payload, "apikey": "approved-in-action-centre"})
            p.result = await runner(db, user, key, body, client_ip(request))
            p.status = "approved"
        except HTTPException as exc:
            p.status, p.result = "failed", {"message": str(exc.detail)}
    await audit(db, f"api.order_{p.status}", user_id=user.id, entity_type="pending_order", entity_id=p.id, ip=client_ip(request))
    return PendingOut(id=p.id, kind=p.kind, payload=p.payload, status=p.status, result=p.result or {}, source_ip=p.source_ip,
                      created_at=p.created_at, decided_at=p.decided_at, key_name=key.name if key else "")


__all__ = ["router"]
