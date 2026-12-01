"""Nuvama Wealth (API Connect, nc.nuvamawealth.com).

Login: ``www.nuvamawealth.com/api-connect/login?api_key=`` returns ``request_id``; a vendor session
(``POST edelmw-login/login/accounts/loginvendor/{api_key}/`` ``{pwd: api_secret}``) yields a ``SourceToken``, then
``POST accounts/logindata/`` ``{reqId}`` yields the user ``auth`` and equity account id. Requests send ``Authorization``,
``SourceToken``, ``AppIdKey`` (rotated by the server in response headers) and ``Source`` (the API key). Orders are
``trade/placetrade/v1/{account}/`` with Nuvama's field names (trdSym = ISIN for cash, exc, action, ordTyp, prdCode ...).
"""

from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import quote

from broker_gateway.adapters._common import day_end_expiry, parse_ts, product_from, side_from, status_from
from broker_gateway.base import BrokerAuthError, BrokerError, HttpBrokerAdapter, as_int, num
from broker_gateway.masters import MasterRow, MasterSpec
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

EQ = "/edelmw-eq/eq/"
LOGIN = "/edelmw-login/login/"
ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "STOP_LIMIT", OrderType.SL_M: "STOP_MARKET"}
ORDER_TYPE_REV = {"MARKET": OrderType.MARKET, "MKT": OrderType.MARKET, "LIMIT": OrderType.LIMIT, "LMT": OrderType.LIMIT,
                  "STOP_LIMIT": OrderType.SL, "SL": OrderType.SL, "STOP_MARKET": OrderType.SL_M, "SL-M": OrderType.SL_M}


def _nuvama_row(row: MasterRow, rec: dict[str, Any]) -> MasterRow | None:
    if row.instrument_type == "EQ":  # cash rows: ISIN in tradingsymbol, exchange symbol in symbolname
        sym = str(rec.get("symbolname", "")).strip().upper()
        if not sym:
            return None
        row.symbol = f"{row.exchange}:{sym}"
    return row


NUVAMA_SPEC = MasterSpec(
    token=("exchangetoken",), brsymbol=("tradingsymbol",), exchange=("exchange",), underlying=("symbolname",),
    expiry=("expiry",), strike=("strikeprice",), option=("optiontype",), instrument=("assettype",), lot=("lotsize",),
    tick=("ticksize",), name=("description",), post=_nuvama_row,
)


