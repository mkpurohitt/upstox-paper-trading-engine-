"""Noren OMS family (Shoonya/Finvasia, Zebu/MYNT, TradeSmart, Flattrade ...).

Requests are ``POST {root}/<Endpoint>`` with a ``text/plain`` body ``jData={json}``. Two auth styles exist:

* OAuth + ``GenAcsTok`` (Shoonya, Zebu, TradeSmart v2): the broker redirects back with ``code``; we post
  ``{code, checksum=sha256(client_id + secret + code)}`` and then send ``Authorization: Bearer <token>``.
* Flattrade: redirect with ``code`` -> ``POST authapi.flattrade.in/trade/apitoken`` with
  ``api_secret=sha256(api_key + code + secret)``; every request appends ``&jKey=<token>`` to the body.

Vocabulary: products C (CNC) / I (MIS) / M (NRML); price types MKT, LMT, SL-LMT, SL-MKT; sides B / S. The symbol
master is ``{host}/{EXCH}_symbols.txt.zip`` (a CSV with Exchange, Token, LotSize, Symbol, TradingSymbol, Expiry,
Instrument, OptionType, StrikePrice, TickSize).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, ClassVar, Literal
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
    Product,
    Profile,
    Side,
    Trade,
)

PRCTYP = {OrderType.MARKET: "MKT", OrderType.LIMIT: "LMT", OrderType.SL: "SL-LMT", OrderType.SL_M: "SL-MKT"}
PRD = {Product.CNC: "C", Product.NRML: "M", Product.MIS: "I"}


def _noren_tick(row: MasterRow, rec: dict[str, Any]) -> MasterRow:
    if row.tick_size >= 1 and row.exchange != "MCX":  # NSE/BSE files quote the tick in paise
        row.tick_size = round(row.tick_size / 100, 4)
    return row


NOREN_SPEC = MasterSpec(
    token=("Token",), brsymbol=("TradingSymbol",), exchange=("Exchange",), underlying=("Symbol",), expiry=("Expiry",),
    strike=("StrikePrice",), option=("OptionType",), instrument=("Instrument",), lot=("LotSize",), tick=("TickSize",),
    series=("Instrument",), post=_noren_tick,
)


def noren_master_urls(host: str, exchanges: tuple[str, ...] = ("NSE", "BSE", "NFO", "BFO", "MCX")) -> dict[str, str]:
    return {e: f"{host}/{e}_symbols.txt.zip" for e in exchanges}


class NorenAdapter(HttpBrokerAdapter):
    family = "Noren OMS"
    auth_type = "oauth"
    rate_limit_per_sec = 9.0
    api_root: ClassVar[str] = "/NorenWClientAPI"
    auth_style: ClassVar[Literal["bearer", "jkey"]] = "bearer"
    oauth_authorize: ClassVar[str] = ""  # full URL of the broker's OAuth login page
    genacstok_url: ClassVar[str] = ""
    master_spec = NOREN_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="user_id", label="Client ID (UID)"),
        CredentialField(name="client_id", label="API / OAuth client ID"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]
    setup_steps = (
        "Create an API app in the broker's developer section and set its redirect URL to the one shown here.",
        "Copy the app's client ID and secret, and your trading client ID (UID).",
        "Click Connect and sign in on the broker's page; the session lasts for the trading day.",
    )

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "text/plain", "Accept": "application/json"}
        if self.auth_style == "bearer" and self.session.get("access_token"):
            h["Authorization"] = f"Bearer {self.session['access_token']}"
        return h

    # ---- auth -----------------------------------------------------------------------
    def login_url(self, state: str, redirect_uri: str) -> str:
        q = urlencode({"client_id": self.credentials["client_id"], "redirect_uri": redirect_uri, "state": state,
                       "response_type": "code"})
        return f"{self.oauth_authorize}?{q}"

    def checksum(self, code: str) -> str:
        return hashlib.sha256(f"{self.credentials['client_id']}{self.credentials['api_secret']}{code}".encode()).hexdigest()

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        code = params.get("code") or params.get("request_token") or ""
        if not code:
            raise BrokerAuthError(f"{self.display_name} did not return an authorisation code")
        body = await self.request("POST", self.genacstok_url or f"{self.api_root}/GenAcsTok",
                                  content=f"jData={json.dumps({'code': code, 'checksum': self.checksum(code)})}")
        tok = body.get("access_token") or body.get("susertoken")
        if body.get("stat") == "Not_Ok" or not tok:
            raise BrokerAuthError(f"{self.display_name} token exchange failed: {body.get('emsg', '')}")
        self.session = {"access_token": tok, "user_id": body.get("uid") or body.get("actid") or self.credentials.get("user_id"),
                        "expires_at": day_end_expiry().isoformat()}
        return self.session

    # ---- transport --------------------------------------------------------------------
    @property
    def uid(self) -> str:
        return str(self.credentials.get("user_id") or self.session.get("user_id") or "")

    async def _call(self, endpoint: str, payload: dict[str, Any]) -> Any:
        tok = self.token()  # not logged in -> BrokerAuthError before anything is sent
        body = f"jData={json.dumps(payload)}"
        if self.auth_style == "jkey":
            body += f"&jKey={tok}"
        res = await self.request("POST", f"{self.api_root}/{endpoint}", content=body)
        if isinstance(res, dict) and res.get("stat") == "Not_Ok":
            emsg = str(res.get("emsg", ""))
            if "no data" in emsg.lower():
                return []
            if "session expired" in emsg.lower() or "invalid session" in emsg.lower():
                raise BrokerAuthError(f"{self.display_name}: {emsg}")
            raise BrokerError(f"{self.display_name}: {emsg}")
        return res

    # ---- orders -------------------------------------------------------------------------
    def to_payload(self, req: OrderRequest) -> dict[str, Any]:
        m = self.symbol_map(req.symbol)
        return {"uid": self.uid, "actid": self.uid, "exch": m["exchange"], "tsym": m["tradingsymbol"], "qty": str(req.quantity),
                "prc": str(req.price or 0), "trgprc": str(req.trigger_price or 0), "dscqty": "0", "prd": PRD[req.product],
                "trantype": "B" if req.side == Side.BUY else "S", "prctyp": PRCTYP[req.order_type], "ret": req.validity,
                "ordersource": "API", "remarks": (req.tag or req.algo_id or "")[:20]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        body = await self._call("PlaceOrder", self.to_payload(req))
        return OrderAck(broker_order_id=str(body["norenordno"]))

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError(f"{self.display_name} modify needs the original order")
        m = self.symbol_map(original.symbol)
        ot = req.order_type or original.order_type
        await self._call("ModifyOrder", {"uid": self.uid, "norenordno": broker_order_id, "exch": m["exchange"],
                                         "tsym": m["tradingsymbol"], "qty": str(req.quantity or original.quantity),
                                         "prctyp": PRCTYP[ot],
                                         "prc": str(req.price if req.price is not None else original.price or 0),
                                         "trgprc": str(req.trigger_price or original.trigger_price or 0), "ret": "DAY"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("CancelOrder", {"uid": self.uid, "norenordno": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _sym(self, r: dict[str, Any]) -> str:
        return self.from_broker(r.get("exch", "NSE"), r.get("tsym", ""), token=r.get("token"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("OrderBook", {"uid": self.uid}) or []
        return [Order(
            broker_order_id=str(r["norenordno"]), symbol=self._sym(r), side=side_from(r.get("trantype")),
            quantity=as_int(r.get("qty")), filled_quantity=as_int(r.get("fillshares")), price=num(r.get("prc")),
            trigger_price=num(r.get("trgprc")), average_price=num(r.get("avgprc")), order_type=order_type_from(r.get("prctyp")),
            product=product_from(r.get("prd")), status=status_from(r.get("status")), status_message=r.get("rejreason"),
            tag=r.get("remarks"), ts=parse_ts(r.get("norentm")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("TradeBook", {"uid": self.uid, "actid": self.uid}) or []
        return [Trade(broker_trade_id=str(r.get("flid")), broker_order_id=str(r.get("norenordno")), symbol=self._sym(r),
                      side=side_from(r.get("trantype")), quantity=as_int(r.get("flqty")), price=num(r.get("flprc")),
                      product=product_from(r.get("prd")), ts=parse_ts(r.get("fltm"))) for r in rows]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("PositionBook", {"uid": self.uid, "actid": self.uid}) or []
        return [Position(symbol=self._sym(r), product=product_from(r.get("prd")), quantity=as_int(r.get("netqty")),
                         average_price=num(r.get("netavgprc")), last_price=num(r.get("lp")), realised_pnl=num(r.get("rpnl")),
                         unrealised_pnl=num(r.get("urmtom")), broker=self.name) for r in rows]

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("Holdings", {"uid": self.uid, "actid": self.uid, "prd": "C"}) or []
        out = []
        for r in rows:
            ts = next((t for t in r.get("exch_tsym") or [] if t.get("exch") == "NSE"), None) or (r.get("exch_tsym") or [{}])[0]
            qty = as_int(r.get("holdqty")) + as_int(r.get("btstqty")) + as_int(r.get("npoadqty"))
            out.append(Holding(symbol=self.from_broker(ts.get("exch", "NSE"), ts.get("tsym", ""), token=ts.get("token")),
                               quantity=qty, average_price=num(r.get("upldprc")), isin=ts.get("isin"), broker=self.name))
        return out

    async def get_funds(self) -> Funds:
        b = await self._call("Limits", {"uid": self.uid, "actid": self.uid}) or {}
        cash = num(b.get("cash")) + num(b.get("payin")) + num(b.get("brkcollamt"))
        used = num(b.get("marginused"))
        return Funds(available=cash - used, used=used, total=cash)

    async def get_profile(self) -> Profile:
        b = await self._call("UserDetails", {"uid": self.uid}) or {}
        return Profile(user_id=self.uid, name=b.get("uname", ""), email=b.get("email"), broker=self.name,
                       exchanges=b.get("exarr", []))


class ShoonyaAdapter(NorenAdapter):
    name = "shoonya"
    display_name = "Shoonya (Finvasia)"
    base_url = "https://api.shoonya.com"
    docs_url = "https://shoonya.com/api-documentation"
    oauth_authorize = "https://api.shoonya.com/OAuthlogin/authorize/oauth"
    master_urls = noren_master_urls("https://api.shoonya.com")


class ZebuAdapter(NorenAdapter):
    name = "zebu"
    display_name = "Zebu (MYNT)"
    base_url = "https://go.mynt.in"
    docs_url = "https://zebuetrade.com/apidocs"
    oauth_authorize = "https://go.mynt.in/OAuthlogin/authorize/oauth"
    master_urls = noren_master_urls("https://go.mynt.in")


class TradeSmartAdapter(NorenAdapter):
    name = "tradesmart"
    display_name = "TradeSmart"
    base_url = "https://v2api.tradesmartonline.in"
    docs_url = "https://v2api.tradesmartonline.in"
    api_root = "/NorenWClientAPIv2"
    oauth_authorize = "https://v2api.tradesmartonline.in/OAuthlogin/authorize/oauth"
    master_urls = noren_master_urls("https://v2api.tradesmartonline.in")


class FlattradeAdapter(NorenAdapter):
    name = "flattrade"
    display_name = "Flattrade"
    base_url = "https://piconnect.flattrade.in"
    docs_url = "https://pi.flattrade.in/docs"
    api_root = "/PiConnectAPI"
    auth_style = "jkey"
    master_urls = noren_master_urls("https://api.shoonya.com")  # same exchange tokens / Noren trading symbols
    credential_fields: ClassVar = [
        CredentialField(name="user_id", label="Client ID"),
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]

    def login_url(self, state: str, redirect_uri: str) -> str:
        return f"https://auth.flattrade.in/?app_key={quote(self.credentials['api_key'], safe='')}"

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        code = params.get("code") or ""
        if not code:
            raise BrokerAuthError("Flattrade did not return a request code")
        key, secret = self.credentials["api_key"], self.credentials["api_secret"]
        digest = hashlib.sha256(f"{key}{code}{secret}".encode()).hexdigest()
        body = await self.request("POST", "https://authapi.flattrade.in/trade/apitoken",
                                  json={"api_key": key, "request_code": code, "api_secret": digest},
                                  headers={"Content-Type": "application/json"})
        if body.get("stat") != "Ok" or not body.get("token"):
            raise BrokerAuthError(f"Flattrade token exchange failed: {body.get('emsg', '')}")
        self.session = {"access_token": body["token"], "user_id": body.get("client") or params.get("client")
                        or self.credentials.get("user_id"), "expires_at": day_end_expiry().isoformat()}
        return self.session


class GenericNorenAdapter(NorenAdapter):
    """Any other Noren-based broker (Gopocket, Goodwill ...): the user supplies the API host and OAuth page."""

    name = "noren"
    display_name = "Other Noren broker"
    docs_url = "https://github.com/Shoonya-Dev/ShoonyaApi-py"
    credential_fields: ClassVar = [
        CredentialField(name="host", label="API host", help="e.g. https://api.yourbroker.com (ask your broker)"),
        CredentialField(name="api_root", label="API path", required=False, help="default /NorenWClientAPI"),
        *NorenAdapter.credential_fields,
    ]

    @property
    def base_url(self) -> str:  # type: ignore[override]
        host = str(self.credentials.get("host") or "").rstrip("/")
        if not host.startswith("https://"):
            raise BrokerError("Enter the broker's Noren API host, starting with https://")
        return host

    @property
    def api_root(self) -> str:  # type: ignore[override]
        return str(self.credentials.get("api_root") or "/NorenWClientAPI")

    @property
    def oauth_authorize(self) -> str:  # type: ignore[override]
        return f"{self.base_url}/OAuthlogin/authorize/oauth"

    @property
    def master_urls(self) -> dict[str, str]:  # type: ignore[override]
        return noren_master_urls(self.base_url)
