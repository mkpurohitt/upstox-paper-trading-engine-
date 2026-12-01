"""Tradejini CubePlus API (api.tradejini.com/v2).

Auth: either OAuth (``/api-gw/oauth/authorize`` -> ``code`` -> ``POST /api-gw/oauth/token``) or the individual
token (``POST /api-gw/oauth/individual-token-v2`` with ``Bearer <api_key>`` and the login password + TOTP). Every call
sends ``Authorization: Bearer <api_key>:<access_token>``; order calls are form-encoded. Instruments are addressed by a
scrip id (``symId``) from the symbol store, whose ``idFormat`` names the parts of each id
(e.g. ``instrument_symbol_expiry_strike_optType_exchange``).
"""

from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import urlencode

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from
from broker_gateway.adapters._totp import resolve_totp
from broker_gateway.base import BrokerAuthError, BrokerError, HttpBrokerAdapter, as_int, num
from broker_gateway.masters import MasterRow, MasterSpec, build_rows, records_from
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

ORDER_TYPE = {OrderType.MARKET: "market", OrderType.LIMIT: "limit", OrderType.SL: "stoplimit", OrderType.SL_M: "stopmarket"}
ORDER_TYPE_REV = {v: k for k, v in ORDER_TYPE.items()}
PRODUCT = {Product.CNC: "delivery", Product.NRML: "normal", Product.MIS: "intraday"}
PRODUCT_REV = {"delivery": Product.CNC, "normal": Product.NRML, "margin": Product.NRML, "intraday": Product.MIS}
STATUS = {"completed": OrderStatus.COMPLETE, "traded": OrderStatus.COMPLETE, "filled": OrderStatus.COMPLETE,
          "complete": OrderStatus.COMPLETE, "open": OrderStatus.OPEN, "pending": OrderStatus.OPEN,
          "trigger pending": OrderStatus.TRIGGER_PENDING, "rejected": OrderStatus.REJECTED,
          "cancelled": OrderStatus.CANCELLED, "canceled": OrderStatus.CANCELLED}

TRADEJINI_SPEC = MasterSpec(
    token=("excToken", "token"), brsymbol=("id",), exchange=("exchange",), underlying=("symbol",), expiry=("expiry",),
    strike=("strike",), option=("optType",), instrument=("instrument",), lot=("lot", "lotSize"), tick=("tick", "tickSize"),
    name=("dispName",), series=("series",),
)


def scrip_records(text_or_rows: Any, id_format: str) -> list[dict[str, Any]]:
    rows = records_from("store", text_or_rows.encode() if isinstance(text_or_rows, str) else text_or_rows) \
        if isinstance(text_or_rows, (str, bytes)) else list(text_or_rows)
    names = [n for n in str(id_format or "").split("_") if n]
    out = []
    for r in rows:
        parts = str(r.get("id", "")).split("_")
        if names and len(parts) >= len(names):
            for n, v in zip(names, parts, strict=False):
                r.setdefault(n, v)
        out.append(r)
    return out


