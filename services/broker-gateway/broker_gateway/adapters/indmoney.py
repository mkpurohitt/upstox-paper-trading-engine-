"""INDmoney / INDstocks trading API (api.indstocks.com).

Auth: paste the day's access token from indstocks.com -> API Trading -> Access tokens, or mint one with MPIN + TOTP
(``POST api.indmoney.com/generate/token`` with ``x-api-key: <client id>``). Requests send the bare token in
``Authorization``. Orders use ``security_id`` with exchange NSE/BSE/MCX and segment EQUITY / DERIVATIVE / COMMODITY;
stop orders go through the smart-order endpoint (``order_type: TRIGGER``). API orders carry the exchange's generic algo id.
"""

from __future__ import annotations

from typing import Any, ClassVar

from broker_gateway.adapters._common import day_end_expiry, parse_ts, side_from, status_from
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

SEGMENT = {"NSE": "EQUITY", "BSE": "EQUITY", "NFO": "DERIVATIVE", "BFO": "DERIVATIVE", "MCX": "COMMODITY"}
API_EXCH = {"NSE": "NSE", "BSE": "BSE", "NFO": "NSE", "BFO": "BSE", "MCX": "MCX"}
PRODUCT = {Product.CNC: "CNC", Product.NRML: "MARGIN", Product.MIS: "INTRADAY"}
PRODUCT_REV = {"CNC": Product.CNC, "MARGIN": Product.NRML, "INTRADAY": Product.MIS}
ALGO_ID = {"BSE": "9999999999999999", "BFO": "9999999999999999"}


def _ind_exchange(rec: dict[str, Any], vals: dict[str, Any]) -> str | None:
    ex, seg = str(rec.get("EXCH", "")).upper(), str(rec.get("SEGMENT", "")).upper()
    inst = str(rec.get("INSTRUMENT_NAME", "")).upper()
    if "INDEX" in seg or inst in ("INDEX", "IDX"):
        return {"NSE": "NSE_INDEX", "BSE": "BSE_INDEX"}.get(ex)
    if ex == "MCX" or "COMM" in seg:
        return "MCX"
    if inst.startswith(("FUT", "OPT")) or "DERIV" in seg or seg in ("FNO", "D"):
        return {"NSE": "NFO", "BSE": "BFO"}.get(ex)
    return ex if ex in ("NSE", "BSE") else None


INDMONEY_SPEC = MasterSpec(
    token=("SECURITY_ID",), brsymbol=("TRADING_SYMBOL",), exchange=("EXCH",), underlying=("SYMBOL_NAME",),
    expiry=("EXPIRY_DATE",), strike=("STRIKE_PRICE",), option=("OPTION_TYPE",), instrument=("INSTRUMENT_NAME",),
    lot=("LOT_UNITS",), tick=("TICK_SIZE",), name=("SYMBOL_NAME",), series=("SERIES",), exchange_fn=_ind_exchange,
    brexchange_fn=lambda rec, v: str(rec.get("EXCH", "")).upper(),
)


