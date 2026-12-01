"""Paytm Money (developer.paytmmoney.com).

OAuth: ``login.paytmmoney.com/merchant-login?apiKey=&state=`` -> ``requestToken`` -> ``POST /accounts/v2/gettoken``.
Requests carry ``x-jwt-token``. Orders name the instrument by ``security_id`` with exchange (NSE/BSE) and segment
(E equity, D derivatives); modify/cancel also need the order's ``serial_no`` and ``group_id`` from the order book.
"""

from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import urlencode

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

ORDER_TYPE = {OrderType.MARKET: "MKT", OrderType.LIMIT: "LMT", OrderType.SL: "SL", OrderType.SL_M: "SLM"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}
PRODUCT = {Product.CNC: "C", Product.MIS: "I", Product.NRML: "M"}
PRODUCT_REV = {"C": Product.CNC, "I": Product.MIS, "M": Product.NRML}


def _paytm_status(s: Any) -> OrderStatus:
    t = str(s or "").strip().lower()
    if t in ("successful", "traded", "executed", "complete", "completed"):
        return OrderStatus.COMPLETE
    if "reject" in t:
        return OrderStatus.REJECTED
    if "cancel" in t:
        return OrderStatus.CANCELLED
    if "trigger" in t:
        return OrderStatus.TRIGGER_PENDING
    return OrderStatus.OPEN


