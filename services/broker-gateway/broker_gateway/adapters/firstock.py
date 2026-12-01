"""Firstock (api.firstock.in/V1, a JSON take on the Noren OMS).

Login: ``POST /login`` ``{userId, password: sha256(password), TOTP, vendorCode, apiKey}`` -> ``susertoken``. Every call
is a JSON POST carrying ``userId`` and ``jKey`` (the token). Noren vocabulary: products C / I / M, price types MKT / LMT
/ SL-LMT / SL-MKT, sides B / S.
"""

from __future__ import annotations

import hashlib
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


def _drop_indices(row: MasterRow, rec: dict[str, Any]) -> MasterRow | None:
    # index rows carry no ISIN / tick / freeze quantity; orders never need them
    if row.instrument_type == "EQ" and not str(rec.get("ISIN") or "").strip("0 ") and not float(rec.get("TickSize") or 0):
        return None
    return row


FIRSTOCK_SPEC = MasterSpec(
    token=("Token",), brsymbol=("TradingSymbol",), exchange=("Exchange",), underlying=("Symbol",), expiry=("Expiry",),
    strike=("StrikePrice",), option=("OptionType",), instrument=("Instrument",), lot=("LotSize",), tick=("TickSize",),
    name=("CompanyName",), post=_drop_indices,
)


