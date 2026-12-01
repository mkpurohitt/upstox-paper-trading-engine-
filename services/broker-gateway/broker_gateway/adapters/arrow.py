"""Arrow (edge.arrow.trade).

Login: ``app.arrow.trade/app/login?appID=`` -> ``request-token`` -> ``POST /auth/app/authenticate-token``
``{appID, token, checkSum: sha256("appID:secret:token")}`` -> ``data.token``. Requests send ``appID`` and ``token``
headers. Orders: ``POST /order/regular`` with trading symbols and Noren-style codes (MKT / LMT / SL-LMT / SL-MKT,
products C / M / I, sides B / S).
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar
from urllib.parse import quote

from broker_gateway.adapters._common import (
    day_end_expiry,
    order_type_from,
    parse_ts,
    product_from,
    side_from,
    status_from,
)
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

ORDER = {OrderType.MARKET: "MKT", OrderType.LIMIT: "LMT", OrderType.SL: "SL-LMT", OrderType.SL_M: "SL-MKT"}
PRODUCT = {Product.CNC: "C", Product.NRML: "M", Product.MIS: "I"}
ARROW_SPEC = MasterSpec(
    token=("Token",), brsymbol=("TradingSymbol",), exchange=("ExchSeg",), underlying=("Underlying", "Symbol"), expiry=("Expiry",),
    strike=("StrikePrice",), option=("OptionType",), lot=("LotSize",), tick=("TickSize",), name=("FullName",),
)


class ArrowAdapter(HttpBrokerAdapter):
    name = "arrow"
    display_name = "Arrow"
    auth_type = "oauth"
    base_url = "https://edge.arrow.trade"
    docs_url = "https://docs.arrow.trade/"
    rate_limit_per_sec = 9.0
    master_urls = {"all": "https://edge.arrow.trade/all"}
    master_spec = ARROW_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="app_id", label="App ID"),
        CredentialField(name="api_secret", label="App secret", secret=True),
    ]
    setup_steps = ("Create an app on Arrow's developer portal and set its redirect URL to the one shown here.",
                   "Copy the app ID and secret, then click Connect.")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "appID": str(self.credentials.get("app_id", ""))}
        if self.session.get("access_token"):
            h["token"] = str(self.session["access_token"])
        return h

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"https://app.arrow.trade/app/login?appID={quote(self.credentials['app_id'], safe='')}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        tok = params.get("request-token") or params.get("request_token") or params.get("requestToken") or params.get("code")
        if not tok:
            raise BrokerAuthError("Arrow did not return a request token")
        app_id, secret = self.credentials["app_id"], self.credentials["api_secret"]
        body = await self.request("POST", "/auth/app/authenticate-token", json={
            "appID": app_id, "token": tok, "checkSum": hashlib.sha256(f"{app_id}:{secret}:{tok}".encode()).hexdigest()})
        data = body.get("data") or {}
        if body.get("status") != "success" or not data.get("token"):
            raise BrokerAuthError(f"Arrow login failed: {self.error_message(body)}")
        self.session = {"access_token": data["token"], "user_id": data.get("userID"), "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() in ("error", "failed"):
            raise BrokerError(f"Arrow: {self.error_message(body)}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        m = self.symbol_map(req.symbol)
        p = {"exchange": req.symbol.split(":", 1)[0], "symbol": m["tradingsymbol"], "quantity": str(req.quantity),
             "transactionType": "B" if req.side == Side.BUY else "S", "order": ORDER[req.order_type], "product": PRODUCT[req.product],
             "price": str(req.price or 0), "validity": "DAY", "disclosedQty": "0", "remarks": (req.tag or "algodesk")[:16]}
        if req.trigger_price:
            p["triggerPrice"] = str(req.trigger_price)
        return p

    async def place_order(self, req: OrderRequest) -> OrderAck:
        d = await self._call("POST", "/order/regular", json=self._payload(req))
        oid = (d or {}).get("orderNo") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("Arrow did not return an order number")
        return OrderAck(broker_order_id=str(oid))

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Arrow modify needs the original order")
        p = self._payload(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        await self._call("PATCH", f"/order/regular/{broker_order_id}", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/order/regular/{broker_order_id}")
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("symbol", "")), token=r.get("token"))

    async def get_order_book(self) -> list[Order]:
        return [Order(
            broker_order_id=str(r.get("orderNo") or r.get("id")), symbol=self._canon(r), side=side_from(r.get("transactionType")),
            quantity=as_int(r.get("quantity")), filled_quantity=as_int(r.get("fillQuantity")), price=num(r.get("price")),
            trigger_price=num(r.get("triggerPrice")), average_price=num(r.get("averagePrice") or r.get("fillPrice")),
            order_type=order_type_from(r.get("order")), product=product_from(r.get("product")), status=status_from(r.get("orderStatus")),
            status_message=r.get("rejectReason"), ts=parse_ts(r.get("orderTime") or r.get("requestTime")),
        ) for r in await self._call("GET", "/user/orders") or []]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=str(r.get("fillId") or f"{r.get('orderNo')}-{i}"), broker_order_id=str(r.get("orderNo")),
                      symbol=self._canon(r), side=side_from(r.get("transactionType")), quantity=as_int(r.get("fillQuantity")),
                      price=num(r.get("fillPrice")), product=product_from(r.get("product")), ts=parse_ts(r.get("fillTime")))
                for i, r in enumerate(await self._call("GET", "/user/trades") or [])]

    async def get_positions(self) -> list[Position]:
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("netQty") or r.get("netQuantity")),
                         average_price=num(r.get("netAvgPrice") or r.get("avgPrice")), last_price=num(r.get("ltp")),
                         product=product_from(r.get("product")), realised_pnl=num(r.get("realizedPnl")),
                         unrealised_pnl=num(r.get("unrealizedPnl")), broker=self.name)
                for r in await self._call("GET", "/user/positions") or []]

    async def get_holdings(self) -> list[Holding]:
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("quantity") or r.get("holdQty")),
                        average_price=num(r.get("avgPrice")), isin=r.get("isin"), broker=self.name)
                for r in await self._call("GET", "/user/holdings") or []]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/user/limits") or {}
        m = d.get("margin") or d
        avail, used = num(m.get("allocated") or m.get("available")), num(m.get("utilized"))
        return Funds(available=avail - used, used=used, total=avail)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.session.get("user_id") or ""), broker=self.name)
