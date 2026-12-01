"""Definedge Securities (Integrate API, integrate.definedgesecurities.com/dart/v1).

Login is two-step: ``GET {signin}/login/{api_token}`` (header ``api_secret``) sends an OTP and returns ``otp_token``;
``POST {signin}/token`` ``{otp_token, otp, ac: sha256(otp_token + otp + api_secret)}`` returns ``api_session_key``,
sent as ``Authorization``. Orders use exchange trading symbols with price types MARKET / LIMIT / SL-LIMIT / SL-MARKET,
products CNC / INTRADAY / NORMAL, and carry the exchange's generic algo id for API orders.
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from, status_from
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

SIGNIN = "https://signin.definedgesecurities.com/auth/realms/debroking/dsbpkc"
PRICE_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "SL-LIMIT", OrderType.SL_M: "SL-MARKET"}
PRICE_TYPE_REV = {v: k for k, v in PRICE_TYPE.items()}
PRODUCT = {Product.CNC: "CNC", Product.MIS: "INTRADAY", Product.NRML: "NORMAL"}
PRODUCT_REV = {"CNC": Product.CNC, "INTRADAY": Product.MIS, "NORMAL": Product.NRML}
GENERIC_ALGO_ID = {"NSE": "99999", "NFO": "99999", "CDS": "99999", "MCX": "99999", "BSE": "9999999999999999",
                   "BFO": "9999999999999999"}
HEADER = ["Exchange", "Token", "Name", "TradingSymbol", "InstrumentType", "Expiry", "TickSize", "LotSize", "OptionType",
          "StrikePrice", "PriceFactor"]
DEFINEDGE_SPEC = MasterSpec(
    token=("Token",), brsymbol=("TradingSymbol",), exchange=("Exchange",), underlying=("Name",), expiry=("Expiry",),
    strike=("StrikePrice",), option=("OptionType",), instrument=("InstrumentType",), lot=("LotSize",), tick=("TickSize",),
    name=("Name",), strike_scale=0.01, tick_scale=0.01,
)


class DefinedgeAdapter(HttpBrokerAdapter):
    name = "definedge"
    display_name = "Definedge Securities"
    auth_type = "otp"
    otp_login = True
    base_url = "https://integrate.definedgesecurities.com"
    docs_url = "https://www.definedgesecurities.com/api-documentation/"
    rate_limit_per_sec = 9.0
    api: ClassVar[str] = "/dart/v1"
    master_urls = {"allmaster.zip": "https://app.definedgesecurities.com/public/allmaster.zip"}
    master_spec = DEFINEDGE_SPEC
    credential_fields: ClassVar = [
        CredentialField(name="api_token", label="API token"),
        CredentialField(name="api_secret", label="API secret", secret=True),
    ]
    setup_steps = ("Generate an API token and secret in Definedge's Integrate portal.",
                   "Click Log in: Definedge sends an OTP, enter it here to open today's session.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.session.get("access_token"):
            h["Authorization"] = str(self.session["access_token"])
        return h

    async def request_otp(self) -> dict[str, Any]:
        body = await self.request("GET", f"{SIGNIN}/login/{self.credentials['api_token']}",
                                  headers={"api_secret": self.credentials["api_secret"]})
        if not body.get("otp_token"):
            raise BrokerAuthError(f"Definedge did not send an OTP: {self.error_message(body)}")
        return {"otp_token": body["otp_token"], "message": body.get("message", "OTP sent")}

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        otp = str((inputs or {}).get("otp") or "").strip()
        otp_token = (inputs or {}).get("otp_token") or self.session.get("otp_token")
        if not otp or not otp_token:
            raise BrokerAuthError("Request an OTP first, then enter it")
        ac = hashlib.sha256(f"{otp_token}{otp}{self.credentials['api_secret']}".encode()).hexdigest()
        body = await self.request("POST", f"{SIGNIN}/token", json={"otp_token": otp_token, "otp": otp, "ac": ac})
        if body.get("stat") != "Ok" or not body.get("api_session_key"):
            raise BrokerAuthError(f"Definedge login failed: {body.get('emsg') or self.error_message(body)}")
        self.session = {"access_token": body["api_session_key"], "feed_token": body.get("susertoken"),
                        "user_id": body.get("uid") or body.get("uccid"), "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, f"{self.api}{path}", **kw)
        if isinstance(body, dict) and str(body.get("status", "")).upper() in ("ERROR", "FAILED", "NOT_OK"):
            msg = str(body.get("message", ""))
            if "no data" in msg.lower() or "not found" in msg.lower():
                return {}
            raise BrokerError(f"Definedge: {msg}")
        return body

    def parse_master(self, files: dict[str, bytes]) -> list[MasterRow]:
        rows: list[MasterRow] = []
        for name, data in files.items():
            rows += build_rows(DEFINEDGE_SPEC, records_from(name, data, delimiter=",", header=HEADER))
        return rows

    def _tsym(self, symbol: str) -> str:
        row = self.ins(symbol)
        return row.brsymbol if row is not None else symbol.split(":", 1)[-1]

    async def place_order(self, req: OrderRequest) -> OrderAck:
        ex = req.symbol.split(":", 1)[0]
        p = {"tradingsymbol": self._tsym(req.symbol), "exchange": ex, "quantity": str(req.quantity),
             "price": "0" if req.order_type in (OrderType.MARKET, OrderType.SL_M) else str(req.price or 0),
             "price_type": PRICE_TYPE[req.order_type], "product_type": PRODUCT[req.product], "order_type": req.side.value,
             "validity": "DAY", "remarks": (req.tag or "")[:20], "algo_id": GENERIC_ALGO_ID.get(ex, "99999")}
        if req.trigger_price:
            p["trigger_price"] = str(req.trigger_price)
        body = await self._call("POST", "/placeorder", json=p)
        oid = body.get("order_id")
        if not oid:
            raise BrokerError(f"Definedge did not return an order id: {body.get('message', '')}")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Definedge modify needs the original order")
        ot = req.order_type or original.order_type
        p = {"order_id": broker_order_id, "tradingsymbol": self._tsym(original.symbol), "exchange": original.symbol.split(":")[0],
             "quantity": str(req.quantity or original.quantity), "price": str(req.price if req.price is not None else original.price or 0),
             "price_type": PRICE_TYPE[ot], "product_type": PRODUCT[original.product], "order_type": original.side.value}
        if req.trigger_price is not None:
            p["trigger_price"] = str(req.trigger_price)
        await self._call("POST", "/modify", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("GET", f"/cancel/{broker_order_id}")
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("tradingsymbol", "")), token=r.get("token"))

    async def get_order_book(self) -> list[Order]:
        rows = (await self._call("GET", "/orders")).get("orders") or []
        return [Order(
            broker_order_id=str(r.get("order_id")), symbol=self._canon(r), side=side_from(r.get("order_type")),
            quantity=as_int(r.get("quantity")), filled_quantity=as_int(r.get("filled_qty")), price=num(r.get("price")),
            trigger_price=num(r.get("trigger_price")), average_price=num(r.get("average_traded_price")),
            order_type=PRICE_TYPE_REV.get(str(r.get("price_type")), OrderType.MARKET),
            product=PRODUCT_REV.get(str(r.get("product_type")), Product.MIS), status=status_from(r.get("order_status")),
            status_message=r.get("message"), ts=parse_ts(r.get("order_entry_time") or r.get("exchange_time")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = (await self._call("GET", "/trades")).get("trades") or []
        return [Trade(broker_trade_id=str(r.get("fill_id") or f"{r.get('order_id')}-{i}"), broker_order_id=str(r.get("order_id")),
                      symbol=self._canon(r), side=side_from(r.get("order_type")), quantity=as_int(r.get("filled_qty")),
                      price=num(r.get("fill_price")), product=PRODUCT_REV.get(str(r.get("product_type")), Product.MIS),
                      ts=parse_ts(r.get("fill_time"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        rows = (await self._call("GET", "/positions")).get("positions") or []
        return [Position(symbol=self._canon(r), quantity=as_int(r.get("net_quantity")), average_price=num(r.get("net_averageprice")),
                         last_price=num(r.get("lastPrice")), product=PRODUCT_REV.get(str(r.get("product_type")), Product.MIS),
                         realised_pnl=num(r.get("realized_pnl")), unrealised_pnl=num(r.get("unrealized_pnl")), broker=self.name)
                for r in rows]

    async def get_holdings(self) -> list[Holding]:
        rows = (await self._call("GET", "/holdings")).get("data") or []
        out = []
        for r in rows:
            sym = (r.get("tradingsymbol") or [{}])
            first = sym[0] if isinstance(sym, list) and sym else {"exchange": "NSE", "tradingsymbol": str(sym)}
            out.append(Holding(symbol=self.from_broker(first.get("exchange", "NSE"), first.get("tradingsymbol", ""),
                                                       token=first.get("token")),
                               quantity=as_int(r.get("dp_qty")) + as_int(r.get("t1_qty")), average_price=num(r.get("avg_buy_price")),
                               isin=first.get("isin"), broker=self.name))
        return out

    async def get_funds(self) -> Funds:
        b = await self._call("GET", "/limits")
        cash = num(b.get("cash")) + num(b.get("collateral"))
        used = num(b.get("marginUsed") or b.get("utilised"))
        return Funds(available=cash - used, used=used, total=cash)

    async def get_profile(self) -> Profile:
        return Profile(user_id=str(self.session.get("user_id") or ""), broker=self.name)
