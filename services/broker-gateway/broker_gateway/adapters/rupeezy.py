"""Rupeezy (Vortex API v2, vortex-api.rupeezy.in).

Login: ``flow.rupeezy.in?applicationId=`` -> ``auth`` -> ``POST /user/session`` ``{token, applicationId,
checksum: sha256(applicationId + auth + api_key)}`` with ``x-api-key``. Requests send ``Authorization: Bearer`` plus
``x-api-key``. Orders address instruments by ``exchange`` (NSE_EQ, NSE_FO, BSE_EQ, MCX_FO ...) + numeric ``token``;
varieties RL (limit), RL-MKT, SL, SL-MKT; MCX quantities are sent in lots.
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar
from urllib.parse import quote

from broker_gateway.adapters._common import day_end_expiry, parse_ts, product_from, side_from, status_from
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

VARIETY = {OrderType.MARKET: "RL-MKT", OrderType.LIMIT: "RL", OrderType.SL: "SL", OrderType.SL_M: "SL-MKT"}
VARIETY_REV = {v: k for k, v in VARIETY.items()}
PRODUCT = {Product.CNC: "DELIVERY", Product.NRML: "DELIVERY", Product.MIS: "INTRADAY"}
RUPEEZY_SPEC = MasterSpec(
    token=("token",), brsymbol=("symbol",), exchange=("exchange",), underlying=("symbol",), expiry=("expiry_date",),
    strike=("strike_price",), option=("option_type",), instrument=("instrument_name",), lot=("lot_size",), tick=("tick",),
    name=("security_desc",),
    exchange_map={"NSE_EQ": "NSE", "BSE_EQ": "BSE", "NSE_FO": "NFO", "BSE_FO": "BFO", "MCX_FO": "MCX", "NSE_CUR": "CDS"},
)


class RupeezyAdapter(HttpBrokerAdapter):
    name = "rupeezy"
    display_name = "Rupeezy (Vortex)"
    auth_type = "oauth"
    base_url = "https://vortex-api.rupeezy.in"
    docs_url = "https://vortex.rupeezy.in/docs/"
    rate_limit_per_sec = 9.0
    api: ClassVar[str] = "/v2"
    master_urls = {"master.csv": "https://static.rupeezy.in/master.csv"}
    master_spec = RUPEEZY_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="application_id", label="Application ID"),
        CredentialField(name="api_key", label="API key", secret=True),
    ]
    setup_steps = ("Create an application on Rupeezy's Vortex developer portal and set its callback URL to the one shown here.",
                   "Copy the application ID and API key, then click Connect.")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "x-api-key": str(self.credentials.get("api_key", ""))}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"https://flow.rupeezy.in?applicationId={quote(self.credentials['application_id'], safe='')}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        auth = params.get("auth") or params.get("code")
        if not auth:
            raise BrokerAuthError("Rupeezy did not return an auth code")
        app_id, key = self.credentials["application_id"], self.credentials["api_key"]
        body = await self.request("POST", f"{self.api}/user/session", json={
            "token": auth, "applicationId": app_id, "checksum": hashlib.sha256(f"{app_id}{auth}{key}".encode()).hexdigest()})
        tok = (body.get("data") or {}).get("access_token")
        if not tok:
            raise BrokerAuthError(f"Rupeezy session failed: {self.error_message(body)}")
        self.session = {"access_token": tok, "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.api}{path}", **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() == "error":
            raise BrokerError(f"Rupeezy: {self.error_message(body)}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _qty(self, symbol: str, qty: int, lot: int) -> int:
        if symbol.startswith("MCX:") and lot > 1:
            if qty % lot:
                raise BrokerError(f"MCX quantity {qty} is not a whole number of lots ({lot})")
            return qty // lot
        return qty

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        return {"exchange": row.brexchange, "token": int(row.token), "transaction_type": req.side.value,
                "product": PRODUCT[req.product], "variety": VARIETY[req.order_type],
                "quantity": self._qty(req.symbol, req.quantity, row.lot_size),
                "price": 0.0 if req.order_type in (OrderType.MARKET, OrderType.SL_M) else float(req.price or 0),
                "trigger_price": float(req.trigger_price or 0) if req.order_type in (OrderType.SL, OrderType.SL_M) else 0.0,
                "disclosed_quantity": 0, "validity": "DAY", "is_amo": False, "order_identifier": (req.tag or "algodesk")[:50]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        d = await self._call("POST", "/trading/orders/regular", json=self._payload(req))
        oid = (d or {}).get("orderId") or (d or {}).get("order_id") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("Rupeezy did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Rupeezy modify needs the original order")
        row = self.need(original.symbol)
        ot = req.order_type or original.order_type
        await self._call("PUT", f"/trading/orders/regular/{broker_order_id}", json={
            "variety": VARIETY[ot], "quantity": self._qty(original.symbol, req.quantity or original.quantity, row.lot_size),
            "traded_quantity": original.filled_quantity, "price": float(req.price if req.price is not None else original.price or 0),
            "trigger_price": float(req.trigger_price if req.trigger_price is not None else original.trigger_price or 0),
            "disclosed_quantity": 0, "validity": "DAY"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/trading/orders/regular/{broker_order_id}")
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE_EQ")), str(r.get("symbol") or r.get("trading_symbol") or ""),
                                token=r.get("token"))

    def _units(self, r: dict[str, Any], key: str) -> int:
        qty = as_int(r.get(key))
        if str(r.get("exchange", "")).upper().startswith("MCX"):
            qty *= max(1, as_int(r.get("lot_size")) or 1)
        return qty

    async def get_order_book(self) -> list[Order]:
        d = await self._call("GET", "/trading/orders", params={"limit": 200, "offset": 1})
        rows = d.get("orders", d) if isinstance(d, dict) else d
        return [Order(
            broker_order_id=str(r.get("order_id")), symbol=self._canon(r), side=side_from(r.get("transaction_type")),
            quantity=self._units(r, "quantity"), filled_quantity=self._units(r, "traded_quantity"), price=num(r.get("price")),
            trigger_price=num(r.get("trigger_price")), average_price=num(r.get("traded_price") or r.get("average_price")),
            order_type=VARIETY_REV.get(str(r.get("variety")), OrderType.MARKET), product=product_from(r.get("product")),
            status=status_from(r.get("status")), status_message=r.get("error_reason"), ts=parse_ts(r.get("order_created_at")),
        ) for r in rows or []]

    async def get_trade_book(self) -> list[Trade]:
        d = await self._call("GET", "/trading/trades")
        rows = d.get("trades", d) if isinstance(d, dict) else d
        return [Trade(broker_trade_id=str(r.get("trade_no") or f"{r.get('order_id')}-{i}"), broker_order_id=str(r.get("order_id")),
                      symbol=self._canon(r), side=side_from(r.get("transaction_type")), quantity=self._units(r, "quantity"),
                      price=num(r.get("trade_price")), product=product_from(r.get("product")), ts=parse_ts(r.get("trade_time")))
                for i, r in enumerate(rows or [])]

    async def get_positions(self) -> list[Position]:
        d = await self._call("GET", "/trading/portfolio/positions")
        rows = (d.get("net") if isinstance(d, dict) else d) or []
        return [Position(symbol=self._canon(r), quantity=self._units(r, "quantity"), average_price=num(r.get("average_price")),
                         last_price=num(r.get("ltp")), product=product_from(r.get("product")),
                         realised_pnl=num(r.get("realised_pnl")), unrealised_pnl=num(r.get("unrealised_pnl")), broker=self.name)
                for r in rows]

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("GET", "/trading/portfolio/holdings") or []
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("total_free") or r.get("quantity")),
                        average_price=num(r.get("average_price")), isin=r.get("isin"), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/user/funds") or {}
        nse = d.get("nse") or d.get("exchange_combined") or {}
        avail, used = num(nse.get("net_available") or nse.get("available")), num(nse.get("utilized") or nse.get("used"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id="", broker=self.name)