class NuvamaAdapter(HttpBrokerAdapter):
    name = "nuvama"
    display_name = "Nuvama Wealth"
    auth_type = "oauth"
    base_url = "https://nc.nuvamawealth.com"
    docs_url = "https://www.nuvamawealth.com/api-connect"
    rate_limit_per_sec = 9.0
    master_urls = {"instruments.zip": "https://nc.nuvamawealth.com/app/toccontracts/instruments.zip"}
    master_spec = NUVAMA_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="api_secret", label="API secret", secret=True),
        CredentialField(name="app_id_key", label="App ID key", secret=True, required=False,
                        help="Only if Nuvama issued one with your API Connect app"),
    ]
    setup_steps = ("Create an API Connect app at nuvamawealth.com and register the redirect URL shown here.",
                   "Copy the API key and secret, then click Connect and sign in on Nuvama's page.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json", "Source": str(self.credentials.get("api_key", ""))}
        for k, sk in (("Authorization", "access_token"), ("SourceToken", "source_token"), ("AppIdKey", "app_id_key")):
            if self.session.get(sk):
                h[k] = str(self.session[sk])
        if "AppIdKey" not in h and self.credentials.get("app_id_key"):
            h["AppIdKey"] = str(self.credentials["app_id_key"])
        return h

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"https://www.nuvamawealth.com/api-connect/login?api_key={quote(self.credentials['api_key'], safe='')}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        req_id = params.get("request_id") or params.get("requestId") or params.get("reqId")
        if not req_id:
            raise BrokerAuthError("Nuvama did not return a request id")
        self.session = {}
        r = await self.http.post(f"{LOGIN}accounts/loginvendor/{self.credentials['api_key']}/", headers=self.headers(),
                                 json={"pwd": self.credentials["api_secret"]})
        body = r.json() if r.content else {}
        source = body.get("msg") if isinstance(body, dict) else None
        if r.status_code != 200 or not source or body.get("error"):
            raise BrokerAuthError(f"Nuvama vendor login failed: {self.error_message(body)}")
        self.session = {"source_token": source, "app_id_key": r.headers.get("AppIdKey") or self.credentials.get("app_id_key")}
        r = await self.http.post(f"{LOGIN}accounts/logindata/", headers=self.headers(), json={"reqId": req_id})
        body = r.json() if r.content else {}
        data = body.get("data") or {}
        lgn = data.get("lgnData") or {}
        acc = (lgn.get("accs") or {}).get("eqAccID") or (lgn.get("accs") or {}).get("coAccID")
        if r.status_code != 200 or not data.get("auth") or not acc:
            raise BrokerAuthError(f"Nuvama login failed: {self.error_message(body)}")
        self.session.update({"access_token": data["auth"], "account_id": acc, "app_id_key": r.headers.get("AppIdKey")
                             or self.session.get("app_id_key"), "user_id": acc, "expires_at": day_end_expiry().isoformat()})
        return self.session

    @property
    def account(self) -> str:
        acc = self.session.get("account_id")
        if not acc:
            raise BrokerAuthError("Not logged in to Nuvama")
        return str(acc)

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and body.get("error"):
            err = body["error"]
            raise BrokerError(f"Nuvama: {err.get('errMsg') if isinstance(err, dict) else err}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        row = self.need(req.symbol)
        return {"trdSym": row.brsymbol, "exc": req.symbol.split(":", 1)[0], "action": req.side.value, "dur": "DAY",
                "ordTyp": ORDER_TYPE[req.order_type], "qty": str(req.quantity), "dscQty": "0", "sym": row.token, "mktPro": "",
                "lmPrc": str(req.price or 0), "trgPrc": str(req.trigger_price or 0), "prdCode": req.product.value, "posSqr": "N",
                "minQty": "0", "ordSrc": "API", "vnCode": "", "rmk": (req.tag or "")[:20], "flQty": "0"}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        d = await self._call("POST", f"{EQ}trade/placetrade/v1/{self.account}/", json=self._payload(req))
        oid = (d or {}).get("oid") or (d or {}).get("ordID") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("Nuvama did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Nuvama modify needs the original order")
        p = self._payload(OrderRequest(symbol=original.symbol, side=original.side, quantity=req.quantity or original.quantity,
                                       order_type=req.order_type or original.order_type, product=original.product,
                                       price=req.price if req.price is not None else original.price,
                                       trigger_price=req.trigger_price if req.trigger_price is not None else original.trigger_price))
        p["nstOID"] = broker_order_id
        await self._call("PUT", f"{EQ}trade/modifytrade/v1/{self.account}/", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("PUT", f"{EQ}trade/canceltrade/v1/{self.account}/", json={"nstOID": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exc", "NSE")), str(r.get("trdSym", "")), token=r.get("sym"))

    async def _rows(self, route: str, key: str) -> list[dict[str, Any]]:
        d = await self._call("GET", f"{EQ}{route.format(userid=self.account)}")
        rows = (d or {}).get(key) if isinstance(d, dict) else d
        return rows if isinstance(rows, list) else []

    async def get_order_book(self) -> list[Order]:
        return [Order(
            broker_order_id=str(r.get("ordID")), symbol=self._canon(r), side=side_from(r.get("trsTyp")),
            quantity=as_int(r.get("totalQty") or r.get("reqQty")), filled_quantity=as_int(r.get("fldQty")),
            price=num(r.get("prc")), trigger_price=num(r.get("trgPrc")), average_price=num(r.get("avgPrc") or r.get("flPrc")),
            order_type=ORDER_TYPE_REV.get(str(r.get("ordTyp", "")).upper(), OrderType.MARKET), product=product_from(r.get("prdCode")),
            status=status_from(r.get("sts")), status_message=r.get("rjRsn"), ts=parse_ts(r.get("ordTim") or r.get("rcvTim")),
        ) for r in await self._rows("order/book/{userid}/v1/", "ord")]

    async def get_trade_book(self) -> list[Trade]:
        return [Trade(broker_trade_id=f"{o.broker_order_id}-1", broker_order_id=o.broker_order_id, symbol=o.symbol, side=o.side,
                      quantity=o.filled_quantity, price=o.average_price or 0.0, product=o.product, ts=o.ts)
                for o in await self.get_order_book() if o.filled_quantity]

    async def get_positions(self) -> list[Position]:
        out = []
        for r in await self._rows("positions/net/{userid}/", "pos"):
            qty = as_int(r.get("ntQty"))
            out.append(Position(symbol=self._canon(r), quantity=qty,
                                average_price=num(r.get("avgByPrc")) if qty >= 0 else num(r.get("avgSlPrc")),
                                last_price=num(r.get("ltp")), product=product_from(r.get("prdCode")),
                                realised_pnl=num(r.get("rlzPL")), unrealised_pnl=num(r.get("urlzPL")), broker=self.name))
        return out

    async def get_holdings(self) -> list[Holding]:
        try:
            rows = await self._rows("holdings/v1/rmsholdings/{userid}/", "rmsHdg")
        except BrokerError:
            return []
        return [Holding(symbol=self._canon(r), quantity=as_int(r.get("totalQty")), average_price=num(r.get("avgPrc")),
                        last_price=num(r.get("ltp")), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", f"{EQ}limits/rmssublimits/{self.account}/") or {}
        avail, used = num(d.get("mrgAvl")), num(d.get("mrgUtd"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.session.get("account_id") or ""), broker=self.name)