class IndmoneyAdapter(HttpBrokerAdapter):
    name = "indmoney"
    display_name = "INDmoney (INDstocks)"
    auth_type = "token"
    base_url = "https://api.indstocks.com"
    docs_url = "https://api-docs.indstocks.com/"
    rate_limit_per_sec = 9.0
    master_spec = INDMONEY_SPEC
    requires_master = True
    credential_fields: ClassVar = [
        CredentialField(name="client_id", label="Client ID", help="From indstocks.com -> API Trading -> Access tokens"),
        CredentialField(name="access_token", label="Today's access token", secret=True, required=False,
                        help="Paste a token, or leave blank and log in with MPIN + TOTP"),
        CredentialField(name="mpin", label="MPIN", secret=True, required=False),
        CredentialField(name="totp_secret", label="TOTP secret", secret=True, required=False),
    ]
    setup_steps = ("Enable API trading on indstocks.com and note your client ID.",
                   "Either paste the day's access token, or store your MPIN and log in with a TOTP.")

    def headers(self) -> dict[str, str]:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.session.get("access_token"):
            h["Authorization"] = str(self.session["access_token"])
        return h

    async def login(self, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
        tok = (inputs or {}).get("access_token") or self.credentials.get("access_token")
        if not tok:
            if not self.credentials.get("mpin"):
                raise BrokerAuthError("Paste today's INDstocks access token, or store your MPIN to log in with a TOTP")
            body = await self.request("POST", "https://api.indmoney.com/generate/token",
                                      json={"mpin": self.credentials["mpin"], "totp": resolve_totp(self.credentials, inputs)},
                                      headers={"x-api-key": str(self.credentials.get("client_id", ""))})
            data = body.get("data") or {}
            tok = data.get("token") or data.get("access_token") or body.get("token") or body.get("access_token")
            if not tok:
                raise BrokerAuthError(f"INDmoney login failed: {self.error_message(body)}")
        self.session = {"access_token": tok, "user_id": self.credentials.get("client_id"), "expires_at": day_end_expiry().isoformat()}
        await self.get_profile()  # validates the token
        return self.session

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        body = await self.request(method, path, **kw)
        if isinstance(body, dict) and str(body.get("status", "")).lower() in ("error", "failure"):
            raise BrokerError(f"INDmoney: {self.error_message(body)}")
        return body.get("data", body) if isinstance(body, dict) else body

    async def download_master(self) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        for seg in ("equity", "fno", "mcx"):
            r = await self.http.get(f"/market/instruments?source={seg}", headers=self.headers())
            if r.status_code >= 400:
                raise BrokerError(f"INDmoney master {seg}: HTTP {r.status_code}")
            out[f"{seg}.csv"] = r.content
        return out

    async def place_order(self, req: OrderRequest) -> OrderAck:
        row = self.need(req.symbol)
        ex = req.symbol.split(":", 1)[0]
        base = {"txn_type": req.side.value, "exchange": API_EXCH.get(ex, ex), "segment": SEGMENT.get(ex, "EQUITY"),
                "product": PRODUCT[req.product], "validity": "DAY", "security_id": row.token, "qty": req.quantity,
                "algo_id": ALGO_ID.get(ex, "99999")}
        if req.order_type in (OrderType.SL, OrderType.SL_M):
            limit = req.price if req.order_type == OrderType.SL else round((req.trigger_price or 0) * (1.01 if req.side.value == "BUY" else 0.99), 2)
            d = await self._call("POST", "/smart/order", json={**base, "order_type": "TRIGGER", "trigger_price": req.trigger_price,
                                                               "trigger_limit_price": limit})
        else:
            p = {**base, "order_type": req.order_type.value, "is_amo": False}
            if req.order_type == OrderType.LIMIT:
                p["limit_price"] = req.price
            d = await self._call("POST", "/order", json=p)
        oid = (d or {}).get("order_id") if isinstance(d, dict) else None
        if not oid:
            raise BrokerError("INDmoney did not return an order id")
        return OrderAck(broker_order_id=str(oid), status=OrderStatus.PENDING)

    @staticmethod
    def _seg_of(order_id: str) -> str:
        for prefix, seg in (("EQ-", "EQUITY"), ("DRV-", "DERIVATIVE"), ("COM-", "COMMODITY")):
            if order_id.upper().startswith(prefix):
                return seg
        return "EQUITY"

    async def modify_order(self, broker_order_id: str, req: ModifyRequest, original: Order | None = None) -> OrderAck:
        p: dict[str, Any] = {"segment": self._seg_of(broker_order_id), "order_id": broker_order_id,
                             "qty": req.quantity or (original.quantity if original else 0)}
        if req.price is not None:
            p["limit_price"] = req.price
        await self._call("POST", "/order/modify", json=p)
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.OPEN)

    async def cancel_order(self, broker_order_id: str) -> OrderAck:
        await self._call("POST", "/order/cancel", json={"segment": self._seg_of(broker_order_id), "order_id": broker_order_id})
        return OrderAck(broker_order_id=broker_order_id, status=OrderStatus.CANCELLED)

    def _canon(self, r: dict[str, Any]) -> str:
        return self.from_broker(str(r.get("exchange") or r.get("exchangeSegment") or "NSE"),
                                str(r.get("tradingSymbol") or r.get("trading_symbol") or r.get("name") or ""),
                                token=r.get("security_id") or r.get("securityId"))

    async def get_order_book(self) -> list[Order]:
        rows = await self._call("GET", "/order-book") or []
        return [Order(
            broker_order_id=str(r.get("id") or r.get("orderId")), symbol=self._canon(r),
            side=side_from(r.get("txn_type") or r.get("transactionType")), quantity=as_int(r.get("requested_qty") or r.get("quantity")),
            filled_quantity=as_int(r.get("traded_qty") or r.get("tradedQuantity")), price=num(r.get("requested_price") or r.get("price")),
            trigger_price=num(r.get("sl_trigger_price") or r.get("triggerPrice")), average_price=num(r.get("traded_price") or r.get("tradedPrice")),
            order_type=OrderType.LIMIT if str(r.get("order_type") or r.get("orderType")).upper() == "LIMIT" else OrderType.MARKET,
            product=PRODUCT_REV.get(str(r.get("product") or r.get("productType")).upper(), Product.MIS),
            status=status_from(r.get("status") or r.get("orderStatus")), ts=parse_ts(r.get("created_at") or r.get("updateTime")),
        ) for r in rows]

    async def get_trade_book(self) -> list[Trade]:
        rows = await self._call("GET", "/trade-book") or []
        return [Trade(broker_trade_id=str(r.get("exch_order_id") or f"{r.get('orderId') or r.get('id')}-{i}"),
                      broker_order_id=str(r.get("orderId") or r.get("id")), symbol=self._canon(r),
                      side=side_from(r.get("txn_type") or r.get("transactionType")), quantity=as_int(r.get("tradedQuantity")),
                      price=num(r.get("tradedPrice")), product=PRODUCT_REV.get(str(r.get("product") or "").upper(), Product.MIS),
                      ts=parse_ts(r.get("trade_date"))) for i, r in enumerate(rows)]

    async def get_positions(self) -> list[Position]:
        out = []
        for seg in ("equity", "derivative"):
            d = await self._call("GET", "/portfolio/positions", params={"segment": seg}) or {}
            for r in (d.get("net_positions") if isinstance(d, dict) else d) or []:
                out.append(Position(symbol=self._canon(r), quantity=as_int(r.get("net_qty") or r.get("netQty")),
                                    average_price=num(r.get("avg_price") or r.get("net_avg")),
                                    product=PRODUCT_REV.get(str(r.get("product") or "").upper(), Product.MIS),
                                    realised_pnl=num(r.get("realized_profit")), unrealised_pnl=num(r.get("unrealized_profit")),
                                    broker=self.name))
        return out

    async def get_holdings(self) -> list[Holding]:
        rows = await self._call("GET", "/portfolio/holdings") or []
        return [Holding(symbol=self.from_broker("NSE", str(r.get("trading_symbol") or r.get("symbol") or ""),
                                                token=r.get("security_id")),
                        quantity=as_int(r.get("quantity")), average_price=num(r.get("avg_price")), broker=self.name) for r in rows]

    async def get_funds(self) -> Funds:
        d = await self._call("GET", "/funds") or {}
        det = d.get("detailed_avl_balance") or {}
        avail = num(det.get("eq_cnc") or det.get("total") or d.get("sod_balance"))
        return Funds(available=avail, used=0.0, total=avail)

    async def get_profile(self) -> Profile:
        d = await self._call("GET", "/user/profile") or {}
        return Profile(user_id=str(d.get("user_id") or self.credentials.get("client_id") or ""), name=d.get("name", ""),
                       email=d.get("email"), broker=self.name)
