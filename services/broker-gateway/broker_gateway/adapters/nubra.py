"""Nubra (api.nubra.io, "V3" intent orders).

Login: ``POST /totp/login`` ``{phone, totp}`` (header ``x-device-id``) -> ``auth_token``; ``POST /verifypin``
``{pin}`` with that token -> ``session_token`` (Bearer). Orders: ``POST /sentinel/orders/create`` ``{orders: [{refId,
qty, side, deliveryType CNC/IDAY, priceType LIMIT/MARKET, validityType DAY/IOC, entryPrice, entryConfig}]}``. Stops are
ordinary orders carrying an LTP trigger in ``entryConfig``. **Prices are integer paise.** Instruments are addressed by
Nubra's ``ref_id`` from the daily reference data.
"""

from __future__ import annotations

from typing import Any, ClassVar

from algo_common.timeutils import now_ist
from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from, status_from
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
    Trade,
)


def paise(v: float | None) -> int:
    return round(float(v or 0) * 100)


def rupees(v: Any) -> float:
    return round(num(v) / 100, 2)


def _nubra_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, dt = str(rec.get("exchange", "")).upper(), str(rec.get("derivative_type", "")).upper()
    if ex == "MCX":
        return "MCX"
    if dt in ("STOCK", "", "EQ"):
        return ex if ex in ("NSE", "BSE") else None
    vals["option"] = vals.get("option") or ("FUT" if dt == "FUT" else None)
    return {"NSE": "NFO", "BSE": "BFO"}.get(ex)


NUBRA_SPEC = MasterSpec(
    token=("ref_id",), brsymbol=("stock_name",), exchange=("exchange",), underlying=("asset",), expiry=("expiry",),
    strike=("strike_price",), option=("option_type",), instrument=("derivative_type",), lot=("lot_size",), tick=("tick_size",),
    name=("asset",), strike_scale=0.01, tick_scale=0.01, exchange_fn=_nubra_exchange,
    brexchange_fn=lambda rec, v: str(rec.get("exchange", "")).upper(),
)