def _paytm_kind(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, it = str(rec.get("exchange", "")).upper(), str(rec.get("instrument_type", "")).upper()
    if it == "I":
        return {"NSE": "NSE_INDEX", "BSE": "BSE_INDEX"}.get(ex)
    if it in ("FUTIDX", "FUTSTK", "OPTIDX", "OPTSTK"):
        name = str(rec.get("name", "")).upper()
        if it.startswith("OPT"):
            vals["option"] = "CE" if "CALL" in name or name.endswith(" CE") else "PE" if "PUT" in name or name.endswith(" PE") else None
        else:
            vals["option"] = "FUT"
        return {"NSE": "NFO", "BSE": "BFO"}.get(ex)
    if it in ("ES", "ETF", "EQ"):
        return ex if ex in ("NSE", "BSE") else None
    return None


PAYTM_SPEC = MasterSpec(
    token=("security_id",), brsymbol=("symbol",), exchange=("exchange",), expiry=("expiry_date",), strike=("strike_price",),
    instrument=("instrument_type",), lot=("lot_size",), tick=("tick_size",), name=("name",), exchange_fn=_paytm_kind,
    underlying_fn=lambda rec, v: str(rec.get("name", "")).split(" ")[0] if str(rec.get("instrument_type", "")).upper() not in
    ("ES", "ETF") else str(rec.get("symbol", "")),
    brexchange_fn=lambda rec, v: str(rec.get("exchange", "")).upper(),
)


class PaytmAdapter(HttpBrokerAdapter):
    name = "paytm"
    display_name = "Paytm Money"
    auth_type = "oauth"
    base_url = "https://developer.paytmmoney.com"
    docs_url = "https://developer.paytmmoney.com/docs/"
    rate_limit_per_sec = 10.0
    exchanges = ("NSE", "BSE", "NFO", "BFO")
    master_urls = {"security_master": "https://developer.paytmmoney.com/data/v1/scrips/security_master.csv"}
    master_spec = PAYTM_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]
    setup_steps = ("Create an app on developer.paytmmoney.com and set its redirect URL to the one shown here.",
                   "Copy the API key and secret, then click Connect.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.session.get("access_token"):
            h["x-jwt-token"] = str(self.session["access_token"])
        return h

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"https://login.paytmmoney.com/merchant-login?{urlencode({'apiKey': self.credentials['api_key'], 'state': state})}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        tok = params.get("requestToken") or params.get("request_token")
        if not tok:
            raise BrokerAuthError("Paytm Money did not return a request token")
        body = await self.request("POST", "/accounts/v2/gettoken", json={"api_key": self.credentials["api_key"],
                                                                         "api_secret_key": self.credentials["api_secret"],
                                                                         "request_token": tok})
        if not body.get("access_token"):
            raise BrokerAuthError(f"Paytm Money token exchange failed: {self.error_message(body)}")
        self.session = {"access_token": body["access_token"], "public_access_token": body.get("public_access_token"),
                        "read_access_token": body.get("read_access_token"), "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() == "error":
            raise BrokerError(f"Paytm Money: {self.error_message(body)}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        ex = req.symbol.split(":", 1)[0]
        p: dict[str, Any] = {"txn_type": "B" if req.side.value == "BUY" else "S", "exchange": {"NFO": "NSE", "BFO": "BSE"}.get(ex, ex),
                             "segment": "D" if ex in ("NFO", "BFO") else "E", "product": PRODUCT[req.product],
                             "security_id": row.token, "quantity": req.quantity, "validity": "DAY",
                             "order_type": ORDER_TYPE[req.order_type], "price": req.price or 0, "source": "N"}
        if req.trigger_price:
            p["trigger_price"] = req.trigger_price
        return p

    async def place_order(self, req: OrderRequest) -> OrderAck:
        data = await self._call("POST", "/orders/v1/place/regular", json=self._payload(req))
        first = data[0] if isinstance(data, list) and data else data or {}
        return OrderAck(broker_order_id=str(first.get("order_no")), status=OrderStatus.PENDING)

    async def _raw_order(self, broker_order_id: str) -> dict[str, Any]:
        for r in await self._call("GET", "/orders/v1/user/orders") or []:
            if str(r.get("order_no")) == str(broker_order_id):
                return r
        raise BrokerError(f"Paytm Money order {broker_order_id} not found in today's order book")

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        r = await self._raw_order(broker_order_id)
        ot = req.order_type or (original.order_type if original else ORDER_TYPE_REV.get(str(r.get("order_type")), OrderType.LIMIT))
        p = {"order_no": broker_order_id, "serial_no": r.get("serial_no"), "group_id": r.get("group_id"), "source": "N",
             "txn_type": r.get("txn_type"), "exchange": r.get("exchange"), "segment": r.get("segment"), "product": r.get("product"),
             "security_id": r.get("security_id"), "quantity": req.quantity or as_int(r.get("quantity")), "validity": "DAY",
             "order_type": ORDER_TYPE[ot], "price": req.price if req.price is not None else num(r.get("price"))}
        if req.trigger_price is not None:
            p["trigger_price"] = req.trigger_price
        await self._call("POST", "/orders/v1/modify/regular", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        r = await self._raw_order(broker_order_id)
        p = {"order_no": broker_order_id, "serial_no": r.get("serial_no"), "group_id": r.get("group_id"), "source": "N",
             "txn_type": r.get("txn_type"), "exchange": r.get("exchange"), "segment": r.get("segment"), "product": r.get("product"),
             "security_id": r.get("security_id"), "quantity": as_int(r.get("quantity")), "validity": "DAY",
             "order_type": r.get("order_type"), "price": num(r.get("price"))}
        await self._call("POST", "/orders/v1/cancel/regular", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("symbol", "")), token=r.get("security_id"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/orders/v1/user/orders") or []
        return [Order(
            broker_order_id=str(r.get("order_no")), symbol=self._canon(r), side=side_from(r.get("txn_type")),
            quantity=as_int(r.get("quantity")), filled_quantity=as_int(r.get("quantity")) - as_int(r.get("remaining_quantity")),
            price=num(r.get("price")), trigger_price=num(r.get("trigger_price")), average_price=num(r.get("avg_traded_price")),
            order_type=ORDER_TYPE_REV.get(str(r.get("order_type")), OrderType.MARKET),
            product=PRODUCT_REV.get(str(r.get("product")), Product.MIS), status=_paytm_status(r.get("display_status")),
            status_message=r.get("reason_description") or r.get("error_message"), ts=parse_ts(r.get("order_date_time")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=f"{o.broker_order_id}-1", broker_order_id=o.broker_order_id, symbol=o.symbol, side=o.side,
                      quantity=o.filled_quantity, price=o.average_price or 0.0, product=o.product, ts=o.ts)
                for o in await self.get_order_book() if o.filled_quantity]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("GET", "/orders/v1/position") or []
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("net_qty")), average_price=num(r.get("net_avg")),
                         last_price=num(r.get("last_traded_price")), product=PRODUCT_REV.get(str(r.get("product")), Product.MIS),
                         realised_pnl=num(r.get("realised_profit")), broker=self.name) for r in rows]

    async def get_holdings(self) -> list[Holding]:
        data = await self._call("GET", "/holdings/v1/get-user-holdings-data") or {}
        rows = data.get("results", []) if isinstance(data, dict) else data
        return [Holding(symbol=self.from_broker("NSE", str(r.get("nse_symbol") or r.get("bse_symbol") or ""),
                                                token=r.get("nse_security_id")),
                        quantity=as_int(r.get("quantity")), average_price=num(r.get("cost_price")),
                        last_price=num(r.get("last_traded_price")), isin=r.get("isin_code"), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        data = await self._call("GET", "/accounts/v1/funds/summary", params={"config": "true"}) or {}
        s = data.get("funds_summary", data)
        avail, used = num(s.get("available_cash")), num(s.get("utilised_amount"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        data = await self._call("GET", "/accounts/v1/user/details") or {}
        return Profile(user_id=str((data.get("kyc_name") and data.get("user_id")) or data.get("user_id", "")),
                       name=data.get("kyc_name", ""), email=data.get("email"), broker=self.name)
