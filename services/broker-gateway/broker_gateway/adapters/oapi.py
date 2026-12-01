"""Brokers on a shared retail OMS API (Pocketful, HDFC Sky, HDFC Securities).

Same order body everywhere - ``{exchange, instrument_token, client_id, order_type, order_side, product, quantity, price,
trigger_price, disclosed_quantity, validity, device, execution_type, amo, user_order_id}`` - and the same book fields
(``oms_order_id``, ``order_status``, ``trading_symbol`` ...). What differs is the host, the route prefix
(``/api/v1`` vs ``/oapi/v1``), how the session is issued (OAuth 2 code grant vs request-token exchange) and the
instrument dump. The client id is taken from the access token's JWT ``sub`` claim (or the trading-info call).
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any, ClassVar
from urllib.parse import quote, urlencode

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
    Profile,
    Trade,
)

ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "SL", OrderType.SL_M: "SL-M"}


def _compact_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, seg = str(rec.get("exchange", "")).upper(), str(rec.get("segment", "")).upper()
    if ex in ("NFO", "BFO", "MCX", "CDS"):
        return ex
    if "INDEX" in seg or seg in ("IDX", "INDICES"):
        return {"NSE": "NSE_INDEX", "BSE": "BSE_INDEX"}.get(ex)
    if ex in ("NSE", "BSE") and (vals.get("expiry") or seg in ("FO", "FNO", "OPT", "FUT", "NFO", "BFO")):
        return {"NSE": "NFO", "BSE": "BFO"}[ex]
    return ex if ex in ("NSE", "BSE") else None


COMPACT_SPEC = MasterSpec(
    token=("exchange_token",), brsymbol=("trading_symbol",), exchange=("exchange",), underlying=("symbol", "underlying"),
    expiry=("expiry",), strike=("strike",), option=("option_type",), instrument=("instrument_type", "segment"),
    lot=("lot_size",), tick=("tick_size",), name=("company_name",), exchange_fn=_compact_exchange,
    underlying_fn=lambda rec, v: str(rec.get("symbol") or rec.get("underlying") or str(rec.get("trading_symbol", "")).split(" ")[0]),
)
SECURITY_MASTER_SPEC = MasterSpec(
    token=("security_id", "exch_security_id"), brsymbol=("symbol_name", "symbol"), exchange=("exchange",),
    underlying=("underlying_symbol", "symbol_name"), expiry=("expiry_date",), strike=("strike_price",), option=("option_type",),
    instrument=("instrument_segment",), lot=("lot_size",), tick=("tick_size",), name=("company_name",),
)


def jwt_sub(token: str) -> str:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        claims = json.loads(base64.urlsafe_b64decode(part))
        return str(claims.get("sub") or claims.get("client_id") or "")
    except Exception:
        return ""


class OmsApiAdapter(HttpBrokerAdapter):
    family = "Retail OMS API"
    auth_type = "oauth"
    rate_limit_per_sec = 9.0
    prefix: ClassVar[str] = "/api/v1"
    place_path: ClassVar[str] = "/orders"
    master_spec = COMPACT_SPEC
    requires_master = True
    bearer: ClassVar[bool] = True
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key / client id"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "AlgoDesk/1.0"}
        tok = self.session.get("access_token")
        if tok:
            h["Authorization"] = f"Bearer {tok}" if self.bearer else str(tok)
        return h

    @property
    def client_id(self) -> str:
        cid = self.session.get("client_id") or jwt_sub(str(self.session.get("access_token") or ""))
        if not cid:
            raise BrokerAuthError(f"{self.display_name}: client id unknown - log in again")
        return str(cid)

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.prefix}{path}", **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() in ("error", "failed", "failure"):
            raise BrokerError(f"{self.display_name}: {self.error_message(body)}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _body(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        return {"exchange": req.symbol.split(":", 1)[0], "instrument_token": str(row.token), "client_id": self.client_id,
                "order_type": ORDER_TYPE[req.order_type], "order_side": req.side.value, "product": req.product.value,
                "quantity": req.quantity, "price": float(req.price or 0), "trigger_price": float(req.trigger_price or 0),
                "disclosed_quantity": 0, "validity": "DAY", "device": "WEB", "execution_type": "REGULAR", "amo": False,
                "user_order_id": int(time.time() * 1000) % 2_000_000_000}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        d = await self._call("POST", self.place_path, json=self._body(req))
        oid = (d or {}).get("oms_order_id") or (d or {}).get("order_id") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError(f"{self.display_name} did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError(f"{self.display_name} modify needs the original order")
        body = self._body(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        body["oms_order_id"] = broker_order_id
        await self._call("PUT", self.place_path, json=body)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"{self.place_path}/{quote(broker_order_id, safe='')}",
                         params={"client_id": self.client_id, "execution_type": "REGULAR"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("trading_symbol") or r.get("symbol") or ""),
                                token=r.get("instrument_token") or r.get("security_id"))

    async def _list(self, path: str, key: str | None = None, **params: Any) -> list[dict[str, Any]]:
        d = await self._call("GET", path, params={"client_id": self.client_id, **params})
        rows = d.get(key) if (key and isinstance(d, dict)) else d
        return rows if isinstance(rows, list) else []

    async def get_order_book(self) -> list[Order]:
        rows = await self._list("/orders", "orders", type="completed") + await self._list("/orders", "orders", type="pending")
        seen: dict[str, Order] = {}
        for r in rows:
            o = Order(broker_order_id=str(r.get("oms_order_id") or r.get("order_id")), symbol=self._canon(r),
                      side=side_from(r.get("order_side")), quantity=as_int(r.get("quantity")),
                      filled_quantity=as_int(r.get("filled_quantity") or r.get("trade_quantity")), price=num(r.get("price")),
                      trigger_price=num(r.get("trigger_price")),
                      average_price=num(r.get("average_trade_price") or r.get("average_price")),
                      order_type=order_type_from(r.get("order_type")), product=product_from(r.get("product")),
                      status=status_from(r.get("order_status")), status_message=r.get("rejection_reason") or r.get("reason"),
                      ts=parse_ts(r.get("order_entry_time") or r.get("exchange_time")))
            seen[o.broker_order_id] = o
        return list(seen.values())

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=str(r.get("trade_id") or f"{r.get('oms_order_id')}-{i}"),
                      broker_order_id=str(r.get("oms_order_id") or r.get("order_id")), symbol=self._canon(r),
                      side=side_from(r.get("order_side")), quantity=as_int(r.get("filled_quantity") or r.get("trade_quantity")),
                      price=num(r.get("trade_price") or r.get("average_trade_price")), product=product_from(r.get("product")),
                      ts=parse_ts(r.get("trade_time") or r.get("exchange_time"))) for i, r in enumerate(await self._list("/trades", "trades"))]

    async def get_positions(self) -> list[Position]:
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("net_quantity") or r.get("net_qty")),
                         average_price=num(r.get("average_price") or r.get("average_buy_price")), last_price=num(r.get("ltp")),
                         product=product_from(r.get("product")), realised_pnl=num(r.get("realised_pnl") or r.get("realized_pnl")),
                         unrealised_pnl=num(r.get("unrealised_pnl") or r.get("unrealized_pnl")), broker=self.name)
                for r in await self._list("/positions", "positions", type="live")]

    async def get_holdings(self) -> list[Holding]:
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("quantity")), average_price=num(r.get("buy_avg") or r.get("average_price")),
                        last_price=num(r.get("ltp")), isin=r.get("isin"), broker=self.name)
                for r in await self._list("/holdings", "holdings")]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/funds/view", params={"client_id": self.client_id, "type": "all"})
        vals = {}
        for row in (d or {}).get("values", []) if isinstance(d, dict) else []:
            if isinstance(row, list) and len(row) >= 2:
                vals[str(row[0]).lower()] = num(row[1])
        avail = vals.get("available margin", vals.get("available cash", 0.0))
        used = vals.get("margin used", vals.get("used margin", 0.0))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id=self.client_id, broker=self.name)


class PocketfulAdapter(OmsApiAdapter):
    name = "pocketful"
    display_name = "Pocketful"
    base_url = "https://algo.pocketful.in"
    docs_url = "https://api.pocketful.in/docs/"
    master_urls = {"contracts": "https://media.pocketful.in/contracts_dump/latest/contracts_dump.csv"}
    setup_steps = ("Create an app on the Pocketful API portal and add the redirect URL shown here as a custom redirect URL.",
                   "Copy the client id and secret, then click Connect.")

    def login_url(self, state: str, redirect_uri: str) -> str:
        q = urlencode({"client_id": self.credentials["api_key"], "redirect_uri": redirect_uri, "response_type": "code",
                       "scope": "orders holdings", "state": state})
        return f"{self.base_url}/oauth2/auth?{q}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        if params.get("error"):
            raise BrokerAuthError(f"Pocketful refused the login: {params.get('error_description') or params['error']}")
        basic = base64.b64encode(f"{self.credentials['api_key']}:{self.credentials['api_secret']}".encode()).decode()
        r = await self.http.post("/oauth2/token", content=urlencode({"grant_type": "authorization_code", "code": params.get("code", ""),
                                                                      "redirect_uri": redirect_uri}),
                                 headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"})
        body = r.json() if r.content else {}
        if not body.get("access_token"):
            raise BrokerAuthError(f"Pocketful token exchange failed: {body.get('error_description') or body.get('error') or r.status_code}")
        self.session = {"access_token": body["access_token"], "expires_at": day_end_expiry().isoformat()}
        try:
            info = await self._call("GET", "/user/trading_info")
            self.session["client_id"] = (info or {}).get("client_id") or jwt_sub(body["access_token"])
        except BrokerError:
            self.session["client_id"] = jwt_sub(body["access_token"])
        return self.session


class _HdfcAdapter(OmsApiAdapter):
    prefix = "/oapi/v1"
    place_path = "/orders/regular"
    bearer = False

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"{self.base_url}/oapi/v1/login?api_key={quote(self.credentials['api_key'], safe='')}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        tok = params.get("request_token") or params.get("requestToken") or params.get("request-token") or params.get("code")
        if not tok:
            raise BrokerAuthError(f"{self.display_name} did not return a request token")
        body = await self.request("POST", "/oapi/v1/access-token", params={"api_key": self.credentials["api_key"], "request_token": tok},
                                  json={"apiSecret": self.credentials["api_secret"]})
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        access = body.get("accessToken") or body.get("access_token") or data.get("accessToken") or data.get("access_token")
        if not access:
            raise BrokerAuthError(f"{self.display_name} token exchange failed: {self.error_message(body)}")
        self.session = {"access_token": access, "client_id": jwt_sub(access), "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", f"/orders/{quote(broker_order_id, safe='')}", params={"client_id": self.client_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError(f"{self.display_name} modify needs the original order")
        body = self._body(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        await self._call("PUT", f"/orders/regular/{quote(broker_order_id, safe='')}", json=body)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)


class HdfcSkyAdapter(_HdfcAdapter):
    name = "hdfcsky"
    display_name = "HDFC Sky"
    base_url = "https://developer.hdfcsky.com"
    docs_url = "https://developer.hdfcsky.com/"
    master_urls = {"contracts": "https://hdfcsky.com/api/v1/contract/Compact?info=download"}
    setup_steps = ("Create an app at developer.hdfcsky.com and register the redirect URL shown here.",
                   "Copy the API key and secret, then click Connect.")


class HdfcSecuritiesAdapter(_HdfcAdapter):
    name = "hdfcsecurities"
    display_name = "HDFC Securities"
    base_url = "https://developer.hdfcsec.com"
    docs_url = "https://developer.hdfcsec.com/"
    master_spec = SECURITY_MASTER_SPEC
    setup_steps = ("Create an app at developer.hdfcsec.com and register the redirect URL shown here.",
                   "Copy the API key and secret, then click Connect.")

    async def download_master(self) -> dict[str, bytes]:
        r = await self.http.get("/oapi/v1/security-master", headers=self.headers())
        if r.status_code >= 400:
            raise BrokerError(f"HDFC Securities security master: HTTP {r.status_code}")
        return {"security-master": r.content}
