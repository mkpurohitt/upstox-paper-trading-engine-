"""Login handshakes and order/book round-trips for the brokers added from the OpenAlgo protocol study.

Every broker is exercised against a fake HTTP transport: the test asserts the exact wire format we send (checksums,
headers, field names, units such as paise or MCX lots) and that the broker's answer is normalised correctly.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from tests.test_adapters import Fake, jdata

from broker_gateway.adapters import ADAPTERS
from broker_gateway.base import BrokerAuthError
from broker_gateway.masters import INDEX, MasterRow
from broker_gateway.models import ModifyRequest, Order, OrderRequest, OrderStatus, OrderType, Product, Side

EXP = date.today() + timedelta(days=30)
OPT = f"NFO:NIFTY{EXP.strftime('%d%b%y').upper()}26000CE"
BUY = OrderRequest(symbol="NSE:SBIN", side=Side.BUY, quantity=10, product=Product.MIS, tag="t1")
SELL_OPT = OrderRequest(symbol=OPT, side=Side.SELL, quantity=65, order_type=OrderType.LIMIT, price=80.5, product=Product.NRML)
SL = OrderRequest(symbol="NSE:SBIN", side=Side.SELL, quantity=10, order_type=OrderType.SL, price=790, trigger_price=795)


def seed(broker: str, *, sbin: tuple[str, str, str] = ("SBIN-EQ", "NSE", "3045"), opt: tuple[str, str, str] = ("NIFTYOPT", "NFO", "1002"),
         lot: int = 65) -> None:
    INDEX.put(broker, [MasterRow("NSE:SBIN", "NSE", sbin[0], sbin[1], sbin[2]),
                       MasterRow(OPT, "NFO", opt[0], opt[1], opt[2], lot_size=lot, expiry=EXP, strike=26000, instrument_type="CE"),
                       MasterRow("MCX:CRUDEOIL16DEC26FUT", "MCX", "CRUDEOILFUT", "MCX_FO", "4001", lot_size=100, instrument_type="FUT")])


def body(req) -> dict[str, Any]:
    raw = req.content.decode()
    if raw.startswith("{") or raw.startswith("["):
        return json.loads(raw)
    return {k: v[0] for k, v in parse_qs(raw).items()}


# ------------------------------------------------------------------------------------------------ XTS family
async def test_xts_secret_login_order_and_books():
    seed("iifl", sbin=("SBIN-EQ", "NSECM", "3045"), opt=("NIFTY26000CE", "NSEFO", "40001"))
    f = Fake({
        ("POST", "/interactive/user/session"): {"type": "success", "result": {"token": "XT", "userID": "U1"}},
        ("POST", "/interactive/orders"): {"type": "success", "result": {"AppOrderID": 111}},
        ("GET", "/interactive/orders"): {"type": "success", "result": [
            {"AppOrderID": 111, "ExchangeSegment": "NSEFO", "ExchangeInstrumentID": 40001, "TradingSymbol": "NIFTY26000CE",
             "OrderSide": "SELL", "OrderQuantity": 65, "CumulativeQuantity": 65, "OrderAverageTradedPrice": "80.4",
             "OrderType": "Limit", "ProductType": "NRML", "OrderStatus": "Filled"}]},
        ("GET", "/interactive/portfolio/positions"): {"type": "success", "result": {"positionList": [
            {"ExchangeSegment": "NSECM", "ExchangeInstrumentId": "3045", "TradingSymbol": "SBIN", "ProductType": "MIS",
             "Quantity": "-10", "SellAveragePrice": "800", "RealizedMTM": "0", "UnrealizedMTM": "25"}]}},
        ("GET", "/interactive/user/balance"): {"type": "success", "result": {"BalanceList": [{"limitObject": {"RMSSubLimits": {
            "netMarginAvailable": "50000", "marginUtilized": "1200"}}}]}},
    })
    a = ADAPTERS["iifl"]({"api_key": "AK", "api_secret": "AS"}, transport=f.transport)
    assert a.login_url("s", "http://cb") is None  # secret-key login, no redirect
    await a.login()
    assert jdata_or_json(f.last("POST", "/user/session")) == {"appKey": "AK", "secretKey": "AS", "source": "WebAPI"}
    assert (await a.place_order(SELL_OPT)).broker_order_id == "111"
    req = f.last("POST", "/interactive/orders")
    p = json.loads(req.content)
    assert req.headers["authorization"] == "XT"
    assert (p["exchangeSegment"], p["exchangeInstrumentID"], p["orderType"], p["productType"], p["limitPrice"]) == \
        ("NSEFO", 40001, "LIMIT", "NRML", 80.5)
    o = (await a.get_order_book())[0]
    assert o.symbol == OPT and o.status == OrderStatus.COMPLETE and o.average_price == 80.4 and o.order_type == OrderType.LIMIT
    pos = (await a.get_positions())[0]
    assert pos.symbol == "NSE:SBIN" and pos.quantity == -10 and pos.average_price == 800
    funds = await a.get_funds()
    assert funds.available == 50000 and funds.used == 1200


def jdata_or_json(req) -> dict[str, Any]:
    return json.loads(req.content)


async def test_xts_thirdparty_login_variants():
    f = Fake({("POST", "/interactive/user/session"): {"type": "success", "result": {"token": "CT", "userID": "C1"}}})
    a = ADAPTERS["compositedge"]({"api_key": "AK", "api_secret": "AS"}, transport=f.transport)
    url = a.login_url("st", "https://app/cb")
    assert url.startswith("https://xts.compositedge.com/interactive/thirdparty?appKey=AK&returnURL=") and "state%3Dst" in url
    await a.oauth_callback({"session": json.dumps({"accessToken": "ACC"})}, "https://app/cb")
    assert json.loads(f.last("POST", "/user/session").content)["accessToken"] == "ACC" and a.session["access_token"] == "CT"
    r = ADAPTERS["rmoney"]({"api_key": "AK", "api_secret": "AS"})
    await r.oauth_callback({"session": json.dumps(json.dumps({"token": "RT", "userID": "R1"}))}, "x")
    assert r.session["access_token"] == "RT"
    g = ADAPTERS["xts"]({"host": "https://xts.example.in/interactive", "api_key": "k", "api_secret": "s"})
    assert g.base_url == "https://xts.example.in"


# ------------------------------------------------------------------------------------------------ Noren family
async def test_noren_variants_auth_styles():
    seed("zebu", sbin=("SBIN-EQ", "NSE", "3045"))
    f = Fake({("POST", "/NorenWClientAPI/GenAcsTok"): {"stat": "Ok", "access_token": "ZT"},
              ("POST", "/NorenWClientAPI/PlaceOrder"): {"stat": "Ok", "norenordno": "Z1"}})
    z = ADAPTERS["zebu"]({"client_id": "CID", "api_secret": "SEC", "user_id": "U9"}, transport=f.transport)
    assert z.login_url("s", "http://cb").startswith("https://go.mynt.in/OAuthlogin/authorize/oauth?client_id=CID")
    await z.oauth_callback({"code": "C0"}, "http://cb")
    assert jdata(f.last("POST", "/GenAcsTok"))["checksum"] == hashlib.sha256(b"CIDSECC0").hexdigest()
    await z.place_order(BUY)
    req = f.last("POST", "/PlaceOrder")
    assert req.headers["Authorization"] == "Bearer ZT" and jdata(req)["tsym"] == "SBIN-EQ" and jdata(req)["uid"] == "U9"

    seed("flattrade")
    f2 = Fake({("POST", "/trade/apitoken"): {"stat": "Ok", "token": "FT", "client": "FC1"},
               ("POST", "/PiConnectAPI/PlaceOrder"): {"stat": "Ok", "norenordno": "F1"},
               ("POST", "/PiConnectAPI/OrderBook"): {"stat": "Not_Ok", "emsg": "Error Occurred : 5 \"no data\""}})
    fl = ADAPTERS["flattrade"]({"api_key": "KEY", "api_secret": "SEC", "user_id": "FC1"}, transport=f2.transport)
    assert fl.login_url("s", "x") == "https://auth.flattrade.in/?app_key=KEY"
    await fl.oauth_callback({"code": "RC", "client": "FC1"}, "x")
    assert json.loads(f2.last("POST", "/trade/apitoken").content)["api_secret"] == hashlib.sha256(b"KEYRCSEC").hexdigest()
    await fl.place_order(BUY)
    raw = f2.last("POST", "/PiConnectAPI/PlaceOrder").content.decode()
    assert raw.endswith("&jKey=FT") and "Authorization" not in f2.last("POST", "/PiConnectAPI/PlaceOrder").headers
    assert await fl.get_order_book() == []

    t = ADAPTERS["tradesmart"]({"client_id": "C", "api_secret": "S", "user_id": "U"})
    assert t.api_root == "/NorenWClientAPIv2"


# ------------------------------------------------------------------------------------------------ token / TOTP brokers
async def test_groww_checksum_login_and_segments():
    seed("groww", sbin=("SBIN", "NSE|CASH", "3045"), opt=("NIFTY26000CE", "NSE|FNO", "1002"))
    f = Fake({("POST", "/v1/token/api/access"): {"token": "GT", "isActive": True},
              ("POST", "/v1/order/create"): {"status": "SUCCESS", "payload": {"groww_order_id": "G1", "order_status": "OPEN"}},
              ("GET", "/v1/order/list"): {"status": "SUCCESS", "payload": {"order_list": [
                  {"groww_order_id": "G1", "trading_symbol": "SBIN", "exchange": "NSE", "segment": "CASH", "transaction_type": "BUY",
                   "quantity": 10, "filled_quantity": 10, "average_fill_price": 801.2, "order_type": "MARKET", "product": "MIS",
                   "order_status": "EXECUTED"}]}}})
    a = ADAPTERS["groww"]({"api_key": "GK", "api_secret": "GS"}, transport=f.transport)
    await a.login()
    req = f.last("POST", "/v1/token/api/access")
    p = json.loads(req.content)
    assert req.headers["Authorization"] == "Bearer GK" and p["checksum"] == hashlib.sha256(f"GS{p['timestamp']}".encode()).hexdigest()
    await a.place_order(SELL_OPT)
    p = json.loads(f.last("POST", "/v1/order/create").content)
    assert (p["exchange"], p["segment"], p["trading_symbol"], p["order_type"]) == ("NSE", "FNO", "NIFTY26000CE", "LIMIT")
    orders = await a.get_order_book()
    assert orders[0].symbol == "NSE:SBIN" and orders[0].status == OrderStatus.COMPLETE


async def test_motilal_lots_and_password_hash():
    seed("motilal", opt=("NIFTY 26000 CE", "NSEFO", "1002"))
    f = Fake({("POST", "/rest/login/v7/authdirectapi"): {"status": "SUCCESS", "AuthToken": "MT"},
              ("POST", "/rest/trans/v2/placeorder"): {"status": "SUCCESS", "data": {"uniqueorderid": "M1"}}})
    a = ADAPTERS["motilal"]({"client_id": "C1", "api_key": "AK", "password": "pw", "dob": "01/01/1990", "totp_secret": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"},
                            transport=f.transport)
    await a.login()
    p = json.loads(f.last("POST", "/authdirectapi").content)
    assert p["password"] == hashlib.sha256(b"pwAK").hexdigest() and p["2FA"] == "01/01/1990" and len(p["totp"]) == 6
    await a.place_order(SELL_OPT.model_copy(update={"quantity": 130}))
    req = f.last("POST", "/placeorder")
    p = json.loads(req.content)
    assert p["quantityinlot"] == 2 and p["exchange"] == "NSEFO" and p["producttype"] == "NORMAL" and req.headers["Authorization"] == "MT"
    from broker_gateway.base import BrokerError

    with pytest.raises(BrokerError, match="lot size"):
        await a.place_order(SELL_OPT.model_copy(update={"quantity": 100}))


async def test_definedge_two_step_otp():
    f = Fake({("GET", "/login/TOKEN"): {"otp_token": "OTK", "message": "OTP sent"},
              ("POST", "/dsbpkc/token"): {"stat": "Ok", "api_session_key": "DK", "susertoken": "FEED", "uid": "D1"},
              ("POST", "/dart/v1/placeorder"): {"status": "SUCCESS", "order_id": "D-1"}})
    a = ADAPTERS["definedge"]({"api_token": "TOKEN", "api_secret": "SEC"}, transport=f.transport)
    pending = await a.request_otp()
    assert pending["otp_token"] == "OTK" and f.last("GET", "/login/TOKEN").headers["api_secret"] == "SEC"
    await a.login({"otp": "123456", "otp_token": "OTK"})
    assert json.loads(f.last("POST", "/token").content)["ac"] == hashlib.sha256(b"OTK123456SEC").hexdigest()
    seed("definedge")
    await a.place_order(BUY)
    req = f.last("POST", "/placeorder")
    p = json.loads(req.content)
    assert req.headers["Authorization"] == "DK" and p["algo_id"] == "99999" and p["product_type"] == "INTRADAY" and p["price"] == "0"


async def test_sahi_and_nubra_send_paise():
    seed("sahi", sbin=("SBIN", "NSE", "S1"))
    f = Fake({("POST", "/api/v1/apikeys/token"): {"access_token": "ST"},
              ("POST", "/v1/orders"): {"data": {"order_id": "SO1"}},
              ("GET", "/v1/orders"): {"data": [{"order_id": "SO1", "exchange_segment": "NSE", "symbol": "SBIN", "txn_type": "S", "qty": 10,
                                                "filled_qty": 0, "price": 79000, "trigger_price": 79500, "order_type": "SL-LMT",
                                                "product": "I", "status": "TRIGGER_PENDING"}]}})
    a = ADAPTERS["sahi"]({"api_key": "K", "api_secret": "S", "totp_secret": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"}, transport=f.transport)
    await a.login()
    await a.place_order(SL)
    p = json.loads(f.last("POST", "/v1/orders").content)
    assert p["price"] == 79000 and p["trigger_price"] == 79500 and p["txn_type"] == "S" and p["order_type"] == "SL-LMT"
    o = (await a.get_order_book())[0]
    assert o.price == 790.0 and o.trigger_price == 795.0 and o.status == OrderStatus.TRIGGER_PENDING

    seed("nubra", sbin=("SBIN", "NSE", "777"))
    f2 = Fake({("POST", "/totp/login"): {"auth_token": "A1"}, ("POST", "/verifypin"): {"session_token": "S1"},
               ("POST", "/sentinel/orders/create"): {"orders": [{"intentOrderId": 9}]}})
    n = ADAPTERS["nubra"]({"phone": "9999999999", "mpin": "1234", "totp_secret": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"}, transport=f2.transport)
    await n.login()
    assert f2.last("POST", "/verifypin").headers["Authorization"] == "Bearer A1"
    assert (await n.place_order(SL)).broker_order_id == "9"
    item = json.loads(f2.last("POST", "/sentinel/orders/create").content)["orders"][0]
    assert item["refId"] == 777 and item["entryPrice"] == 79000
    assert item["entryConfig"] == {"triggers": {"ltp": {"atOrBelow": {"value": 79500}}}}


# ------------------------------------------------------------------------------------------------ OAuth-style brokers
async def test_oauth_exchanges_with_checksums():
    # IIFL Capital
    f = Fake({("POST", "/getusersession"): {"userSession": "IS"}})
    a = ADAPTERS["iiflcapital"]({"client_id": "C1", "api_key": "AK", "api_secret": "SEC"}, transport=f.transport)
    assert "appkey=AK" in a.login_url("st", "https://app/cb")
    await a.oauth_callback({"authCode": "AC", "clientId": "C1"}, "https://app/cb")
    assert json.loads(f.last("POST", "/getusersession").content)["checkSum"] == hashlib.sha256(b"C1ACSEC").hexdigest()
    # Rupeezy
    f = Fake({("POST", "/v2/user/session"): {"data": {"access_token": "RT"}}})
    a = ADAPTERS["rupeezy"]({"application_id": "APP", "api_key": "KEY"}, transport=f.transport)
    await a.oauth_callback({"auth": "AU"}, "x")
    req = f.last("POST", "/user/session")
    assert json.loads(req.content)["checksum"] == hashlib.sha256(b"APPAUKEY").hexdigest() and req.headers["x-api-key"] == "KEY"
    # Arrow
    f = Fake({("POST", "/auth/app/authenticate-token"): {"status": "success", "data": {"token": "AT"}}})
    a = ADAPTERS["arrow"]({"app_id": "ID", "api_secret": "SEC"}, transport=f.transport)
    await a.oauth_callback({"request-token": "RQ"}, "x")
    assert json.loads(f.last("POST", "/authenticate-token").content)["checkSum"] == hashlib.sha256(b"ID:SEC:RQ").hexdigest()
    # Paytm Money
    f = Fake({("POST", "/accounts/v2/gettoken"): {"access_token": "PT", "public_access_token": "PUB"}})
    a = ADAPTERS["paytm"]({"api_key": "K", "api_secret": "S"}, transport=f.transport)
    assert "apiKey=K" in a.login_url("st", "x")
    await a.oauth_callback({"requestToken": "RQ"}, "x")
    assert a.headers()["x-jwt-token"] == "PT"
    # HDFC Sky: request-token exchange; client id from the JWT sub claim
    import base64 as b64

    jwt = "x." + b64.urlsafe_b64encode(json.dumps({"sub": "HC1"}).encode()).decode().rstrip("=") + ".y"
    f = Fake({("POST", "/oapi/v1/access-token"): {"accessToken": jwt}})
    a = ADAPTERS["hdfcsky"]({"api_key": "K", "api_secret": "S"}, transport=f.transport)
    await a.oauth_callback({"request_token": "RQ"}, "x")
    assert a.client_id == "HC1" and json.loads(f.last("POST", "/access-token").content) == {"apiSecret": "S"}


async def test_oapi_family_orders_and_pocketful_oauth():
    seed("pocketful", sbin=("SBIN", "NSE", "3045"))
    f = Fake({("POST", "/oauth2/token"): {"access_token": "PK"},
              ("GET", "/api/v1/user/trading_info"): {"data": {"client_id": "PC1"}},
              ("POST", "/api/v1/orders"): {"data": {"oms_order_id": "P1"}},
              ("DELETE", "/api/v1/orders/P1"): {"status": "success"}})
    a = ADAPTERS["pocketful"]({"api_key": "CID", "api_secret": "SEC"}, transport=f.transport)
    assert "/oauth2/auth?client_id=CID" in a.login_url("st", "https://app/cb")
    await a.oauth_callback({"code": "CODE"}, "https://app/cb")
    assert f.last("POST", "/oauth2/token").headers["Authorization"].startswith("Basic ")
    assert a.client_id == "PC1"
    await a.place_order(BUY)
    p = json.loads(f.last("POST", "/api/v1/orders").content)
    assert (p["instrument_token"], p["client_id"], p["order_side"], p["product"]) == ("3045", "PC1", "BUY", "MIS")
    await a.cancel_order("P1")
    assert "client_id=PC1" in str(f.last("DELETE", "/api/v1/orders/P1").url)


async def test_remaining_brokers_place_orders():
    """One placement each for the brokers not covered above, asserting the identifying fields of their payloads."""
    cases: list[tuple[str, dict[str, Any], dict[str, Any], tuple[str, str], dict[str, Any], Any]] = [
        ("samco", {"api_key": "k", "api_secret": "s"}, {"access_token": "T"}, ("POST", "/order/placeOrder"),
         {"status": "Success", "orderNumber": "S1"}, lambda p: p["orderType"] == "MKT" and p["marketProtection"] in ("2", "1", "0.5")),
        ("mstock", {"client_id": "c", "api_key": "k", "password": "p"}, {"access_token": "T"}, ("POST", "/orders/regular"),
         {"status": True, "data": {"orderid": "M1"}}, lambda p: p["producttype"] == "INTRADAY" and p["symboltoken"] == "3045"),
        ("firstock", {"user_id": "U", "password": "p", "vendor_code": "v", "api_key": "k"}, {"access_token": "T"},
         ("POST", "/V1/placeOrder"), {"status": "success", "data": {"orderNumber": "F1"}},
         lambda p: p["jKey"] == "T" and p["userId"] == "U" and p["priceType"] == "MKT"),
        ("tradejini", {"api_key": "k", "password": "p"}, {"access_token": "T"}, ("POST", "/api/oms/place-order"),
         {"s": "ok", "d": {"orderId": "TJ1"}}, lambda p: p["symId"] == "SBIN-EQ" and p["type"] == "market" and p["side"] == "buy"),
        ("indmoney", {"client_id": "c"}, {"access_token": "T"}, ("POST", "/order"), {"data": {"order_id": "EQ-1"}},
         lambda p: p["segment"] == "EQUITY" and p["security_id"] == "3045" and p["algo_id"] == "99999"),
        ("nuvama", {"api_key": "k", "api_secret": "s"}, {"access_token": "T", "account_id": "ACC"},
         ("POST", "/trade/placetrade/v1/ACC/"), {"data": {"oid": "N1"}}, lambda p: p["trdSym"] == "SBIN-EQ" and p["sym"] == "3045"),
        ("rupeezy", {"application_id": "a", "api_key": "k"}, {"access_token": "T"}, ("POST", "/v2/trading/orders/regular"),
         {"data": {"orderId": "R1"}}, lambda p: p["variety"] == "RL-MKT" and p["token"] == 3045 and p["exchange"] == "NSE"),
        ("arrow", {"app_id": "a", "api_secret": "s"}, {"access_token": "T"}, ("POST", "/order/regular"),
         {"data": {"orderNo": "A1"}}, lambda p: p["order"] == "MKT" and p["transactionType"] == "B"),
        ("iiflcapital", {"client_id": "c", "api_key": "k", "api_secret": "s"}, {"access_token": "T"}, ("POST", "/orders"),
         {"result": [{"brokerOrderId": "I1"}]}, lambda p: p[0]["instrumentId"] == "3045" and p[0]["exchange"] == "NSEEQ"),
        ("paytm", {"api_key": "k", "api_secret": "s"}, {"access_token": "T"}, ("POST", "/orders/v1/place/regular"),
         {"data": [{"order_no": "PM1"}]}, lambda p: p["segment"] == "E" and p["security_id"] == "3045" and p["product"] == "I"),
        ("hdfcsecurities", {"api_key": "k", "api_secret": "s"}, {"access_token": "T", "client_id": "H1"},
         ("POST", "/oapi/v1/orders/regular"), {"data": {"oms_order_id": "HS1"}}, lambda p: p["client_id"] == "H1"),
        ("dhan_sandbox", {"client_id": "100", "access_token": "TOK"}, {"access_token": "TOK"}, ("POST", "/v2/orders"),
         {"orderId": "DS1", "orderStatus": "PENDING"}, lambda p: p["securityId"] == "3045"),
    ]
    for name, creds, sess, route, resp, check in cases:
        seed(name)
        f = Fake({route: resp})
        a = ADAPTERS[name](creds, sess, transport=f.transport)
        ack = await a.place_order(BUY)
        assert ack.broker_order_id, name
        assert check(body(f.last(*route))), (name, body(f.last(*route)))


async def test_zerodha_mcx_quantity_in_lots_and_market_protection():
    from tests.test_adapters import form

    f = Fake({("POST", "/orders/regular"): {"data": {"order_id": "1"}}})
    a = ADAPTERS["zerodha"]({"api_key": "K", "api_secret": "S"}, {"access_token": "X"}, transport=f.transport)
    await a.place_order(OrderRequest(symbol="MCX:CRUDEOIL16DEC26FUT", side=Side.BUY, quantity=200, product=Product.NRML))
    p = form(f.last("POST", "/orders/regular"))
    assert p["quantity"] == "2" and p["market_protection"] == "-1"
    await a.place_order(BUY)
    assert form(f.last("POST", "/orders/regular"))["market_protection"] == "-1"  # equity market orders too


async def test_master_required_brokers_refuse_unknown_symbols():
    from broker_gateway.base import BrokerError

    INDEX.clear("angel")
    a = ADAPTERS["iifl"]({"api_key": "k", "api_secret": "s"}, {"access_token": "T"}, transport=Fake({}).transport)
    INDEX.clear("iifl")
    with pytest.raises(BrokerError, match="instrument master"):
        await a.place_order(BUY)


async def test_modify_and_cancel_paths():
    seed("rupeezy", sbin=("SBIN", "NSE_EQ", "3045"))
    f = Fake({("PUT", "/v2/trading/orders/regular/R9"): {"status": "success"},
              ("DELETE", "/v2/trading/orders/regular/R9"): {"status": "success"}})
    a = ADAPTERS["rupeezy"]({"application_id": "a", "api_key": "k"}, {"access_token": "T"}, transport=f.transport)
    original = Order(broker_order_id="R9", symbol="NSE:SBIN", side=Side.BUY, quantity=10, order_type=OrderType.LIMIT, price=800)
    await a.modify_order("R9", ModifyRequest(price=805), original)
    p = json.loads(f.last("PUT", "/R9").content)
    assert p["price"] == 805 and p["variety"] == "RL"
    assert (await a.cancel_order("R9")).status == OrderStatus.CANCELLED


@pytest.mark.parametrize("name", sorted(ADAPTERS))
async def test_every_adapter_refuses_account_calls_without_a_session(name):
    """No unauthenticated request ever reaches a broker: account calls raise "Not logged in" first."""
    cls = ADAPTERS[name]
    creds = {f.name: "x" * 12 for f in cls.credential_fields} | {"host": "https://example.invalid"}
    sent: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        sent.append(str(req.url))
        return httpx.Response(200, json={})

    a = cls(creds, {}, transport=httpx.MockTransport(handler))
    for fn in ("get_profile", "get_funds", "get_positions", "get_holdings", "get_order_book", "get_trade_book"):
        with pytest.raises(BrokerAuthError, match="Not logged in"):
            await getattr(a, fn)()
    with pytest.raises(BrokerAuthError):
        await a.cancel_order("1")
    assert sent == []
    await a.close()


def test_generic_hosts_https_only_except_local_dev(monkeypatch):
    from broker_gateway.base import BrokerError

    xts, noren = ADAPTERS["xts"], ADAPTERS["noren"]
    assert xts({"host": "https://xts.example.com/interactive/"}).base_url == "https://xts.example.com"
    assert noren({"host": "https://api.example.com"}).base_url == "https://api.example.com"
    for bad in ("http://xts.example.com", "ftp://x", "", "xts.example.com"):
        with pytest.raises(BrokerError, match="https://"):
            _ = xts({"host": bad}).base_url
    assert xts({"host": "http://127.0.0.1:9911"}).base_url == "http://127.0.0.1:9911"  # simulator in development
    import types

    import algo_common.settings as settings_mod

    monkeypatch.setattr(settings_mod, "get_settings", lambda: types.SimpleNamespace(environment="production"))
    with pytest.raises(BrokerError):
        _ = xts({"host": "http://127.0.0.1:9911"}).base_url
