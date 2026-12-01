"""Motilal Oswal (openapi.motilaloswal.com).

Login: ``POST /rest/login/v7/authdirectapi`` ``{userid, password: sha256(password + api_key), 2FA: DOB, totp}`` ->
``AuthToken`` (sent as ``Authorization``). Every request carries the documented client-description headers
(ApiKey, vendorinfo, SourceId, ...). Orders use ``symboltoken`` with exchanges NSE/BSE/NSEFO/BSEFO/MCX and the
quantity in *lots* (``quantityinlot``); products DELIVERY / VALUEPLUS (intraday) / NORMAL.
"""

from __future__ import annotations

import hashlib
from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from
from broker_gateway.adapters._totp import resolve_totp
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

EXCH = {"NSE": "NSE", "BSE": "BSE", "NFO": "NSEFO", "BFO": "BSEFO", "MCX": "MCX", "CDS": "NSECD"}
EXCH_REV = {v: k for k, v in EXCH.items()}
ORDER_TYPE = {OrderType.MARKET: "MARKET", OrderType.LIMIT: "LIMIT", OrderType.SL: "STOPLOSS", OrderType.SL_M: "STOPLOSS"}


def _product(p: Product, exchange: str) -> str:
    if exchange in ("NFO", "BFO", "MCX", "CDS"):
        return "NORMAL"
    return {Product.CNC: "DELIVERY", Product.MIS: "VALUEPLUS", Product.NRML: "NORMAL"}[p]


def _product_rev(s: Any) -> Product:
    t = str(s or "").upper()
    return Product.CNC if t in ("DELIVERY", "SELLFROMDP", "BTST") else Product.MIS if t == "VALUEPLUS" else Product.NRML


def _status(s: Any) -> OrderStatus:
    t = str(s or "").strip().lower()
    if t == "traded":
        return OrderStatus.COMPLETE
    if t in ("rejected", "error"):
        return OrderStatus.REJECTED
    if t.startswith("cancel"):
        return OrderStatus.CANCELLED
    if t in ("sent", "pending"):
        return OrderStatus.PENDING
    return OrderStatus.OPEN  # Confirm, Partial, Modified


MOTILAL_SPEC = MasterSpec(
    token=("scripcode",), brsymbol=("scripname",), exchange=("exchangename", "exchange"), underlying=("scripshortname",),
    expiry=("expirydate",), strike=("strikeprice",), option=("optiontype",), instrument=("instrumentname",),
    lot=("marketlot",), tick=("ticksize",), name=("scripshortname",),
    exchange_map={"NSE": "NSE", "BSE": "BSE", "NSEFO": "NFO", "BSEFO": "BFO", "MCX": "MCX", "NSECD": "CDS"},
)


