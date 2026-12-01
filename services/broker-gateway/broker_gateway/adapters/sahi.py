"""Sahi (direct.sahi.com, v1). Equity and F&O on NSE/BSE.

Login: ``POST apis.sahi.com/api/v1/apikeys/token`` ``{key_id, secret, totp}`` -> ``access_token`` (Bearer).
Orders: ``POST /v1/orders`` ``{exchange_segment, symbol, txn_type B/S, qty, order_type MKT/LMT/SL-LMT/SL-MKT,
product C/I/M, validity, price, trigger_price}``. **Prices travel in paise** both ways.
"""

from __future__ import annotations

from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, product_from, side_from, status_from
from broker_gateway.adapters._totp import resolve_totp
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
    Side,
    Trade,
)

ORDER_TYPE = {OrderType.MARKET: "MKT", OrderType.LIMIT: "LMT", OrderType.SL: "SL-LMT", OrderType.SL_M: "SL-MKT"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}
PRODUCT = {Product.CNC: "C", Product.MIS: "I", Product.NRML: "M"}


def paise(v: float | None) -> int:
    return round(float(v or 0) * 100)


def rupees(v: Any) -> float:
    return round(num(v) / 100, 2)


SAHI_SPEC = MasterSpec(
    token=("token",), brsymbol=("symbol",), exchange=("segment",), underlying=("underlying_symbol", "symbol"),
    expiry=("expiry_date",), strike=("strike_price",), option=("option_type",), instrument=("instrument_type",), lot=("lot_size",),
    tick=("tick_size",), name=("company_name",), series=("series",),
    exchange_map={"NSE": "NSE", "BSE": "BSE", "NFO": "NFO", "BFO": "BFO"},
)


class SahiAdapter(HttpBrokerAdapter):
    name = "sahi"
    display_name = "Sahi"
    auth_type = "totp"
    base_url = "https://direct.sahi.com"
    docs_url = "https://developers.sahi.com/"
    rate_limit_per_sec = 9.0
    exchanges = ("NSE", "BSE", "NFO", "BFO")
    master_urls = {"instruments.csv": "https://assets.sahi.com/external/instruments.csv"}
    master_spec = SAHI_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key ID"),
        CredentialField(name="api_secret", label="API secret", secret=True),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
    ]
    setup_steps = ("Create an API key in the Sahi app (key ID + secret).",
                   "Enter them here and log in each day with your TOTP.")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        body = await self.request("POST", "https://apis.sahi.com/api/v1/apikeys/token", json={
            "key_id": self.credentials["api_key"], "secret": self.credentials["api_secret"], "totp": resolve_totp(self.credentials, inputs)})
        if not body.get("access_token"):
            raise BrokerAuthError(f"Sahi login refused: {body.get('message') or body.get('code') or self.error_message(body)}")
        self.session = {"access_token": body["access_token"], "expires_at": body.get("expires_at") or day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and body.get("code") and body.get("message") and not body.get("data"):
            raise BrokerError(f"Sahi: {body['message']}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _tsym(self, symbol: str) -> str:
        row = self.ins(symbol)
        return row.brsymbol if row is not None else symbol.split(":", 1)[-1]

    async def place_order(self, req: OrderRequest) -> OrderAck:
        p = {"exchange_segment": req.symbol.split(":", 1)[0], "symbol": self._tsym(req.symbol),
             "txn_type": "B" if req.side == Side.BUY else "S", "qty": req.quantity, "order_type": ORDER_TYPE[req.order_type],
             "product": PRODUCT[req.product], "validity": "DAY",
             "price": 0 if req.order_type in (OrderType.MARKET, OrderType.SL_M) else paise(req.price)}
        if req.trigger_price:
            p["trigger_price"] = paise(req.trigger_price)
        d = await self._call("POST", "/v1/orders", json=p)
        oid = (d or {}).get("order_id") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("Sahi did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        ot = req.order_type or (original.order_type if original else OrderType.LIMIT)
        p: dict[str, Any] = {"qty": req.quantity or (original.quantity if original else 0), "order_type": ORDER_TYPE[ot], "validity": "DAY",
                             "price": 0 if ot in (OrderType.MARKET, OrderType.SL_M) else
                             paise(req.price if req.price is not None else (original.price if original else 0))}
        if req.trigger_price is not None:
            p["trigger_price"] = paise(req.trigger_price)
        await self._call("PUT", f"/v1/orders/{broker_order_id}", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/v1/orders/{broker_order_id}")
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange_segment", "NSE")), str(r.get("symbol", "")))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/v1/orders") or []
        return [Order(
            broker_order_id=str(r.get("order_id")), symbol=self._canon(r), side=side_from(r.get("txn_type")),
            quantity=as_int(r.get("qty")), filled_quantity=as_int(r.get("filled_qty")), price=rupees(r.get("price")),
            trigger_price=rupees(r.get("trigger_price")), average_price=rupees(r.get("avg_price")),
            order_type=ORDER_TYPE_REV.get(str(r.get("order_type")), OrderType.MARKET), product=product_from(r.get("product")),
            status=status_from(r.get("status")), status_message=r.get("rejection_reason"), ts=parse_ts(r.get("created_at")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        out = []
        for o in await self.get_order_book():
            if o.filled_quantity:
                out.append(Trade(broker_trade_id=f"{o.broker_order_id}-1", broker_order_id=o.broker_order_id, symbol=o.symbol,
                                 side=o.side, quantity=o.filled_quantity, price=o.average_price or 0.0, product=o.product, ts=o.ts))
        return out

    async def get_positions(self) -> list[Position]:
        d = await self._call("GET", "/v1/positions") or []
        rows = d.get("positions", d) if isinstance(d, dict) else d
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("net_qty") or r.get("qty")),
                         average_price=rupees(r.get("avg_price")), last_price=rupees(r.get("ltp")), product=product_from(r.get("product")),
                         realised_pnl=rupees(r.get("realised_pnl")), unrealised_pnl=rupees(r.get("pnl")), broker=self.name) for r in rows]

    async def get_holdings(self) -> list[Holding]:
        d = await self._call("GET", "/v1/holdings") or []
        rows = d.get("holdings", d) if isinstance(d, dict) else d
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("qty")), average_price=rupees(r.get("avg_price")),
                        last_price=rupees(r.get("ltp")), isin=r.get("isin"), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/v1/funds") or {}
        avail, used = rupees(d.get("available")), rupees(d.get("utilised"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id="", broker=self.name)
