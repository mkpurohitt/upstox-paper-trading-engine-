"""Samco (StockNote trade API, tradeapi.samco.in).

Session: ``POST /session/token`` ``{apiKey, apiSecret}`` -> ``sessionToken`` (header ``x-session-token``). Samco only
accepts orders from IPs registered on its developer dashboard. Orders use the trading symbol with order types MKT / L /
SL / SL-M and a ``marketProtection`` percentage for market orders (the exchanges' market-price-protection rule).
"""

from __future__ import annotations

from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, product_from, side_from, status_from
from broker_gateway.base import BrokerAuthError, BrokerError, HttpBrokerAdapter, as_int, num
from broker_gateway.masters import MasterSpec, option_from_suffix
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
    Profile,
    Trade,
)

ORDER_TYPE = {OrderType.MARKET: "MKT", OrderType.LIMIT: "L", OrderType.SL: "SL", OrderType.SL_M: "SL-M"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}

SAMCO_SPEC = MasterSpec(
    token=("symbolCode", "Token", "token"), brsymbol=("tradingSymbol",), exchange=("exchange", "Exchange"),
    underlying=("name", "symbolName"), expiry=("expiryDate",), strike=("strikePrice",), instrument=("instrument", "Instrument"),
    lot=("lotSize",), tick=("tickSize",), name=("symbolName", "name"),
    exchange_fn=option_from_suffix(("tradingSymbol",), ("exchange", "Exchange")),
)


def market_protection(price_hint: float | None) -> str:
    """Exchange MPP slabs (equity/futures): 2% below Rs 100, 1% to Rs 500, 0.5% above."""
    if not price_hint:
        return "2"
    return "2" if price_hint < 100 else "1" if price_hint <= 500 else "0.5"