class MotilalAdapter(HttpBrokerAdapter):
    name = "motilal"
    display_name = "Motilal Oswal"
    auth_type = "totp"
    base_url = "https://openapi.motilaloswal.com"
    docs_url = "https://openapi.motilaloswal.com/"
    rate_limit_per_sec = 5.0
    master_urls = {e: f"https://openapi.motilaloswal.com/getscripmastercsv?name={e}" for e in ("NSE", "BSE", "NSEFO", "BSEFO", "MCX")}
    master_spec = MOTILAL_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="client_id", label="Client code (user ID)"),
        CredentialField(name="api_key", label="API key"),
        CredentialField(name="password", label="Login password", secret=True),
        CredentialField(name="dob", label="Date of birth (DD/MM/YYYY)", help="Motilal's second factor"),
        CredentialField(name="api_secret", label="API secret key", secret=True, required=False),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False,
                        help="Optional: stored seed so you don't have to type a code each day"),
    ]
    setup_steps = ("Create an API key on Motilal Oswal's Open API portal.",
                   "Enter your client code, API key, password and date of birth; log in each day with your TOTP.")

    def headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "MOSL/V.1.1.0",
             "ApiKey": str(self.credentials.get("api_key", "")), "ClientLocalIp": "127.0.0.1", "ClientPublicIp": "127.0.0.1",
             "MacAddress": "00:00:00:00:00:00", "SourceId": "WEB", "vendorinfo": str(self.credentials.get("client_id", "")),
             "osname": "Linux", "osversion": "6", "devicemodel": "server", "manufacturer": "AlgoDesk", "productname": "AlgoDesk",
             "productversion": "1.0.0", "browsername": "Chrome", "browserversion": "120.0"}
        if self.credentials.get("api_secret"):
            h["apisecretkey"] = str(self.credentials["api_secret"])
        if self.session.get("access_token"):
            h["Authorization"] = str(self.session["access_token"])
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        pw = hashlib.sha256(f"{self.credentials['password']}{self.credentials['api_key']}".encode()).hexdigest()
        payload = {"userid": self.credentials["client_id"], "password": pw, "2FA": self.credentials.get("dob", ""),
                   "totp": resolve_totp(self.credentials, inputs)}
        self.session = {}
        body = await self.request("POST", "/rest/login/v7/authdirectapi", json=payload)
        if str(body.get("status", "")).upper() != "SUCCESS" or not body.get("AuthToken"):
            raise BrokerAuthError(f"Motilal Oswal login failed: {self.error_message(body)}")
        self.session = {"access_token": body["AuthToken"], "user_id": self.credentials["client_id"],
                        "expires_at": day_end_expiry().isoformat()}
        return self.session

    async def _call(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        body = await self.request("POST", path, json={"clientcode": self.credentials.get("client_id", ""), **(payload or {})})
        if isinstance(body, dict) and str(body.get("status", "")).upper() not in ("SUCCESS", ""):
            msg = self.error_message(body)
            if "no data" in msg.lower() or "not found" in msg.lower():
                return []
            raise BrokerError(f"Motilal Oswal: {msg}")
        return body.get("data", body) if isinstance(body, dict) else body

    def _lots(self, symbol: str, quantity: int) -> tuple[int, Any]:
        row = self.need(symbol)
        lot = max(1, row.lot_size)
        if quantity % lot:
            raise BrokerError(f"Quantity {quantity} is not a multiple of the lot size {lot} for {symbol}")
        return quantity // lot, row

    async def place_order(self, req: OrderRequest) -> OrderAck:
        lots, row = self._lots(req.symbol, req.quantity)
        ex = req.symbol.split(":", 1)[0]
        payload = {"exchange": EXCH.get(ex, ex), "symboltoken": int(row.token), "buyorsell": req.side.value,
                   "ordertype": ORDER_TYPE[req.order_type], "producttype": _product(req.product, ex), "orderduration": "DAY",
                   "price": float(req.price or 0), "triggerprice": float(req.trigger_price or 0), "quantityinlot": lots,
                   "disclosedquantity": 0, "amoorder": "N", "tag": (req.tag or "")[:10]}
        data = await self._call("/rest/trans/v2/placeorder", payload)
        oid = (data or {}).get("uniqueorderid") if isinstance(data, dict) else None
        if not oid:
            raise BrokerError("Motilal Oswal did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    async def _raw_order(self, oid: str) -> dict[str, Any]:
        for r in await self._call("/rest/book/v5/getorderbook") or []:
            if str(r.get("uniqueorderid")) == oid:
                return r
        raise BrokerError(f"Motilal Oswal order {oid} not found")

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        r = await self._raw_order(broker_order_id)
        qty = req.quantity or as_int(r.get("orderqty"))
        lots = self._lots(original.symbol, qty)[0] if original else qty
        payload = {"uniqueorderid": broker_order_id,
                   "newordertype": ORDER_TYPE[req.order_type] if req.order_type else r.get("ordertype"),
                   "neworderduration": "DAY", "newprice": float(req.price if req.price is not None else num(r.get("price"))),
                   "newtriggerprice": float(req.trigger_price if req.trigger_price is not None else num(r.get("triggerprice"))),
                   "newquantityinlot": lots, "newdisclosedquantity": 0, "newgoodtilldate": "",
                   "lastmodifiedtime": r.get("lastmodifiedtime"), "qtytradedtoday": as_int(r.get("qtytradedtoday"))}
        await self._call("/rest/trans/v5/modifyorder", payload)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("/rest/trans/v2/cancelorder", {"uniqueorderid": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange", "NSE")), str(r.get("symbol", "")), token=r.get("symboltoken"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("/rest/book/v5/getorderbook") or []
        return [Order(
            broker_order_id=str(r.get("uniqueorderid")), symbol=self._canon(r), side=side_from(r.get("buyorsell")),
            quantity=as_int(r.get("orderqty")), filled_quantity=as_int(r.get("qtytradedtoday")), price=num(r.get("price")),
            trigger_price=num(r.get("triggerprice")), average_price=num(r.get("averageprice")),
            order_type=OrderType.LIMIT if str(r.get("ordertype")).upper() == "LIMIT" else
            (OrderType.SL if str(r.get("ordertype")).upper() == "STOPLOSS" else OrderType.MARKET),
            product=_product_rev(r.get("producttype")), status=_status(r.get("orderstatus")), status_message=r.get("error"),
            ts=parse_ts(r.get("recordinserttime") or r.get("lastmodifiedtime")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("/rest/book/v4/gettradebook") or []
        return [Trade(broker_trade_id=str(r.get("tradeno") or f"{r.get('uniqueorderid')}-{i}"),
                      broker_order_id=str(r.get("uniqueorderid")), symbol=self._canon(r), side=side_from(r.get("buyorsell")),
                      quantity=as_int(r.get("tradeqty")), price=num(r.get("tradeprice")), product=_product_rev(r.get("producttype")),
                      ts=parse_ts(r.get("tradetime"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        rows = await self._call("/rest/book/v4/getposition") or []
        out = []
        for r in rows:
            qty = as_int(r.get("buyquantity")) - as_int(r.get("sellquantity"))
            bq, sq = as_int(r.get("buyquantity")), as_int(r.get("sellquantity"))
            avg = (num(r.get("buyamount")) / bq if qty > 0 and bq else num(r.get("sellamount")) / sq if qty < 0 and sq else 0.0)
            out.append(Position(symbol=self._canon(r), quantity=qty, average_price=round(avg, 2), last_price=num(r.get("LTP")),
                                product=_product_rev(r.get("productname")), realised_pnl=num(r.get("bookedprofitloss")),
                                unrealised_pnl=num(r.get("marktomarket")), broker=self.name))
        return out

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("/rest/report/v3/getdpholding") or []
        return [Holding(symbol=self.from_broker("NSE", str(r.get("scripname", "")), token=r.get("nsesymboltoken")),
                        quantity=as_int(r.get("dpquantity")), average_price=num(r.get("buyavgprice")), isin=r.get("isin"),
                        broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        rows = await self._call("/rest/report/v3/getreportmargindetail") or []
        by: dict[int, float] = {}
        for r in rows if isinstance(rows, list) else []:
            by[as_int(r.get("srno"))] = by.get(as_int(r.get("srno")), 0.0) + num(r.get("amount"))
        avail, used = by.get(102, 0.0), by.get(300, 0.0)
        return Funds(available=avail, used=used, total=avail + used)

    async def get_profile(self) -> Profile:
        data = await self._call("/rest/login/v5/getprofile") or {}
        return Profile(user_id=str(data.get("clientcode") or self.credentials.get("client_id", "")), name=data.get("name", ""),
                       email=data.get("email"), broker=self.name, exchanges=data.get("exchanges") or [])