def _g(r: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if r.get(k) not in (None, ""):
            return r[k]
    return None


class FirstockAdapter(HttpBrokerAdapter):
    name = "firstock"
    display_name = "Firstock"
    auth_type = "totp"
    base_url = "https://api.firstock.in"
    docs_url = "https://firstock.in/api/docs/"
    rate_limit_per_sec = 9.0
    api: ClassVar[str] = "/V1"
    master_urls = {e: f"https://api.firstock.in/V1/symbols/{e}" for e in ("NSE", "BSE", "NFO", "BFO")}
    master_spec = FIRSTOCK_SPEC
    exchanges = ("NSE", "BSE", "NFO", "BFO")
    credential_fields: ClassVar = [
        CredentialField(name="user_id", label="User ID"),
        CredentialField(name="password", label="Password", secret=True),
        CredentialField(name="vendor_code", label="Vendor code"),
        CredentialField(name="api_key", label="API key", secret=True),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
    ]
    setup_steps = ("Request API access from Firstock to receive your vendor code and API key.",
                   "Enter your user ID, password, vendor code and API key; log in each day with your TOTP.")

    def headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json", "Accept": "application/json"}

    @property
    def uid(self) -> str:
        return str(self.credentials.get("user_id", ""))

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        body = await self.request("POST", f"{self.api}/login", json={
            "userId": self.uid, "password": hashlib.sha256(str(self.credentials["password"]).encode()).hexdigest(),
            "TOTP": resolve_totp(self.credentials, inputs), "vendorCode": self.credentials["vendor_code"],
            "apiKey": self.credentials["api_key"]})
        data = body.get("data") or {}
        tok = data.get("susertoken") or data.get("jKey")
        if body.get("status") != "success" or not tok:
            raise BrokerAuthError(f"Firstock login failed: {self.error_message(body)}")
        self.session = {"access_token": tok, "user_id": self.uid, "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, endpoint: str, payload: dict[str, Any] | None = None) -> Any:
        body = await self.request("POST", f"{self.api}/{endpoint}", json={"userId": self.uid, "jKey": self.token(), **(payload or {})})
        if isinstance(body, dict) and body.get("status") == "failed":
            msg = self.error_message(body.get("error") or body)
            if "no data" in msg.lower() or "not found" in msg.lower():
                return []
            raise BrokerError(f"Firstock: {msg}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _payload(self, req: OrderRequest) -> dict[str, Any]:
        m = self.symbol_map(req.symbol)
        return {"exchange": m["exchange"], "tradingSymbol": m["tradingsymbol"], "quantity": str(req.quantity),
                "price": str(req.price or 0), "triggerPrice": str(req.trigger_price or 0), "product": PRD[req.product],
                "transactionType": "B" if req.side == Side.BUY else "S", "priceType": PRCTYP[req.order_type], "retention": "DAY",
                "mkt_protection": "0", "remarks": (req.tag or "AlgoDesk")[:20]}

    async def place_order(self, req: OrderRequest) -> OrderAck:
        data = await self._call("placeOrder", self._payload(req))
        oid = _g(data if isinstance(data, dict) else {}, "orderNumber", "norenordno")
        if not oid:
            raise BrokerError("Firstock did not return an order number")
        return OrderAck(broker_order_id=str(oid))

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        if original is None:
            raise BrokerError("Firstock modify needs the original order")
        m = self.symbol_map(original.symbol)
        ot = req.order_type or original.order_type
        await self._call("modifyOrder", {"exchange": m["exchange"], "orderNumber": broker_order_id, "priceType": PRCTYP[ot],
                                         "price": str(req.price if req.price is not None else original.price or 0),
                                         "quantity": str(req.quantity or original.quantity), "tradingSymbol": m["tradingsymbol"],
                                         "triggerPrice": str(req.trigger_price or original.trigger_price or 0), "retention": "DAY",
                                         "mkt_protection": "0"})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("cancelOrder", {"orderNumber": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _sym(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(_g(r, "exchange", "exch") or "NSE"), str(_g(r, "tradingSymbol", "tsym") or ""),
                                token=r.get("token"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("orderBook") or []
        return [Order(
            broker_order_id=str(_g(r, "orderNumber", "norenordno")), symbol=self._sym(r),
            side=side_from(_g(r, "transactionType", "trantype")), quantity=as_int(_g(r, "quantity", "qty")),
            filled_quantity=as_int(_g(r, "fillShares", "fillshares", "filledQuantity")), price=num(_g(r, "price", "prc")),
            trigger_price=num(_g(r, "triggerPrice", "trgprc")), average_price=num(_g(r, "averagePrice", "avgprc")),
            order_type=order_type_from(_g(r, "priceType", "prctyp")), product=product_from(_g(r, "product", "prd")),
            status=status_from(r.get("status")), status_message=_g(r, "rejectReason", "rejreason"),
            ts=parse_ts(_g(r, "orderTime", "norentm")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("tradeBook") or []
        return [Trade(broker_trade_id=str(_g(r, "fillId", "flid") or f"{_g(r, 'orderNumber', 'norenordno')}-{i}"),
                      broker_order_id=str(_g(r, "orderNumber", "norenordno")), symbol=self._sym(r),
                      side=side_from(_g(r, "transactionType", "trantype")), quantity=as_int(_g(r, "fillQuantity", "flqty")),
                      price=num(_g(r, "fillPrice", "flprc")), product=product_from(_g(r, "product", "prd")),
                      ts=parse_ts(_g(r, "fillTime", "fltm"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("positionBook") or []
        return [Position(symbol=self._sym(r), product=product_from(_g(r, "product", "prd")),
                         quantity=as_int(_g(r, "netQuantity", "netqty")), average_price=num(_g(r, "netAveragePrice", "netavgprc")),
                         realised_pnl=num(_g(r, "RealizedPNL", "realizedpnl")), unrealised_pnl=num(_g(r, "unrealizedMTOM", "unrealizedmtom")),
                         broker=self.name) for r in rows]

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("holdings") or []
        out = []
        for r in rows:
            ts = (r.get("exchangeTradingSymbol") or r.get("exch_tsym") or [r])[0]
            out.append(Holding(symbol=self._sym(ts), quantity=as_int(_g(r, "holdqty", "holdQuantity")) + as_int(r.get("btstqty")),
                               average_price=num(_g(r, "upldprc", "averagePrice")), broker=self.name))
        return out

    async def get_funds(self) -> Funds:
        d = await self._call("limit") or {}
        cash = num(d.get("cash")) + num(d.get("payin")) + num(d.get("brkcollamt"))
        used = num(d.get("marginused"))
        return Funds(available=cash - used, used=used, total=cash)

    async def get_profile(self) -> Profile:
        return Profile(user_id=self.uid, broker=self.name)