class TradejiniAdapter(HttpBrokerAdapter):
    name = "tradejini"
    display_name = "Tradejini"
    auth_type = "totp"
    base_url = "https://api.tradejini.com"
    docs_url = "https://api.tradejini.com/api-doc/"
    rate_limit_per_sec = 9.0
    api: ClassVar[str] = "/v2"
    master_spec = TRADEJINI_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="password", label="Login password", secret=True),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
    ]
    setup_steps = ("Create an API key in Tradejini's CubePlus developer portal (individual app).",
                   "Enter the API key and your login password; log in each day with your TOTP.")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json"}
        if self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.credentials['api_key']}:{self.session['access_token']}"
        return h

    def login_url(self, state: str, redirect_uri: str) -> str | None:
        if not self.credentials.get("api_secret"):
            return None
        q = urlencode({"client_id": self.credentials["api_key"], "redirect_uri": redirect_uri, "response_type": "code",
                       "scope": "general", "state": state})
        return f"{self.base_url}{self.api}/api-gw/oauth/authorize?{q}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        body = await self.request("POST", f"{self.api}/api-gw/oauth/token", data={
            "code": params.get("code", ""), "client_id": self.credentials["api_key"],
            "client_secret": self.credentials.get("api_secret", ""), "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"})
        return self._set(body)

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        self.session = {}
        body = await self.request("POST", f"{self.api}/api-gw/oauth/individual-token-v2",
                                  data={"password": self.credentials["password"], "twoFa": resolve_totp(self.credentials, inputs),
                                        "twoFaTyp": "totp"},
                                  headers={"Authorization": f"Bearer {self.credentials['api_key']}",
                                           "Content-Type": "application/x-www-form-urlencoded"})
        return self._set(body)

    def _set(self, body: dict[str, Any]) -> dict[str, Any]:
        tok = body.get("access_token")
        if not tok:
            raise BrokerAuthError(f"Tradejini login failed: {body.get('msg') or self.error_message(body)}")
        self.session = {"access_token": tok, "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.api}{path}", **kw)
        if isinstance(body, dict) and str(body.get("s", "")).lower() == "error":
            raise BrokerError(f"Tradejini: {body.get('msg') or self.error_message(body)}")
        return body.get("d", body) if isinstance(body, dict) else body

    # ---- master: symbol store groups ------------------------------------------------------
    async def download_master(self) -> dict[str, bytes]:
        import json

        groups = await self._call("GET", "/api/mkt-data/scrips/symbol-store")
        groups = groups.get("groups", groups) if isinstance(groups, dict) else groups
        out: dict[str, bytes] = {}
        for g in groups or []:
            name = g.get("name") if isinstance(g, dict) else str(g)
            if not name or name.lower() == "index":
                continue
            data = await self._call("GET", f"/api/mkt-data/scrips/symbol-store/{name}")
            out[name] = json.dumps({"idFormat": (g or {}).get("idFormat", "") if isinstance(g, dict) else "",
                                    "rows": data}).encode()
        return out

    def parse_master(self, files: dict[str, bytes]) -> list[MasterRow]:
        import json

        rows: list[MasterRow] = []
        for data in files.values():
            obj = json.loads(data)
            payload = obj.get("rows")
            recs = scrip_records(payload if isinstance(payload, (str, list)) else [], obj.get("idFormat", ""))
            rows += build_rows(TRADEJINI_SPEC, recs)
        return rows

    # ---- orders ------------------------------------------------------------------------
    def _form(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        return {"symId": row.brsymbol, "qty": str(req.quantity), "side": req.side.value.lower(), "type": ORDER_TYPE[req.order_type],
                "product": PRODUCT[req.product], "limitPrice": str(req.price or 0), "trigPrice": str(req.trigger_price or 0),
                "validity": "day", "discQty": "0", "remarks": (req.tag or "")[:10]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        d = await self._call("POST", "/api/oms/place-order", data=self._form(req))
        oid = (d or {}).get("orderId") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("Tradejini did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Tradejini modify needs the original order")
        row = self.need(original.symbol)
        ot = req.order_type or original.order_type
        await self._call("PUT", "/api/oms/modify-order", data={
            "symId": row.brsymbol, "orderId": broker_order_id, "qty": str(req.quantity or original.quantity), "type": ORDER_TYPE[ot],
            "limitPrice": str(req.price if req.price is not None else original.price or 0),
            "trigPrice": str(req.trigger_price if req.trigger_price is not None else original.trigger_price or 0),
            "validity": "day", "side": original.side.value.lower()})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", "/api/oms/cancel-order", params={"orderId": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        sym: dict[str, Any] = r["sym"] if isinstance(r.get("sym"), dict) else {}
        sid = r.get("symId") or sym.get("id")
        return self.from_broker(str(sym.get("exch") or r.get("exchange") or ""), str(sid or r.get("tradingsymbol") or ""),
                                token=sym.get("excToken"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/api/oms/orders", params={"symDetails": "true"}) or []
        return [Order(
            broker_order_id=str(r.get("orderId") or r.get("order_id")), symbol=self._canon(r), side=side_from(r.get("side")),
            quantity=as_int(r.get("qty") or r.get("quantity")), filled_quantity=as_int(r.get("fillQty")),
            price=num(r.get("limitPrice") or r.get("limit_price")), trigger_price=num(r.get("trigPrice") or r.get("trigger_price")),
            average_price=num(r.get("avgPrice")), order_type=ORDER_TYPE_REV.get(str(r.get("type", "")).lower(), OrderType.MARKET),
            product=PRODUCT_REV.get(str(r.get("product", "")).lower(), Product.MIS),
            status=STATUS.get(str(r.get("status", "")).lower(), OrderStatus.OPEN), status_message=r.get("reason"),
            ts=parse_ts(r.get("orderTime") or r.get("order_time")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("GET", "/api/oms/trades", params={"symDetails": "true"}) or []
        return [Trade(broker_trade_id=str(r.get("tradeId") or f"{r.get('orderId')}-{i}"), broker_order_id=str(r.get("orderId")),
                      symbol=self._canon(r), side=side_from(r.get("side")), quantity=as_int(r.get("fillQty")),
                      price=num(r.get("fillPrice") or r.get("avgPrice")),
                      product=PRODUCT_REV.get(str(r.get("product", "")).lower(), Product.MIS), ts=parse_ts(r.get("fillTime")))
                for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("GET", "/api/oms/positions", params={"symDetails": "true"}) or []
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("netQty")), average_price=num(r.get("netAvgPrice") or r.get("avgPrice")),
                         last_price=num(r.get("ltp")), product=PRODUCT_REV.get(str(r.get("product", "")).lower(), Product.MIS),
                         realised_pnl=num(r.get("realizedPnl")), unrealised_pnl=num(r.get("unrealizedPnl")), broker=self.name)
                for r in rows]

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("GET", "/api/oms/holdings", params={"symDetails": "true"}) or []
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("qty") or r.get("saleableQty")),
                        average_price=num(r.get("avgPrice")), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/api/oms/limits") or {}
        avail, used = num(d.get("availMargin")), num(d.get("marginUsed"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id="", broker=self.name)