class NubraAdapter(HttpBrokerAdapter):
    name = "nubra"
    display_name = "Nubra"
    auth_type = "totp"
    base_url = "https://api.nubra.io"
    docs_url = "https://nubra.io/products/api"
    rate_limit_per_sec = 9.0
    master_spec = NUBRA_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="phone", label="Registered mobile number"),
        CredentialField(name="mpin", label="MPIN", secret=True),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
        CredentialField(name="device_id", label="Device ID", required=False, help="Any stable name for this server"),
    ]
    setup_steps = ("Enable TOTP for your Nubra account in the Nubra app.",
                   "Enter your mobile number and MPIN; log in each day with your TOTP.")

    @property
    def device(self) -> str:
        return str(self.credentials.get("device_id") or "ALGODESK")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "x-device-id": self.device}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        self.session = {}
        body = await self.request("POST", "/totp/login", json={"phone": self.credentials["phone"],
                                                                "totp": resolve_totp(self.credentials, inputs), "otp": ""})
        auth = body.get("auth_token") or (body.get("data") or {}).get("auth_token")
        if not auth:
            raise BrokerAuthError(f"Nubra TOTP login failed: {self.error_message(body)}")
        body = await self.request("POST", "/verifypin", json={"pin": self.credentials["mpin"]},
                                  headers={"Authorization": f"Bearer {auth}"})
        sess = body.get("session_token") or (body.get("data") or {}).get("session_token")
        if not sess:
            raise BrokerAuthError(f"Nubra PIN verification failed: {self.error_message(body)}")
        self.session = {"access_token": sess, "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def download_master(self) -> dict[str, bytes]:
        day = now_ist().strftime("%Y-%m-%d")
        out: dict[str, bytes] = {}
        for ex in ("NSE", "BSE", "MCX"):
            r = await self.http.get(f"/refdata/refdata/{day}", params={"exchange": ex}, headers=self.headers())
            if r.status_code >= 400:
                raise BrokerError(f"Nubra refdata {ex}: HTTP {r.status_code}")
            out[f"{ex}.json"] = r.content
        return out

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and body.get("error"):
            raise BrokerError(f"Nubra: {self.error_message(body.get('error') or body)}")
        return body

    def _item(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        price_type = "LIMIT" if req.order_type in (OrderType.LIMIT, OrderType.SL) else "MARKET"
        item: dict[str, Any] = {"refId": int(row.token), "qty": req.quantity, "side": req.side.value,
                                "deliveryType": "IDAY" if req.product == Product.MIS else "CNC", "priceType": price_type,
                                "validityType": "IOC" if price_type == "MARKET" else "DAY", "isMultiLeg": False,
                                "executionMode": "ENTRY", "stratTags": [(req.tag or "algodesk")[:20]]}
        if price_type == "LIMIT":
            item["entryPrice"] = paise(req.price)
        if req.order_type in (OrderType.SL, OrderType.SL_M) and req.trigger_price:
            bound = "atOrAbove" if req.side.value == "BUY" else "atOrBelow"
            item["entryConfig"] = {"triggers": {"ltp": {bound: {"value": paise(req.trigger_price)}}}}
        return item

    async def place_order(self, req: OrderRequest) -> OrderAck:
        body = await self._call("POST", "/sentinel/orders/create", json={"orders": [self._item(req)]})
        first = (body.get("orders") or body.get("data") or [{}]) if isinstance(body, dict) else body
        first = first[0] if isinstance(first, list) and first else first
        oid = (first or {}).get("intentOrderId") or (first or {}).get("orderId") or (first or {}).get("order_id")
        if not oid:
            raise BrokerError("Nubra did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Nubra modify needs the original order")
        item = self._item(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        item = {k: v for k, v in item.items() if k not in ("refId", "side", "isMultiLeg", "executionMode", "stratTags")}
        item["orderId"] = int(broker_order_id)
        await self._call("POST", "/sentinel/orders/modify", json={"orders": [item]})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("POST", "/sentinel/orders/cancel", json={"orders": [{"orderId": int(broker_order_id)}]})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("displayName") or r.get("symbol") or ""),
                                token=r.get("refId") or r.get("ref_id"))

    async def get_order_book(self) -> list[Order]:
        body = await self._call("GET", "/sentinel/orders")
        rows = body.get("orders", body.get("data", [])) if isinstance(body, dict) else body
        return [Order(
            broker_order_id=str(r.get("intentOrderId") or r.get("orderId")), symbol=self._canon(r), side=side_from(r.get("side")),
            quantity=as_int(r.get("orderQty") or r.get("qty")), filled_quantity=as_int(r.get("filledQty")),
            price=rupees(r.get("orderPrice")), average_price=rupees(r.get("filledPrice") or r.get("avgPrice")),
            order_type=OrderType.LIMIT if str(r.get("priceType")).upper() == "LIMIT" else OrderType.MARKET,
            product=Product.MIS if str(r.get("deliveryType")).upper() == "IDAY" else Product.CNC,
            status=status_from(r.get("orderStatus") or r.get("status")), ts=parse_ts(r.get("orderTime")),
        ) for r in rows or []]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=f"{o.broker_order_id}-1", broker_order_id=o.broker_order_id, symbol=o.symbol, side=o.side,
                      quantity=o.filled_quantity, price=o.average_price or 0.0, product=o.product, ts=o.ts)
                for o in await self.get_order_book() if o.filled_quantity]

    async def get_positions(self) -> list[Position]:
        body = await self._call("GET", "/sentinel/portfolio/positions")
        rows = body.get("positions", body.get("data", [])) if isinstance(body, dict) else body
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("netqty") or r.get("qty")),
                         average_price=rupees(r.get("avgPrice")), last_price=rupees(r.get("ltp") or r.get("lastTradedPrice")),
                         product=Product.MIS if str(r.get("deliveryType")).upper() == "IDAY" else Product.NRML,
                         unrealised_pnl=rupees(r.get("netPnl")), broker=self.name) for r in rows or []]

    async def get_holdings(self) -> list[Holding]:
        body = await self._call("GET", "/sentinel/portfolio/holdings")
        rows = body.get("holdings", body.get("data", [])) if isinstance(body, dict) else body
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("qty")), average_price=rupees(r.get("avgPrice")),
                        last_price=rupees(r.get("ltp")), broker=self.name) for r in rows or []]

    async def get_funds(self) -> Funds:
        body = await self._call("GET", "/sentinel/portfolio/user_funds_and_margin")
        d: dict[str, Any] = (body.get("port_funds_and_margin", body.get("data", body)) if isinstance(body, dict) else None) or {}
        avail = rupees(d.get("net_withdrawal_amount") or d.get("total_available_margin") or d.get("available"))
        used = rupees(d.get("total_margin_blocked") or d.get("utilised"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.credentials.get("phone", ""))[-4:], broker=self.name)
