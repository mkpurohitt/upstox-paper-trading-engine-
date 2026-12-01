"""m.Stock by Mirae Asset ("Type B" trading API, api.mstock.trade/openapi/typeb).

Login: ``POST /connect/login`` ``{clientcode, password, totp}`` -> ``refreshToken``, then
``POST /session/verifytotp`` ``{refreshToken, totp}`` -> ``jwtToken`` (sent as Bearer with ``X-PrivateKey`` = API key and
``X-Mirae-Version: 1``). Orders follow the SmartAPI-style vocabulary (variety NORMAL/STOPLOSS, DELIVERY/INTRADAY/
CARRYFORWARD, STOPLOSS_LIMIT/STOPLOSS_MARKET) and need the ``symboltoken`` from the instrument master.
"""

from __future__ import annotations

from typing import Any, ClassVar

from broker_gateway.adapters._common import (
    day_end_expiry,
    order_type_from,
    parse_ts,
    product_from,
    side_from,
    status_from,
)
from broker_gateway.adapters._totp import resolve_totp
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
    Product,
    Profile,
    Trade,
)

ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "STOPLOSS_LIMIT",
              OrderType.SL_M: "STOPLOSS_MARKET"}
PRODUCT = {Product.CNC: "DELIVERY", Product.MIS: "INTRADAY", Product.NRML: "CARRYFORWARD"}
SMARTAPI_SPEC = MasterSpec(
    token=("token",), brsymbol=("symbol",), exchange=("exch_seg",), underlying=("name",), expiry=("expiry",),
    strike=("strike",), instrument=("instrumenttype",), lot=("lotsize",), tick=("tick_size",), name=("name",),
    exchange_fn=option_from_suffix(("symbol",), ("exch_seg",)),
)


class MstockAdapter(HttpBrokerAdapter):
    name = "mstock"
    display_name = "m.Stock (Mirae Asset)"
    auth_type = "totp"
    base_url = "https://api.mstock.trade"
    docs_url = "https://tradingapi.mstock.com/docs/v1/"
    rate_limit_per_sec = 9.0
    api: ClassVar[str] = "/openapi/typeb"
    master_urls = {"scripmaster": "https://api.mstock.trade/openapi/typeb/instruments/OpenAPIScripMaster"}
    master_spec = SMARTAPI_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="client_id", label="Client code"),
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="password", label="Password", secret=True),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
    ]
    setup_steps = ("Generate an API key in m.Stock's Trading API portal (Type B).",
                   "Enter your client code, password and API key; log in each day with your TOTP.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json", "X-Mirae-Version": "1",
             "X-PrivateKey": str(self.credentials.get("api_key", ""))}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        totp = resolve_totp(self.credentials, inputs)
        self.session = {}
        body = await self.request("POST", f"{self.api}/connect/login", json={
            "clientcode": self.credentials["client_id"], "password": self.credentials["password"], "totp": totp, "state": ""})
        data = body.get("data") or {}
        refresh = data.get("refreshToken") or data.get("jwtToken")
        if not refresh:
            raise BrokerAuthError(f"m.Stock login failed: {self.error_message(body)}")
        if not data.get("jwtToken") or data.get("refreshToken"):
            body = await self.request("POST", f"{self.api}/session/verifytotp", json={"refreshToken": refresh, "totp": totp})
            data = body.get("data") or {}
        if not data.get("jwtToken"):
            raise BrokerAuthError(f"m.Stock TOTP verification failed: {self.error_message(body)}")
        self.session = {"access_token": data["jwtToken"], "feed_token": data.get("feedToken"),
                        "user_id": self.credentials["client_id"], "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.api}{path}", **kw)
        if isinstance(body, dict) and body.get("status") in (False, "false", "error"):
            msg = self.error_message(body)
            if "no data" in msg.lower():
                return []
            raise BrokerError(f"m.Stock: {msg}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        return {"variety": "STOPLOSS" if req.order_type in (OrderType.SL, OrderType.SL_M) else "NORMAL",
                "tradingsymbol": row.brsymbol, "symboltoken": row.token, "exchange": req.symbol.split(":", 1)[0],
                "transactiontype": req.side.value, "ordertype": ORDER_TYPE[req.order_type], "quantity": str(req.quantity),
                "producttype": PRODUCT[req.product], "price": str(req.price or 0), "triggerprice": str(req.trigger_price or 0),
                "squareoff": "0", "stoploss": "0", "trailingStopLoss": "", "disclosedquantity": "0", "duration": "DAY",
                "ordertag": (req.tag or "")[:20]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        data = await self._call("POST", "/orders/regular", json=self._payload(req))
        first = data[0] if isinstance(data, list) and data else data or {}
        return OrderAck(broker_order_id=str(first.get("orderid")), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("m.Stock modify needs the original order")
        p = self._payload(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        p.update({"orderid": broker_order_id, "modqty_remng": "0"})
        await self._call("PUT", f"/orders/regular/{broker_order_id}", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/orders/regular/{broker_order_id}", json={"orderid": broker_order_id, "variety": "NORMAL"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("tradingsymbol") or r.get("SYMBOL") or ""),
                                token=r.get("symboltoken") or r.get("SEC_ID"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/orders") or []
        return [Order(
            broker_order_id=str(r.get("orderid")), symbol=self._canon(r), side=side_from(r.get("transactiontype")),
            quantity=as_int(r.get("quantity")), filled_quantity=as_int(r.get("filledshares")), price=num(r.get("price")),
            trigger_price=num(r.get("triggerprice")), average_price=num(r.get("averageprice")),
            order_type=order_type_from(r.get("ordertype")), product=product_from(r.get("producttype")),
            status=status_from(r.get("status")), status_message=r.get("text"), ts=parse_ts(r.get("updatetime")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("GET", "/tradebook") or []
        return [Trade(broker_trade_id=str(r.get("TRADE_NUMBER") or f"{r.get('ORDER_NUMBER')}-{i}"),
                      broker_order_id=str(r.get("ORDER_NUMBER")), symbol=self._canon(r), side=side_from(r.get("BUY_SELL")),
                      quantity=as_int(r.get("QUANTITY")), price=num(r.get("PRICE")), product=product_from(r.get("PRODUCT")),
                      ts=parse_ts(r.get("ORDER_DATE_TIME"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("GET", "/portfolio/positions") or []
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("netqty")), average_price=num(r.get("avgnetprice")),
                         last_price=num(r.get("ltp")), product=product_from(r.get("producttype")),
                         realised_pnl=num(r.get("realised")), unrealised_pnl=num(r.get("unrealised") or r.get("pnl")),
                         broker=self.name) for r in rows]

    async def get_holdings(self) -> list[Holding]:
        data = await self._call("GET", "/portfolio/holdings") or []
        rows = data.get("holdings", []) if isinstance(data, dict) else data
        return [Holding(symbol=self.from_broker(str(r.get("exchange", "NSE")), str(r.get("tradingsymbol", "")),
                                                token=r.get("symboltoken")),
                        quantity=as_int(r.get("quantity")), average_price=num(r.get("averageprice")), last_price=num(r.get("ltp")),
                        pnl=num(r.get("profitandloss")), isin=r.get("isin"), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        data = await self._call("GET", "/user/fundsummary") or [{}]
        d = data[0] if isinstance(data, list) and data else data
        avail, used = num(d.get("AVAILABLE_BALANCE")), num(d.get("AMOUNT_UTILIZED"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.credentials.get("client_id", "")), broker=self.name)
