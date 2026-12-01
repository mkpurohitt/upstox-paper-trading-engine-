"""IIFL Capital (api.iiflcapital.com/v1 - the new IIFL Capital Services API, distinct from IIFL's XTS host).

OAuth: ``markets.iiflcapital.com/?v=1&appkey=&redirecturl=`` -> ``authCode`` + ``clientId`` ->
``POST /getusersession`` ``{checkSum: sha256(clientId + authCode + appSecret)}`` -> ``userSession`` (Bearer). Orders use
the ``instrumentId`` with exchanges NSEEQ / BSEEQ / NSEFO / BSEFO / MCXCOMM and products INTRADAY / DELIVERY / NORMAL.
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar
from urllib.parse import quote_plus

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from, status_from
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

EXCH = {"NSE": "NSEEQ", "BSE": "BSEEQ", "NFO": "NSEFO", "BFO": "BSEFO", "MCX": "MCXCOMM", "CDS": "NSECURR"}
ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "SL", OrderType.SL_M: "SLM"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}
PRODUCT = {Product.MIS: "INTRADAY", Product.CNC: "DELIVERY", Product.NRML: "NORMAL"}
PRODUCT_REV = {"INTRADAY": Product.MIS, "DELIVERY": Product.CNC, "NORMAL": Product.NRML, "BNPL": Product.CNC}
BASE = "https://api.iiflcapital.com/v1"

IIFLCAP_SPEC = MasterSpec(
    token=("Instrument ID",), brsymbol=("Trading Symbol",), exchange=("Exchange",), underlying=("Underlying Instrument Symbol",),
    expiry=("Expiry",), strike=("Strike Price",), option=("Option Type",), instrument=("Instrument Type",), lot=("Lot Size",),
    tick=("Tick Size",), name=("Underlying Instrument Name",),
    exchange_map={"NSEEQ": "NSE", "BSEEQ": "BSE", "NSEFO": "NFO", "BSEFO": "BFO", "MCXCOMM": "MCX", "NSECURR": "CDS"},
)


def _first(body: Any) -> dict[str, Any]:
    res = body.get("result") if isinstance(body, dict) else body
    if isinstance(res, list):
        return res[0] if res and isinstance(res[0], dict) else {}
    return res if isinstance(res, dict) else {}


class IiflCapitalAdapter(HttpBrokerAdapter):
    name = "iiflcapital"
    display_name = "IIFL Capital"
    auth_type = "oauth"
    base_url = BASE
    docs_url = "https://api.iiflcapital.com/"
    rate_limit_per_sec = 9.0
    master_urls = {seg: f"{BASE}/contractfiles/{seg}.csv" for seg in ("NSEEQ", "BSEEQ", "NSEFO", "BSEFO", "MCXCOMM")}
    master_spec = IIFLCAP_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="client_id", label="Client ID"),
        CredentialField(name="api_key", label="App key"),
        CredentialField(name="api_secret", label="App secret", secret=True),
    ]
    setup_steps = ("Register an app on IIFL Capital's API portal and whitelist the redirect URL shown here exactly.",
                   "Copy the app key and secret, then click Connect.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    def login_url(self, state: str, redirect_uri: str) -> str:
        ret = f"{redirect_uri}?state={quote_plus(state)}"
        return f"https://markets.iiflcapital.com/?v=1&appkey={quote_plus(self.credentials['api_key'])}&redirecturl={quote_plus(ret)}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        code = params.get("authCode") or params.get("authcode") or params.get("auth_code") or params.get("code")
        client = params.get("clientId") or params.get("clientid") or params.get("client_id") or self.credentials.get("client_id")
        if not code or not client:
            raise BrokerAuthError("IIFL Capital did not return an auth code - check the whitelisted redirect URL")
        checksum = hashlib.sha256(f"{client}{code}{self.credentials['api_secret']}".encode()).hexdigest()
        body = await self.request("POST", "/getusersession", json={"checkSum": checksum})
        if not body.get("userSession"):
            raise BrokerAuthError(f"IIFL Capital session failed: {self.error_message(body)}")
        self.session = {"access_token": body["userSession"], "user_id": client, "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() in ("error", "failed", "failure"):
            raise BrokerError(f"IIFL Capital: {self.error_message(body)}")
        return body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        ex = req.symbol.split(":", 1)[0]
        p: dict[str, Any] = {"instrumentId": str(row.token), "exchange": EXCH.get(ex, ex), "transactionType": req.side.value,
                             "quantity": str(req.quantity), "orderComplexity": "REGULAR", "product": PRODUCT[req.product],
                             "orderType": ORDER_TYPE[req.order_type], "validity": "DAY", "apiOrderSource": "algodesk",
                             "orderTag": (req.tag or "")[:20]}
        if req.price:
            p["price"] = float(req.price)
        if req.trigger_price:
            p["slTriggerPrice"] = float(req.trigger_price)
        return p

    async def place_order(self, req: OrderRequest) -> OrderAck:
        res = _first(await self._call("POST", "/orders", json=[self._payload(req)]))
        oid = res.get("brokerOrderId") or res.get("orderId")
        if not oid:
            raise BrokerError(f"IIFL Capital did not return an order id: {res.get('message', '')}")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        p: dict[str, Any] = {"quantity": str(req.quantity or (original.quantity if original else 0)), "validity": "DAY"}
        if req.order_type or original:
            p["orderType"] = ORDER_TYPE[req.order_type or original.order_type]  # type: ignore[union-attr]
        if req.price is not None:
            p["price"] = float(req.price)
        if req.trigger_price is not None:
            p["slTriggerPrice"] = float(req.trigger_price)
        await self._call("PUT", f"/orders/{broker_order_id}", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/orders/{broker_order_id}")
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSEEQ")), str(r.get("tradingSymbol") or r.get("symbol") or ""),
                                token=r.get("instrumentId") or r.get("token"))

    @staticmethod
    def _rows(body: Any) -> list[dict[str, Any]]:
        res = body.get("result") if isinstance(body, dict) else body
        return [r for r in res or [] if isinstance(r, dict) and (r.get("brokerOrderId") or r.get("tradingSymbol") or r.get("instrumentId"))]

    async def get_order_book(self) -> list[Order]:
        return [Order(
            broker_order_id=str(r.get("brokerOrderId") or r.get("orderId")), symbol=self._canon(r),
            side=side_from(r.get("transactionType")), quantity=as_int(r.get("quantity")),
            filled_quantity=as_int(r.get("filledQuantity")), price=num(r.get("price")), trigger_price=num(r.get("slTriggerPrice")),
            average_price=num(r.get("averageTradedPrice") or r.get("averagePrice")),
            order_type=ORDER_TYPE_REV.get(str(r.get("orderType")).upper(), OrderType.MARKET),
            product=PRODUCT_REV.get(str(r.get("product")).upper(), Product.MIS), status=status_from(r.get("orderStatus")),
            status_message=r.get("rejectionReason"), ts=parse_ts(r.get("orderTime") or r.get("exchangeTime")),
        ) for r in self._rows(await self._call("GET", "/orders"))]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=str(r.get("tradeId") or r.get("exchangeTradeId") or f"{r.get('brokerOrderId')}-{i}"),
                      broker_order_id=str(r.get("brokerOrderId")), symbol=self._canon(r), side=side_from(r.get("transactionType")),
                      quantity=as_int(r.get("filledQuantity") or r.get("quantity")),
                      price=num(r.get("averageTradedPrice") or r.get("price")),
                      product=PRODUCT_REV.get(str(r.get("product")).upper(), Product.MIS), ts=parse_ts(r.get("exchangeTime")))
                for i, r in enumerate(self._rows(await self._call("GET", "/trades")))]

    async def get_positions(self) -> list[Position]:
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("netQuantity")), average_price=num(r.get("netAveragePrice")),
                         last_price=num(r.get("ltp")), product=PRODUCT_REV.get(str(r.get("product")).upper(), Product.MIS),
                         realised_pnl=num(r.get("realizedPnl")), broker=self.name)
                for r in self._rows(await self._call("GET", "/positions"))]

    async def get_holdings(self) -> list[Holding]:
        return [Holding(symbol=self.from_broker("NSEEQ", str(r.get("nseTradingSymbol") or r.get("bseTradingSymbol") or "")),
                        quantity=as_int(r.get("totalQuantity") or r.get("quantity")) + as_int(r.get("t1Quantity")),
                        average_price=num(r.get("averagePrice")), last_price=num(r.get("ltp")), isin=r.get("isin"), broker=self.name)
                for r in self._rows(await self._call("GET", "/holdings"))]

    async def get_funds(self) -> Funds:
        res = _first(await self._call("GET", "/limits/equity"))
        total = num(res.get("tradingLimit")) or num(res.get("openingCashLimit")) + num(res.get("collateralMargin"))
        used = num(res.get("utilizedMargin"))
        return Funds(available=total - used, used=used, total=total)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.session.get("user_id") or self.credentials.get("client_id") or ""), broker=self.name)
