"""External order API (OpenAlgo-compatible shapes), API-key management, the approval queue and broker connection routes."""

from __future__ import annotations

import time
import uuid

import pyotp
from tests.conftest import register


def _user(client) -> dict[str, str]:
    tok = register(client, f"api-{uuid.uuid4().hex[:8]}@example.com")
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _key(client, h, **kw) -> str:
    r = client.post("/api/account/api-keys", json={"name": "tv", **kw}, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["key"].startswith("ak_") and body["prefix"] == body["key"][:10]
    return body["key"]


def test_paper_key_full_order_lifecycle(client):
    h = _user(client)
    key = _key(client, h)
    listed = client.get("/api/account/api-keys", headers=h).json()
    assert listed[0]["key"] is None and listed[0]["mode"] == "paper"  # plaintext is shown once only

    assert client.post("/api/v1/ping", json={"apikey": key}).json()["data"] == {"message": "pong", "broker": "paper", "mode": "paper"}
    r = client.post("/api/v1/placeorder", json={"apikey": key, "strategy": "TV Breakout", "exchange": "nse", "symbol": "infy",
                                                "action": "buy", "quantity": "5", "pricetype": "MARKET", "product": "MIS"})
    assert r.status_code == 200 and r.json()["status"] == "success", r.text
    oid = r.json()["orderid"]
    st = client.post("/api/v1/orderstatus", json={"apikey": key, "orderid": oid}).json()["data"]
    assert st["symbol"] == "INFY" and st["exchange"] == "NSE" and st["order_status"] == "complete" and st["quantity"] == 5

    # the order went through the normal router: risk engine, Algo-ID, audit, tag = strategy
    orders = client.get("/api/orders", params={"mode": "paper"}, headers=h).json()
    assert orders[0]["tag"] == "TV Breakout" and orders[0]["algo_id"]
    assert "order.place" in {a["action"] for a in client.get("/api/risk/audit", headers=h).json()}

    book = client.post("/api/v1/positionbook", json={"apikey": key}).json()["data"]
    assert book[0]["symbol"] == "INFY" and book[0]["quantity"] == "5"
    assert client.post("/api/v1/openposition", json={"apikey": key, "exchange": "NSE", "symbol": "INFY",
                                                     "product": "MIS"}).json()["quantity"] == "5"
    assert float(client.post("/api/v1/funds", json={"apikey": key}).json()["data"]["utiliseddebits"]) > 0
    assert client.post("/api/v1/orderbook", json={"apikey": key}).json()["data"]["orders"][0]["orderid"] == oid
    assert client.post("/api/v1/tradebook", json={"apikey": key}).json()["status"] == "success"
    assert client.post("/api/v1/holdings", json={"apikey": key}).json()["status"] == "success"

    # smart order: trade only the difference to the target position
    r = client.post("/api/v1/placesmartorder", json={"apikey": key, "exchange": "NSE", "symbol": "INFY", "action": "BUY",
                                                     "quantity": 0, "position_size": 2, "product": "MIS"}).json()
    assert r["status"] == "success" and r["position_before"] == 5 and r["position_after"] == 2
    assert client.post("/api/v1/openposition", json={"apikey": key, "exchange": "NSE", "symbol": "INFY"}).json()["quantity"] == "2"
    r = client.post("/api/v1/placesmartorder", json={"apikey": key, "exchange": "NSE", "symbol": "INFY", "action": "BUY",
                                                     "quantity": 0, "position_size": 2}).json()
    assert r["status"] == "success" and "no action" in r["message"]

    # split + basket
    r = client.post("/api/v1/splitorder", json={"apikey": key, "exchange": "NSE", "symbol": "TCS", "action": "BUY",
                                                "quantity": 7, "splitsize": 3}).json()
    assert [x["quantity"] for x in r["results"]] == [3, 3, 1] and all(x["status"] == "success" for x in r["results"])
    r = client.post("/api/v1/basketorder", json={"apikey": key, "orders": [
        {"exchange": "NSE", "symbol": "SBIN", "action": "SELL", "quantity": 1},
        {"exchange": "NSE", "symbol": "SBIN", "action": "BUY", "quantity": 2},
    ]}).json()
    assert [x["status"] for x in r["results"]] == ["success", "success"]

    # resting limit order (10% under the market: inside the risk engine's 20% fat-finger band): modify, cancel
    sbin = client.post("/api/v1/orderstatus", json={"apikey": key, "orderid": r["results"][1]["orderid"]}).json()["data"]
    low = round(sbin["average_price"] * 0.9, 1)
    r = client.post("/api/v1/placeorder", json={"apikey": key, "exchange": "NSE", "symbol": "SBIN", "action": "BUY",
                                                "quantity": 1, "pricetype": "LIMIT", "price": low}).json()
    lid = r["orderid"]
    assert client.post("/api/v1/orderstatus", json={"apikey": key, "orderid": lid}).json()["data"]["order_status"] == "open"
    r = client.post("/api/v1/modifyorder", json={"apikey": key, "orderid": lid, "pricetype": "LIMIT", "price": low - 1, "quantity": 1})
    assert r.json()["status"] == "success", r.text
    assert client.post("/api/v1/cancelorder", json={"apikey": key, "orderid": lid}).json()["status"] == "success"
    assert client.post("/api/v1/cancelorder", json={"apikey": key, "orderid": lid}).json()["status"] == "error"
    time.sleep(1.1)  # the SEBI per-second order cap (8/s on NSE) is enforced on API orders too
    r = client.post("/api/v1/placeorder", json={"apikey": key, "exchange": "NSE", "symbol": "SBIN", "action": "BUY", "quantity": 1,
                                                "pricetype": "LIMIT", "price": low})
    assert r.json()["status"] == "success", r.text
    assert client.post("/api/v1/cancelallorder", json={"apikey": key}).json()["canceled_orders"] == 1

    r = client.post("/api/v1/closeposition", json={"apikey": key, "strategy": "eod"}).json()
    assert r["status"] == "success"
    assert all(p["quantity"] == "0" for p in client.post("/api/v1/positionbook", json={"apikey": key}).json()["data"])


def test_validation_auth_and_isolation(client):
    h = _user(client)
    key = _key(client, h)
    r = client.post("/api/v1/placeorder", json={"apikey": "ak_nope_nope_nope", "exchange": "NSE", "symbol": "INFY",
                                                "action": "BUY", "quantity": 1})
    assert r.status_code == 403 and r.json() == {"status": "error", "message": "Invalid API key"}
    bad = [({"exchange": "NYSE"}, "Unsupported exchange"), ({"action": "HOLD"}, "action must be"),
           ({"pricetype": "LIMIT"}, "need a price"), ({"quantity": 0}, "quantity"), ({"pricetype": "ICEBERG"}, "pricetype")]
    for patch, msg in bad:
        body = {"apikey": key, "exchange": "NSE", "symbol": "INFY", "action": "BUY", "quantity": 1, **patch}
        r = client.post("/api/v1/placeorder", json=body)
        assert r.status_code == 400 and msg in r.json()["message"], (patch, r.text)
    assert client.post("/api/v1/placeorder", content=b"not json").status_code == 400
    # header auth works too
    r = client.post("/api/v1/ping", json={}, headers={"X-API-Key": key})
    assert r.json()["status"] == "success"
    # risk engine still applies
    r = client.post("/api/v1/placeorder", json={"apikey": key, "exchange": "NSE", "symbol": "INFY", "action": "BUY",
                                                "quantity": 99999})
    assert r.status_code == 409 and "risk engine" in r.json()["message"]

    # another user's key cannot see or cancel this user's orders
    oid = client.post("/api/v1/placeorder", json={"apikey": key, "exchange": "NSE", "symbol": "SBIN", "action": "BUY",
                                                  "quantity": 1}).json()["orderid"]
    other = _key(client, _user(client))
    assert client.post("/api/v1/cancelorder", json={"apikey": other, "orderid": oid}).status_code == 404

    # IP allow-list (X-Forwarded-For is only believed from a private peer, and only its last hop)
    locked = _key(client, h, allowed_ips=["203.0.113.7"])
    assert client.post("/api/v1/ping", json={"apikey": locked}).status_code == 403
    ok = client.post("/api/v1/ping", json={"apikey": locked}, headers={"X-Forwarded-For": "198.51.100.1, 203.0.113.7"})
    assert ok.status_code == 200
    spoof = client.post("/api/v1/ping", json={"apikey": locked}, headers={"X-Forwarded-For": "203.0.113.7, 198.51.100.1"})
    assert spoof.status_code == 403

    # revoke
    kid = next(k["id"] for k in client.get("/api/account/api-keys", headers=h).json() if k["prefix"] == key[:10])
    assert client.delete(f"/api/account/api-keys/{kid}", headers=h).status_code == 200
    assert client.post("/api/v1/ping", json={"apikey": key}).status_code == 403


def test_live_key_needs_fresh_2fa_and_approval_queue(client):
    h = _user(client)
    r = client.post("/api/account/api-keys", json={"mode": "live"}, headers=h)
    assert r.status_code == 403 and "two-factor" in r.json()["detail"].lower()
    setup = client.post("/api/auth/2fa/setup", headers=h).json()
    client.post("/api/auth/2fa/enable", headers=h, json={"code": pyotp.TOTP(setup["secret"]).now()})
    r = client.post("/api/account/api-keys", json={"mode": "live", "totp_code": "000000"}, headers=h)
    assert r.status_code == 401

    # semi-automatic: orders wait in the action centre
    key = _key(client, h, require_approval=True)
    r = client.post("/api/v1/placeorder", json={"apikey": key, "exchange": "NSE", "symbol": "INFY", "action": "BUY",
                                                "quantity": 3}).json()
    assert r["status"] == "success" and r["orderid"].startswith("PENDING-")
    assert client.get("/api/orders", params={"mode": "paper"}, headers=h).json() == []
    pending = client.get("/api/account/pending-orders", headers=h).json()
    assert len(pending) == 1 and pending[0]["payload"]["symbol"] == "INFY" and "apikey" not in pending[0]["payload"]
    assert any(n["kind"] == "approval" for n in client.get("/api/notifications", headers=h).json()["items"])
    done = client.post(f"/api/account/pending-orders/{pending[0]['id']}/approve", headers=h).json()
    assert done["status"] == "approved" and done["result"]["orderid"]
    assert client.post(f"/api/account/pending-orders/{pending[0]['id']}/approve", headers=h).status_code == 409
    assert client.get("/api/orders", params={"mode": "paper"}, headers=h).json()[0]["quantity"] == 3

    client.post("/api/v1/basketorder", json={"apikey": key, "orders": [{"exchange": "NSE", "symbol": "TCS", "action": "BUY",
                                                                       "quantity": 1}]})
    p2 = client.get("/api/account/pending-orders", headers=h).json()[0]
    assert client.post(f"/api/account/pending-orders/{p2['id']}/reject", headers=h).json()["status"] == "rejected"
    assert len(client.get("/api/account/pending-orders", params={"status": "all"}, headers=h).json()) == 2

    # personal-data export includes keys (never the hash) and the queue
    export = client.get("/api/account/export", headers=h).json()
    assert export["api_keys"] and "key_hash" not in export["api_keys"][0] and len(export["pending_orders"]) == 2


def test_broker_catalog_and_connection_tools(client):
    h = _user(client)
    cat = client.get("/api/brokers/catalog", headers=h).json()
    names = {b["name"] for b in cat}
    assert len(cat) >= 40
    assert {"zerodha", "upstox", "angel", "dhan", "fyers", "shoonya", "flattrade", "iifl", "fivepaisaxts", "groww",
            "motilal", "kotak", "icici", "definedge", "pocketful", "nuvama"} <= names
    xts = [b for b in cat if "XTS" in b["family"]]
    assert len(xts) >= 7 and all(b["setup_steps"] for b in cat)
    assert any(b["otp_login"] for b in cat) and any(b["generic"] for b in cat) and any(b["sandbox"] for b in cat)

    r = client.post("/api/brokers/connections", json={"broker": "shoonya", "credentials": {
        "user_id": "FA1", "client_id": "FA1_U", "api_secret": "secret"}}, headers=h)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    st = client.get(f"/api/brokers/connections/{cid}/master", headers=h).json()
    assert st["broker"] == "shoonya" and st["available"] is True and st["rows"] == 0 and st["fresh"] is False
    assert client.get(f"/api/brokers/connections/{cid}/instruments", params={"q": ""}, headers=h).json() == []
    t = client.post(f"/api/brokers/connections/{cid}/test", headers=h).json()
    assert t["ok"] is False and "Not logged in" in t["error"]
    assert client.get(f"/api/brokers/connections/{cid}/book/nonsense", headers=h).status_code == 404
    assert client.post(f"/api/brokers/connections/{cid}/otp", headers=h).status_code == 400  # OAuth broker, not SMS OTP

    # a live key pinned to this account is revoked when the account is disconnected
    setup = client.post("/api/auth/2fa/setup", headers=h).json()
    client.post("/api/auth/2fa/enable", headers=h, json={"code": pyotp.TOTP(setup["secret"]).now()})
    code = pyotp.TOTP(setup["secret"]).at(int(time.time()) + 30)  # the next step: the enable code cannot be replayed
    r = client.post("/api/account/api-keys", json={"mode": "live", "connection_id": cid, "totp_code": code}, headers=h)
    assert r.status_code == 201, r.text
    assert client.delete(f"/api/brokers/connections/{cid}", headers=h).status_code == 200
    k = client.get("/api/account/api-keys", headers=h).json()[0]
    assert k["revoked_at"] is not None and k["connection_id"] is None


def test_live_unlock_window(client):
    h = _user(client)
    assert client.post("/api/orders/live-unlock", json={"totp_code": "123456"}, headers=h).status_code == 403  # no 2FA
    setup = client.post("/api/auth/2fa/setup", headers=h).json()
    client.post("/api/auth/2fa/enable", headers=h, json={"code": pyotp.TOTP(setup["secret"]).now()})
    assert client.get("/api/orders/live-unlock", headers=h).json() == {"unlocked": False, "seconds": 0}
    # without an unlock or code a live order is refused before any broker is contacted
    r = client.post("/api/orders", json={"symbol": "NSE:INFY", "side": "BUY", "quantity": 1, "mode": "live"}, headers=h)
    assert r.status_code == 401
    assert client.post("/api/orders/live-unlock", json={"totp_code": "000000"}, headers=h).status_code == 401
    code = pyotp.TOTP(setup["secret"]).at(int(time.time()) + 30)
    assert client.post("/api/orders/live-unlock", json={"totp_code": code}, headers=h).json()["unlocked"] is True
    st = client.get("/api/orders/live-unlock", headers=h).json()
    assert st["unlocked"] and 890 <= st["seconds"] <= 900
    # unlocked: the order now reaches the broker step (no broker connected -> a clear error, not a 2FA prompt)
    r = client.post("/api/orders", json={"symbol": "NSE:INFY", "side": "BUY", "quantity": 1, "mode": "live"}, headers=h)
    assert r.status_code not in (401, 403) and "broker" in r.text.lower()
    assert client.post("/api/orders/live-lock", headers=h).json() == {"unlocked": False}
    assert client.post("/api/orders", json={"symbol": "NSE:INFY", "side": "BUY", "quantity": 1, "mode": "live"},
                       headers=h).status_code == 401


def test_external_api_is_limited_per_key_not_per_ip(client, monkeypatch):
    from app.core import middleware
    from app.routes import external

    h = _user(client)
    key = _key(client, h)

    async def deny(self, ident):
        return False, 0

    # the global per-IP limiter does not apply to /api/v1 (webhook senders share IPs) ...
    monkeypatch.setattr(middleware.SlidingWindowLimiter, "hit", deny)
    assert client.get("/api/brokers/catalog", headers=h).json()["error"]["code"] == "rate_limited"
    monkeypatch.undo()
    monkeypatch.setattr(external, "_limiter", None)
    monkeypatch.setattr(external.SlidingWindowLimiter, "hit", deny)
    # ... the per-key limiter does, and it answers in the API's own error shape
    r = client.post("/api/v1/ping", json={"apikey": key})
    assert r.status_code == 429 and r.json() == {"status": "error", "message": "Too many requests for this API key - slow down and retry"}
