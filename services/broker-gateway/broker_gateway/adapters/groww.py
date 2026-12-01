"""Groww Trade API (api.groww.in, v1).

Auth: the user approves the API key for the day in the Groww app; we then mint an access token with
``POST /v1/token/api/access`` ``{key_type: "approval", checksum: sha256(secret + ts), timestamp: ts}`` sent with
``Authorization: Bearer <api_key>``. Orders name instruments by ``trading_symbol`` + exchange (NSE/BSE) + segment
(CASH/FNO); every book is read per segment.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from
from broker_gateway.base import BrokerAuthError, BrokerError, HttpBrokerAdapter, as_int, num
from broker_gateway.masters import MasterSpec
from broker_gateway.models import (
    CredentialField,
    Funds,
    Holding,
    ModifyRequest,
    Order,
    OrderAck,
    OrderRequest,
    OrderStatus,
    OrderType,
    Position,
    Product,
    Profile,
    Trade,
)

ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "SL", OrderType.SL_M: "SL_M"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}
STATUS = {"NEW": OrderStatus.OPEN, "ACKED": OrderStatus.OPEN, "APPROVED": OrderStatus.OPEN, "OPEN": OrderStatus.OPEN,
          "TRIGGER_PENDING": OrderStatus.TRIGGER_PENDING, "MODIFICATION_REQUESTED": OrderStatus.OPEN,
          "CANCELLATION_REQUESTED": OrderStatus.OPEN, "EXECUTED": OrderStatus.COMPLETE, "COMPLETED": OrderStatus.COMPLETE,
          "DELIVERY_AWAITED": OrderStatus.COMPLETE, "FAILED": OrderStatus.REJECTED, "REJECTED": OrderStatus.REJECTED,
          "CANCELLED": OrderStatus.CANCELLED}


def _groww_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, seg = str(rec.get("exchange", "")).upper(), str(rec.get("segment", "")).upper()
    if seg == "FNO":
        return {"NSE": "NFO", "BSE": "BFO"}.get(ex)
    if seg == "COMMODITY":
        return "MCX"
    if str(rec.get("instrument_type", "")).upper() == "IDX":
        return {"NSE": "NSE_INDEX", "BSE": "BSE_INDEX"}.get(ex)
    return ex if ex in ("NSE", "BSE") else None


GROWW_SPEC = MasterSpec(
    token=("exchange_token",), brsymbol=("trading_symbol",), exchange=("exchange",), underlying=("underlying_symbol",),
    expiry=("expiry_date",), strike=("strike_price",), option=("instrument_type",), instrument=("instrument_type",),
    lot=("lot_size",), tick=("tick_size",), name=("name",), exchange_fn=_groww_exchange,
    underlying_fn=lambda rec, v: str(rec.get("underlying_symbol") or rec.get("trading_symbol") or ""),
    brexchange_fn=lambda rec, v: f"{str(rec.get('exchange', '')).upper()}|{str(rec.get('segment', '')).upper()}",
)


class GrowwAdapter(HttpBrokerAdapter):
    name = "groww"
    display_name = "Groww"
    auth_type = "api_key"
    base_url = "https://api.groww.in"
    docs_url = "https://groww.in/trade-api/docs"
    rate_limit_per_sec = 10.0
    exchanges = ("NSE", "BSE", "NFO", "BFO")
    master_urls = {"instruments": "https://growwapi-assets.groww.in/instruments/instrument.csv"}
    master_spec = GROWW_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]
    setup_steps = (
        "In the Groww app open Profile -> Trade API -> API keys and generate a key and secret.",
        "Each trading day, approve the key in the Groww app, then click Log in here.",
    )

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "X-API-VERSION": "1.0"}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        ts = str(int(time.time()))
        checksum = hashlib.sha256(f"{self.credentials['api_secret']}{ts}".encode()).hexdigest()
        body = await self.request("POST", "/v1/token/api/access", json={"key_type": "approval", "checksum": checksum,
                                                                         "timestamp": ts},
                                  headers={"Authorization": f"Bearer {self.credentials['api_key']}"})
        tok = body.get("token")
        if not tok or body.get("isActive") is False:
            raise BrokerAuthError("Groww did not issue an active token - approve the API key for today in the Groww app")
        self.session = {"access_token": tok, "expires_at": body.get("expiry") or day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and str(body.get("status", "")).upper() == "FAILURE":
            err = body.get("error") or {}
            raise BrokerError(f"Groww: {err.get('message') if isinstance(err, dict) else err}")
        return body.get("payload", body) if isinstance(body, dict) else body

    @staticmethod
    def _seg(symbol: str) -> tuple[str, str]:
        ex = symbol.split(":", 1)[0]
        return {"NSE": ("NSE", "CASH"), "BSE": ("BSE", "CASH"), "NFO": ("NSE", "FNO"), "BFO": ("BSE", "FNO"),
                "MCX": ("MCX", "COMMODITY")}.get(ex, ("NSE", "CASH"))

    def _tsym(self, symbol: str) -> str:
        row = self.ins(symbol)
        return row.brsymbol if row is not None else symbol.split(":", 1)[-1]

    def _canon(self, r: dict[str, Any]) -> str:
        ex, seg = str(r.get("exchange", "NSE")).upper(), str(r.get("segment", "CASH")).upper()
        return self.from_broker(f"{ex}|{seg}", str(r.get("trading_symbol", "")))

    async def place_order(self, req: OrderRequest) -> OrderAck:
        ex, seg = self._seg(req.symbol)
        p: dict[str, Any] = {"trading_symbol": self._tsym(req.symbol), "quantity": req.quantity, "validity": "DAY",
                             "exchange": ex, "segment": seg, "product": req.product.value, "order_type": ORDER_TYPE[req.order_type],
                             "transaction_type": req.side.value,
                             "order_reference_id": ((req.tag or req.algo_id or "algodesk").replace("-", "") + "00000000")[:20]}
        if req.price:
            p["price"] = req.price
        if req.trigger_price:
            p["trigger_price"] = req.trigger_price
        res = await self._call("POST", "/v1/order/create", json=p)
        return OrderAck(broker_order_id=str(res.get("groww_order_id")), status=STATUS.get(str(res.get("order_status")),
                                                                                       OrderStatus.PENDING))

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        seg = self._seg(original.symbol)[1] if original else "CASH"
        p: dict[str, Any] = {"groww_order_id": broker_order_id, "segment": seg,
                             "order_type": ORDER_TYPE[req.order_type or (original.order_type if original else OrderType.LIMIT)]}
        if req.quantity or original:
            p["quantity"] = req.quantity or (original.quantity if original else None)
        if req.price is not None:
            p["price"] = req.price
        if req.trigger_price is not None:
            p["trigger_price"] = req.trigger_price
        await self._call("POST", "/v1/order/modify", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        last: BrokerError | None = None
        for seg in ("CASH", "FNO"):
            try:
                await self._call("POST", "/v1/order/cancel", json={"groww_order_id": broker_order_id, "segment": seg})
                return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)
            except BrokerError as exc:
                last = exc
        raise last or BrokerError("Groww cancel failed")

    async def _per_segment(self, path: str, key: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for seg in ("CASH", "FNO"):
            res = await self._call("GET", path, params={"segment": seg, "page": 0, "page_size": 100})
            for r in (res or {}).get(key) or []:
                r.setdefault("segment", seg)
                out.append(r)
        return out

    async def get_order_book(self) -> list[Order]:
        rows = await self._per_segment("/v1/order/list", "order_list")
        return [Order(
            broker_order_id=str(r.get("groww_order_id")), symbol=self._canon(r), side=side_from(r.get("transaction_type")),
            quantity=as_int(r.get("quantity")), filled_quantity=as_int(r.get("filled_quantity")), price=num(r.get("price")),
            trigger_price=num(r.get("trigger_price")), average_price=num(r.get("average_fill_price")),
            order_type=ORDER_TYPE_REV.get(str(r.get("order_type")), OrderType.MARKET),
            product=Product(r["product"]) if r.get("product") in ("MIS", "CNC", "NRML") else Product.MIS,
            status=STATUS.get(str(r.get("order_status", "")).upper(), OrderStatus.OPEN), status_message=r.get("remark"),
            tag=r.get("order_reference_id"), ts=parse_ts(r.get("created_at")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=f"{o.broker_order_id}-1", broker_order_id=o.broker_order_id, symbol=o.symbol, side=o.side,
                      quantity=o.filled_quantity, price=o.average_price or 0.0, product=o.product, ts=o.ts)
                for o in await self.get_order_book() if o.filled_quantity]

    async def get_positions(self) -> list[Position]:
        out = []
        for seg in ("CASH", "FNO"):
            res = await self._call("GET", "/v1/positions/user", params={"segment": seg})
            for r in (res or {}).get("positions") or []:
                r.setdefault("segment", seg)
                qty = as_int(r.get("quantity"))
                out.append(Position(symbol=self._canon(r), quantity=qty, average_price=num(r.get("net_price")),
                                    product=Product(r["product"]) if r.get("product") in ("MIS", "CNC", "NRML") else Product.MIS,
                                    realised_pnl=num(r.get("realised_pnl")), broker=self.name))
        return out

    async def get_holdings(self) -> list[Holding]:
        res = await self._call("GET", "/v1/holdings/user")
        return [Holding(symbol=self.from_broker("NSE|CASH", str(r.get("trading_symbol", ""))), quantity=as_int(r.get("quantity")),
                        average_price=num(r.get("average_price")), isin=r.get("isin"), broker=self.name)
                for r in (res or {}).get("holdings") or []]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/v1/margins/detail/user") or {}
        cash, used = num(d.get("clear_cash")) + num(d.get("collateral_available")), num(d.get("net_margin_used"))
        return Funds(available=cash - used, used=used, total=cash)

    async def get_profile(self) -> Profile:
        d = await self._call("GET", "/v1/user/detail") or {}
        return Profile(user_id=str(d.get("ucc") or d.get("vendor_user_id") or ""), name=d.get("name", ""), broker=self.name,
                       exchanges=d.get("active_segments") or [])