class SamcoAdapter(HttpBrokerAdapter):
    name = "samco"
    display_name = "Samco"
    auth_type = "api_key"
    base_url = "https://tradeapi.samco.in"
    docs_url = "https://docs-tradeapi.samco.in/"
    rate_limit_per_sec = 5.0
    master_urls = {"scripmaster": "https://developers.stocknote.com/doc/ScripMaster.csv"}
    master_spec = SAMCO_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]
    setup_steps = ("Create an app at tradeapi.samco.in and register this server's static IP under Static IPs.",
                   "Copy the API key and secret, then click Log in.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.session.get("access_token"):
            h["x-session-token"] = str(self.session["access_token"])
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        body = await self.request("POST", "/session/token", json={"apiKey": self.credentials["api_key"],
                                                                   "apiSecret": self.credentials["api_secret"]})
        if body.get("status") != "Success" or not body.get("sessionToken"):
            raise BrokerAuthError(f"Samco login failed: {body.get('statusMessage') or self.error_message(body)}")
        self.session = {"access_token": body["sessionToken"], "user_id": body.get("accountID"),
                        "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and body.get("status") == "Failure":
            msg = str(body.get("statusMessage", ""))
            if "no " in msg.lower() and "found" in msg.lower():
                return {}
            raise BrokerError(f"Samco: {msg}")
        return body

    def _tsym(self, symbol: str) -> str:
        row = self.ins(symbol)
        return row.brsymbol if row is not None else symbol.split(":", 1)[-1]

    async def place_order(self, req: OrderRequest) -> OrderAck:
        p: dict[str, Any] = {"symbolName": self._tsym(req.symbol), "exchange": req.symbol.split(":", 1)[0],
                             "transactionType": req.side.value, "orderType": ORDER_TYPE[req.order_type],
                             "quantity": str(req.quantity), "disclosedQuantity": "0", "orderValidity": "DAY",
                             "productType": req.product.value}
        if req.order_type in (OrderType.LIMIT, OrderType.SL):
            p["price"] = str(req.price)
        if req.order_type in (OrderType.SL, OrderType.SL_M):
            p["triggerPrice"] = str(req.trigger_price)
        if req.order_type in (OrderType.MARKET, OrderType.SL_M):
            p["marketProtection"] = market_protection(req.trigger_price or req.price)
        body = await self._call("POST", "/order/placeOrder", json=p)
        oid = body.get("orderNumber") or body.get("ordernumber")
        if not oid:
            raise BrokerError(f"Samco did not return an order number: {body.get('statusMessage', '')}")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        ot = req.order_type or (original.order_type if original else OrderType.LIMIT)
        p: dict[str, Any] = {"orderType": ORDER_TYPE[ot], "quantity": str(req.quantity or (original.quantity if original else 0)),
                             "orderValidity": "DAY"}
        if req.price is not None or (original and original.price):
            p["price"] = str(req.price if req.price is not None else original.price if original else 0)
        if req.trigger_price is not None:
            p["triggerPrice"] = str(req.trigger_price)
        await self._call("PUT", f"/order/modifyOrder/{broker_order_id}", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", "/order/cancelOrder", params={"orderNumber": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("tradingSymbol", "")))

    async def get_order_book(self) -> list[Order]:
        rows = (await self._call("GET", "/order/orderBook")).get("orderBookDetails") or []
        return [Order(
            broker_order_id=str(r.get("orderNumber")), symbol=self._canon(r), side=side_from(r.get("transactionType")),
            quantity=as_int(r.get("totalQuanity") or r.get("quantity")), filled_quantity=as_int(r.get("filledQuantity")),
            price=num(r.get("orderPrice")), trigger_price=num(r.get("triggerPrice")), average_price=num(r.get("averagePrice")),
            order_type=ORDER_TYPE_REV.get(str(r.get("orderType")), OrderType.MARKET), product=product_from(r.get("productCode")),
            status=status_from(r.get("orderStatus")), status_message=r.get("rejectionReason"), ts=parse_ts(r.get("orderTime")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = (await self._call("GET", "/trade/tradeBook")).get("tradeBookDetails") or []
        return [Trade(broker_trade_id=str(r.get("tradeNumber") or f"{r.get('orderNumber')}-{i}"),
                      broker_order_id=str(r.get("orderNumber")), symbol=self._canon(r), side=side_from(r.get("transactionType")),
                      quantity=as_int(r.get("filledQuantity") or r.get("quantity")), price=num(r.get("tradePrice")),
                      product=product_from(r.get("productCode")), ts=parse_ts(r.get("tradeTime"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        out = []
        for ptype in ("DAY", "NET"):
            for r in (await self._call("GET", "/position/getPositions", params={"positionType": ptype})).get("positionDetails") or []:
                qty = as_int(r.get("netQuantity"))
                avg = num(r.get("averageBuyPrice")) if qty >= 0 else num(r.get("averageSellPrice"))
                out.append(Position(symbol=self._canon(r), quantity=qty, average_price=avg, last_price=num(r.get("lastTradedPrice")),
                                    product=product_from(r.get("productCode")), realised_pnl=num(r.get("realizedGainAndLoss")),
                                    unrealised_pnl=num(r.get("unrealizedGainAndLoss")), broker=self.name))
            if out:
                break
        return out

    async def get_holdings(self) -> list[Holding]:
        rows = (await self._call("GET", "/holding/getHoldings")).get("holdingDetails") or []
        return [Holding(symbol=self.from_broker(str(r.get("exchange", "NSE")), str(r.get("tradingSymbol", ""))),
                        quantity=as_int(r.get("holdingsQuantity")), average_price=num(r.get("averagePrice")),
                        last_price=num(r.get("lastTradedPrice")), pnl=num(r.get("totalGainAndLoss")), broker=self.name)
                for r in rows]

    async def get_funds(self) -> Funds:
        body = await self._call("GET", "/limit/getLimits")
        eq = body.get("equityLimit") or {}
        avail, used = num(eq.get("netAvailableMargin")), num(eq.get("marginUsed"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.session.get("user_id") or ""), broker=self.name)
