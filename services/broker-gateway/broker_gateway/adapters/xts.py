"""Symphony Fintech XTS family (IIFL Securities, 5paisa XTS, IBulls, Wisdom Capital, Compositedge, Jainam, RMoney ...).

One protocol, many hosts. Interactive API under ``{host}/interactive``:

* login     ``POST /user/session`` ``{appKey, secretKey, source: "WebAPI"}`` -> ``result.token``
            (third-party brokers first send the user to ``/interactive/thirdparty?appKey=&returnURL=``; the broker posts a
            ``session`` JSON back, whose ``accessToken`` is exchanged on the same endpoint, or which already is the token)
* orders    ``POST|PUT /orders``, ``DELETE /orders?appOrderID=``, ``GET /orders``, ``GET /orders/trades``
* portfolio ``GET /portfolio/positions?dayOrNet=NetWise``, ``GET /portfolio/holdings``, ``GET /user/balance``
* master    ``POST {host}{md}/instruments/master`` ``{exchangeSegmentList}`` -> pipe-separated text (no auth)

Requests carry the session token in a bare ``authorization`` header.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar, Literal
from urllib.parse import quote

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from, status_from
from broker_gateway.base import AuthType, BrokerAuthError, BrokerError, HttpBrokerAdapter, as_int, num
from broker_gateway.masters import MasterRow, MasterSpec, build_rows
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

SEGMENT = {"NSE": "NSECM", "BSE": "BSECM", "NFO": "NSEFO", "BFO": "BSEFO", "MCX": "MCXFO", "CDS": "NSECD"}
SEGMENT_REV = {v: k for k, v in SEGMENT.items()}
ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "STOPLIMIT", OrderType.SL_M: "STOPMARKET"}
ORDER_TYPE_REV = {"market": OrderType.MARKET, "limit": OrderType.LIMIT, "stoplimit": OrderType.SL, "stopmarket": OrderType.SL_M}
STATUS = {"new": OrderStatus.OPEN, "open": OrderStatus.OPEN, "partiallyfilled": OrderStatus.OPEN, "pendingnew": OrderStatus.PENDING,
          "filled": OrderStatus.COMPLETE, "rejected": OrderStatus.REJECTED, "cancelled": OrderStatus.CANCELLED,
          "pendingcancel": OrderStatus.OPEN, "pendingreplace": OrderStatus.OPEN, "replaced": OrderStatus.OPEN,
          "expired": OrderStatus.CANCELLED, "triggerpending": OrderStatus.TRIGGER_PENDING}

_EQ_HEADER = ["ExchangeSegment", "ExchangeInstrumentID", "InstrumentType", "Name", "Description", "Series", "NameWithSeries",
              "InstrumentID", "PriceBandHigh", "PriceBandLow", "FreezeQty", "TickSize", "LotSize", "Multiplier", "DisplayName",
              "ISIN"]


def _xts_records(segment: str, text: str) -> list[dict[str, Any]]:
    """Pipe-separated XTS dump -> dicts. F&O futures lines carry no strike/option columns, so lay-out depends on Series."""
    out = []
    for line in text.splitlines():
        f = line.split("|")
        if len(f) < 13:
            continue
        rec: dict[str, Any] = {"ExchangeSegment": f[0], "ExchangeInstrumentID": f[1], "Name": f[3], "Description": f[4],
                               "Series": f[5], "TickSize": f[11], "LotSize": f[12]}
        if segment in ("NSECM", "BSECM"):
            rec["DisplayName"] = f[14] if len(f) > 14 else f[4]
        else:
            series = f[5].upper()
            rec["ContractExpiration"] = f[16] if len(f) > 16 else ""
            if series.startswith("OPT") and len(f) > 18:
                rec["StrikePrice"] = f[17]
                rec["OptionType"] = {"3": "CE", "4": "PE"}.get(f[18].strip(), "")
            else:
                rec["OptionType"] = "FUT"
        out.append(rec)
    return out


XTS_SPEC = MasterSpec(
    token=("ExchangeInstrumentID",), brsymbol=("Description", "DisplayName"), exchange=("ExchangeSegment",),
    underlying=("Name",), expiry=("ContractExpiration",), strike=("StrikePrice",), option=("OptionType",),
    instrument=("Series",), lot=("LotSize",), tick=("TickSize",), name=("Name",), series=("Series",),
    exchange_map={"NSECM": "NSE", "BSECM": "BSE", "NSEFO": "NFO", "BSEFO": "BFO", "MCXFO": "MCX", "NSECD": "CDS"},
)


class XtsAdapter(HttpBrokerAdapter):
    """Base for every XTS host; subclasses set ``base_url`` (and ``md_path`` / ``login_mode`` where they differ)."""

    family = "XTS (Symphony Fintech)"
    auth_type: ClassVar[AuthType] = "api_key"
    rate_limit_per_sec = 9.0
    md_path: ClassVar[str] = "/apimarketdata"
    login_mode: ClassVar[Literal["secret", "thirdparty", "thirdparty_token"]] = "secret"
    master_segments: ClassVar[tuple[str, ...]] = ("NSECM", "BSECM", "NSEFO", "BSEFO", "MCXFO")
    master_spec = XTS_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="api_key", label="Interactive API app key"),
        CredentialField(name="api_secret", label="Interactive API secret key", secret=True),
        CredentialField(name="md_api_key", label="Market data app key", required=False,
                        help="Optional - only needed for streaming quotes from the broker"),
        CredentialField(name="md_api_secret", label="Market data secret key", secret=True, required=False),
    ]
    setup_steps = (
        "Open your broker's XTS developer / API portal and create an Interactive API app (and optionally a Market Data app).",
        "Copy the app key and secret key here.",
        "Click Log in: the platform opens an Interactive session for today (XTS sessions end daily).",
    )

    @property
    def api(self) -> str:
        return "/interactive"

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.session.get("access_token"):
            h["authorization"] = str(self.session["access_token"])
        return h

    # ---- auth -----------------------------------------------------------------------
    def login_url(self, state: str, redirect_uri: str) -> str | None:
        if self.login_mode == "secret":
            return None
        ret = quote(f"{redirect_uri}?state={state}", safe="")
        return f"{self.base_url}{self.api}/thirdparty?appKey={quote(self.credentials['api_key'], safe='')}&returnURL={ret}"

    async def _session(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = {"appKey": self.credentials["api_key"], "secretKey": self.credentials["api_secret"], "source": "WebAPI",
                   **(extra or {})}
        body = await self.request("POST", f"{self.api}/user/session", json=payload)
        if body.get("type") != "success" or not (body.get("result") or {}).get("token"):
            raise BrokerAuthError(f"{self.display_name} login failed: {self.error_message(body)}")
        res = body["result"]
        self.session = {"access_token": res["token"], "user_id": res.get("userID"), "expires_at": day_end_expiry().isoformat(),
                        "is_investor": res.get("isInvestorClient", True)}
        return self.session

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.login_mode != "secret":
            raise BrokerError(f"{self.display_name} signs in on its own website - use Connect")
        return await self._session()

    async def oauth_callback(self, params: dict[str, str], redirect_uri: str) -> dict[str, Any]:
        raw = params.get("session") or params.get("Session") or ""
        try:
            data = json.loads(raw) if raw else {}
            if isinstance(data, str):
                data = json.loads(data)
        except ValueError as exc:
            raise BrokerAuthError(f"{self.display_name} returned an unreadable session") from exc
        if self.login_mode == "thirdparty_token":
            tok = data.get("token") or params.get("token")
            if not tok:
                raise BrokerAuthError(f"{self.display_name} did not return a session token")
            self.session = {"access_token": tok, "user_id": data.get("userID"), "expires_at": day_end_expiry().isoformat()}
            return self.session
        access = data.get("accessToken") or params.get("accessToken")
        if not access:
            raise BrokerAuthError(f"{self.display_name} did not return an access token")
        return await self._session({"accessToken": access})

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.api}{path}", **kw)
        if isinstance(body, dict) and body.get("type") == "error":
            raise BrokerError(f"{self.display_name}: {body.get('description') or self.error_message(body)}")
        return body.get("result") if isinstance(body, dict) else body

    # ---- orders -------------------------------------------------------------------------
    def _instrument(self, symbol: str) -> tuple[str, int]:
        row = self.need(symbol)
        return row.brexchange or SEGMENT.get(symbol.split(":")[0], "NSECM"), int(row.token)

    def to_payload(self, req: OrderRequest) -> dict[str, Any]:
        seg, iid = self._instrument(req.symbol)
        return {"exchangeSegment": seg, "exchangeInstrumentID": iid, "productType": req.product.value,
                "orderType": ORDER_TYPE[req.order_type], "orderSide": req.side.value, "timeInForce": "DAY",
                "disclosedQuantity": 0, "orderQuantity": req.quantity, "limitPrice": req.price or 0,
                "stopPrice": req.trigger_price or 0, "orderUniqueIdentifier": (req.tag or req.algo_id or "algodesk")[:20]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        res = await self._call("POST", "/orders", json=self.to_payload(req))
        return OrderAck(broker_order_id=str(res.get("AppOrderID")), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError(f"{self.display_name} modify needs the original order")
        ot = req.order_type or original.order_type
        payload = {"appOrderID": int(broker_order_id), "modifiedProductType": original.product.value,
                   "modifiedOrderType": ORDER_TYPE[ot], "modifiedOrderQuantity": req.quantity or original.quantity,
                   "modifiedDisclosedQuantity": 0, "modifiedLimitPrice": req.price if req.price is not None else original.price or 0,
                   "modifiedStopPrice": req.trigger_price if req.trigger_price is not None else original.trigger_price or 0,
                   "modifiedTimeInForce": "DAY", "orderUniqueIdentifier": "algodesk"}
        await self._call("PUT", "/orders", json=payload)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("DELETE", "/orders", params={"appOrderID": broker_order_id, "orderUniqueIdentifier": "algodesk"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _sym(self, r: dict[str, Any]) -> str:
        seg = str(r.get("ExchangeSegment", "NSECM"))
        token = r.get("ExchangeInstrumentID") or r.get("ExchangeInstrumentId")
        return self.from_broker(seg, str(r.get("TradingSymbol", "")), token=token) if token else \
            self.from_broker(SEGMENT_REV.get(seg, "NSE"), str(r.get("TradingSymbol", "")))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/orders") or []
        return [Order(
            broker_order_id=str(r.get("AppOrderID")), symbol=self._sym(r), side=side_from(r.get("OrderSide")),
            quantity=as_int(r.get("OrderQuantity")), filled_quantity=as_int(r.get("CumulativeQuantity")),
            price=num(r.get("OrderPrice")), trigger_price=num(r.get("OrderStopPrice")),
            average_price=num(r.get("OrderAverageTradedPrice")),
            order_type=ORDER_TYPE_REV.get(str(r.get("OrderType", "")).lower(), OrderType.MARKET),
            product=Product(r["ProductType"]) if r.get("ProductType") in ("MIS", "CNC", "NRML") else Product.MIS,
            status=STATUS.get(str(r.get("OrderStatus", "")).replace(" ", "").lower(), status_from(r.get("OrderStatus"))),
            status_message=r.get("CancelRejectReason") or None, tag=r.get("OrderUniqueIdentifier"),
            ts=parse_ts(r.get("OrderGeneratedDateTime") or r.get("LastUpdateDateTime")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("GET", "/orders/trades") or []
        return [Trade(broker_trade_id=str(r.get("ExecutionID") or f"{r.get('AppOrderID')}-{i}"),
                      broker_order_id=str(r.get("AppOrderID")), symbol=self._sym(r), side=side_from(r.get("OrderSide")),
                      quantity=as_int(r.get("LastTradedQuantity") or r.get("OrderQuantity")),
                      price=num(r.get("LastTradedPrice") or r.get("OrderAverageTradedPrice")),
                      product=Product(r["ProductType"]) if r.get("ProductType") in ("MIS", "CNC", "NRML") else Product.MIS,
                      ts=parse_ts(r.get("ExchangeTransactTime") or r.get("OrderGeneratedDateTime"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        res = await self._call("GET", "/portfolio/positions", params={"dayOrNet": "NetWise"}) or {}
        out = []
        for r in res.get("positionList") or []:
            qty = as_int(r.get("Quantity"))
            avg = num(r.get("BuyAveragePrice")) if qty >= 0 else num(r.get("SellAveragePrice"))
            out.append(Position(symbol=self._sym(r), quantity=qty, average_price=avg,
                                product=Product(r["ProductType"]) if r.get("ProductType") in ("MIS", "CNC", "NRML") else Product.MIS,
                                realised_pnl=num(r.get("RealizedMTM")), unrealised_pnl=num(r.get("UnrealizedMTM")), broker=self.name))
        return out

    async def get_holdings(self) -> list[Holding]:
        res = await self._call("GET", "/portfolio/holdings") or {}
        hold = ((res.get("RMSHoldings") or {}).get("Holdings")) or {}
        out = []
        for isin, h in hold.items():
            token = h.get("ExchangeNSEInstrumentId") or h.get("ExchangeBSEInstrumentId")
            sym = self.from_broker("NSECM", "", token=token) if token else f"NSE:{isin}"
            out.append(Holding(symbol=sym, quantity=as_int(h.get("HoldingQuantity")), average_price=num(h.get("BuyAvgPrice")),
                               isin=h.get("ISIN") or isin, broker=self.name))
        return out

    async def get_funds(self) -> Funds:
        res = await self._call("GET", "/user/balance") or {}
        bl = (res.get("BalanceList") or [{}])[0]
        lim = ((bl.get("limitObject") or {}).get("RMSSubLimits")) or {}
        avail, used = num(lim.get("netMarginAvailable")), num(lim.get("marginUtilized"))
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        res = await self._call("GET", "/user/profile") or {}
        return Profile(user_id=str(res.get("ClientId") or self.session.get("user_id") or ""), name=res.get("ClientName", ""),
                       email=res.get("EmailId"), broker=self.name,
                       exchanges=[SEGMENT_REV.get(s, s) for s in (res.get("ClientExchangeDetailsList") or {})])

    # ---- master -------------------------------------------------------------------------
    async def download_master(self) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        for seg in self.master_segments:
            body = await self.request("POST", f"{self.md_path}/instruments/master", json={"exchangeSegmentList": [seg]})
            text = body.get("result") if isinstance(body, dict) else None
            if not isinstance(text, str):
                raise BrokerError(f"{self.display_name} master {seg}: unexpected response")
            out[seg] = text.encode()
        return out

    def parse_master(self, files: dict[str, bytes]) -> list[MasterRow]:
        rows: list[MasterRow] = []
        for seg, data in files.items():
            rows += build_rows(XTS_SPEC, _xts_records(seg, data.decode("utf-8", errors="replace")))
        return rows


class IiflXtsAdapter(XtsAdapter):
    name = "iifl"
    display_name = "IIFL Securities (XTS)"
    base_url = "https://ttblaze.iifl.com"
    docs_url = "https://ttblaze.iifl.com/doc/interactive/"


class FivePaisaXtsAdapter(XtsAdapter):
    name = "fivepaisaxts"
    display_name = "5paisa (XTS)"
    base_url = "https://xtsmum.5paisa.com"
    docs_url = "https://xtsmum.5paisa.com/doc/interactive/"


class IbullsXtsAdapter(XtsAdapter):
    name = "ibulls"
    display_name = "Indiabulls Securities (XTS)"
    base_url = "https://xts.ibullssecurities.com"
    md_path = "/apibinarymarketdata"


class WisdomXtsAdapter(XtsAdapter):
    name = "wisdom"
    display_name = "Wisdom Capital (XTS)"
    base_url = "https://trade.wisdomcapital.in"


class CompositedgeXtsAdapter(XtsAdapter):
    name = "compositedge"
    display_name = "Compositedge (XTS)"
    auth_type = "oauth"
    base_url = "https://xts.compositedge.com"
    login_mode = "thirdparty"


class JainamXtsAdapter(XtsAdapter):
    name = "jainamxts"
    display_name = "Jainam Broking (XTS)"
    auth_type = "oauth"
    base_url = "https://jtrade.jainam.in:5000"
    md_path = "/apibinarymarketdata"
    login_mode = "thirdparty"


class RmoneyXtsAdapter(XtsAdapter):
    name = "rmoney"
    display_name = "RMoney (XTS)"
    auth_type = "oauth"
    base_url = "https://xts.rmoneyindia.co.in:3000"
    md_path = "/apibinarymarketdata"
    login_mode = "thirdparty_token"


class GenericXtsAdapter(XtsAdapter):
    """Any other broker on Symphony XTS (Anand Rathi, Bigul, Nirmal Bang, Choice ...): the user supplies the host."""

    name = "xts"
    display_name = "Other XTS broker"
    docs_url = "https://symphonyfintech.com/xts-trading-front-end-api/"
    credential_fields: ClassVar = [
        CredentialField(name="host", label="XTS host", help="e.g. https://xts.yourbroker.com (ask your broker for the API host)"),
        *XtsAdapter.credential_fields,
    ]

    @property
    def base_url(self) -> str:  # type: ignore[override]
        host = str(self.credentials.get("host") or "").rstrip("/")
        if not host.startswith("https://"):
            raise BrokerError("Enter the broker's XTS host, starting with https://")
        return host.removesuffix("/interactive")
