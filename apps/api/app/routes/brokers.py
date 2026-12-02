"""Broker connections: catalog, encrypted credential storage, OAuth / TOTP / token login."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from algo_common.kv import get_kv
from algo_common.settings import get_settings
from algo_common.timeutils import utcnow
from algo_db.audit import audit
from algo_db.models import BrokerConnection
from app.core.deps import DB, CurrentUser, client_ip
from app.schemas.common import Message
from app.schemas.trading import (
    BrokerCatalogItem,
    BrokerInstrumentOut,
    ConnectionIn,
    ConnectionOut,
    ConnectionTestOut,
    FundsOut,
    LoginIn,
    MasterStatusOut,
)
from broker_gateway import masters
from broker_gateway.adapters import ADAPTERS, catalog
from broker_gateway.base import BrokerError
from broker_gateway.connections import build_adapter, public_view, save_session, session, set_credentials

router = APIRouter(prefix="/api/brokers", tags=["brokers"])


def _redirect_uri(broker: str) -> str:
    s = get_settings()
    if broker == "upstox" and s.upstox_redirect_uri:
        return s.upstox_redirect_uri
    return f"{s.api_base_url}/api/brokers/{broker}/callback"


async def _owned(db: DB, user_id: int, conn_id: int) -> BrokerConnection:
    c = await db.get(BrokerConnection, conn_id)
    if c is None or c.user_id != user_id:
        raise HTTPException(404, "Connection not found")
    return c


@router.get("/catalog", response_model=list[BrokerCatalogItem])
async def broker_catalog(_: CurrentUser) -> list[dict[str, Any]]:
    return [{**b, "redirect_uri": _redirect_uri(str(b["name"])) if b["auth_type"] == "oauth" else ""} for b in catalog()]


@router.get("/connections", response_model=list[ConnectionOut])
async def connections(user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    rows = (await db.execute(select(BrokerConnection).where(BrokerConnection.user_id == user.id)
                             .order_by(BrokerConnection.id))).scalars().all()
    return [public_view(c) for c in rows]


@router.post("/connections", response_model=ConnectionOut, status_code=201)
async def add_connection(body: ConnectionIn, user: CurrentUser, db: DB, request: Request) -> dict[str, Any]:
    if body.broker not in ADAPTERS:
        raise HTTPException(422, f"Unsupported broker {body.broker}")
    conn = BrokerConnection(user_id=user.id, broker=body.broker, label=body.label or ADAPTERS[body.broker].display_name,
                            status="disconnected")
    db.add(conn)
    await db.flush()
    try:
        set_credentials(conn, body.credentials)
    except BrokerError as exc:
        raise HTTPException(422, exc.message)
    has_default = (await db.execute(select(BrokerConnection.id).where(BrokerConnection.user_id == user.id,
                                                                      BrokerConnection.is_default.is_(True)))).first()
    conn.is_default = not has_default
    await audit(db, "broker.connect_added", user_id=user.id, entity_type="broker_connection", entity_id=conn.id,
                payload={"broker": body.broker}, ip=client_ip(request))  # credentials are never audited
    return public_view(conn)


async def _after_login(conn: BrokerConnection) -> None:
    """Fetch the broker's instrument master in the background once the session exists (cheap no-op when fresh)."""
    if ADAPTERS[conn.broker].master_spec is None:
        return
    try:
        from algo_jobs.queue import enqueue

        await enqueue("refresh_broker_master", connection_id=conn.id)
    except Exception:  # never block a login on the master download
        return


@router.get("/connections/{conn_id}/oauth-url")
async def oauth_url(conn_id: int, user: CurrentUser, db: DB) -> dict[str, str]:
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    if adapter.auth_type != "oauth":
        raise HTTPException(400, f"{adapter.display_name} logs in with TOTP / token; use the login endpoint")
    state = secrets.token_urlsafe(24)
    await get_kv().set_json(f"oauth:broker:{state}", {"conn_id": conn.id, "user_id": user.id}, ttl=900)
    # some brokers redirect back without echoing `state`; remember the latest pending login for this broker as well
    await get_kv().set_json(f"oauth:pending:{conn.broker}", {"conn_id": conn.id, "user_id": user.id, "state": state}, ttl=600)
    url = adapter.login_url(state, _redirect_uri(conn.broker))
    assert url
    return {"url": url, "redirect_uri": _redirect_uri(conn.broker)}


@router.api_route("/{broker}/callback", methods=["GET", "POST"], include_in_schema=False)
async def oauth_callback(broker: str, request: Request, db: DB) -> RedirectResponse:
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})
    state = params.get("state", "")
    web = get_settings().web_base_url
    ctx = await get_kv().get_json(f"oauth:broker:{state}") if state else None
    if ctx is None and not state:
        ctx = await get_kv().get_json(f"oauth:pending:{broker}")
        state = (ctx or {}).get("state", "")
    if ctx is None:
        return RedirectResponse(f"{web}/profile?tab=brokers&error=invalid_state", status_code=303)
    await get_kv().delete(f"oauth:broker:{state}")
    await get_kv().delete(f"oauth:pending:{broker}")
    conn = await db.get(BrokerConnection, int(ctx["conn_id"]))
    if conn is None or conn.broker != broker or conn.user_id != ctx["user_id"]:
        return RedirectResponse(f"{web}/profile?tab=brokers&error=invalid_connection")
    adapter = build_adapter(conn)
    try:
        sess = await adapter.oauth_callback(params, _redirect_uri(broker))
        save_session(conn, sess)
        await audit(db, "broker.login", user_id=conn.user_id, entity_type="broker_connection", entity_id=conn.id,
                    payload={"broker": broker, "method": "oauth"})
        await db.commit()
        await _after_login(conn)
        return RedirectResponse(f"{web}/profile?tab=brokers&connected={broker}", status_code=303)
    except BrokerError as exc:
        conn.status, conn.status_message = "error", exc.message[:500]
        return RedirectResponse(f"{web}/profile?tab=brokers&error=login_failed", status_code=303)
    finally:
        await adapter.close()


@router.post("/connections/{conn_id}/login", response_model=ConnectionOut)
async def login(conn_id: int, body: LoginIn, user: CurrentUser, db: DB) -> dict[str, Any]:
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    if adapter.auth_type == "oauth":
        raise HTTPException(400, "This broker uses OAuth - open the connect URL instead")
    inputs = {k: v for k, v in body.model_dump().items() if v}
    if adapter.otp_login:
        pending = session(conn)  # the otp_token kept from request_otp
        inputs.setdefault("otp_token", pending.get("otp_token"))
    try:
        sess = await adapter.login(inputs or None)
        save_session(conn, sess)
        await audit(db, "broker.login", user_id=user.id, entity_type="broker_connection", entity_id=conn.id,
                    payload={"broker": conn.broker, "method": adapter.auth_type})
    except BrokerError as exc:
        conn.status, conn.status_message = "error", exc.message[:500]
        await db.commit()
        raise HTTPException(400, f"{adapter.display_name} login failed: {exc.message}")
    finally:
        await adapter.close()
    await db.commit()
    await _after_login(conn)
    return public_view(conn)


@router.post("/connections/{conn_id}/otp", response_model=Message)
async def request_otp(conn_id: int, user: CurrentUser, db: DB) -> Message:
    """Brokers that send an SMS / e-mail OTP: trigger it and keep the pending token (encrypted) for the login call."""
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    if not adapter.otp_login:
        raise HTTPException(400, f"{adapter.display_name} does not use an SMS / e-mail OTP")
    try:
        pending = await adapter.request_otp()
    except BrokerError as exc:
        raise HTTPException(400, exc.message)
    finally:
        await adapter.close()
    from algo_common.crypto import Vault
    from broker_gateway.connections import _aad

    conn.session_enc = Vault.from_settings().encrypt_json(pending, aad=_aad(conn))
    conn.status, conn.status_message = "awaiting_otp", pending.get("message") or "OTP sent"
    return Message(message=pending.get("message") or "OTP sent - enter it to finish logging in")


@router.get("/connections/{conn_id}/master", response_model=MasterStatusOut)
async def master_status(conn_id: int, user: CurrentUser, db: DB) -> MasterStatusOut:
    conn = await _owned(db, user.id, conn_id)
    st = await masters.master_status(conn.broker)
    return MasterStatusOut(broker=conn.broker, rows=int(st.get("rows") or 0), updated_at=st.get("updated_at"),
                           trading_day=st.get("trading_day"), error=st.get("error"), fresh=masters.is_fresh(st),
                           available=ADAPTERS[conn.broker].master_spec is not None)


@router.post("/connections/{conn_id}/master/refresh", response_model=MasterStatusOut)
async def master_refresh(conn_id: int, user: CurrentUser, db: DB) -> MasterStatusOut:
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    if adapter.master_spec is None:
        raise HTTPException(400, f"{adapter.display_name} orders use exchange trading symbols; no master download is needed")
    try:
        st = await masters.refresh(adapter, force=True)
    except Exception as exc:
        raise HTTPException(502, f"{adapter.display_name} instrument master could not be downloaded: {exc}")
    finally:
        await adapter.close()
    return MasterStatusOut(broker=conn.broker, rows=int(st.get("rows") or 0), updated_at=st.get("updated_at"),
                           trading_day=st.get("trading_day"), error=st.get("error"), fresh=True, available=True)


@router.get("/connections/{conn_id}/instruments", response_model=list[BrokerInstrumentOut])
async def broker_instruments(conn_id: int, user: CurrentUser, db: DB, q: str = "", limit: int = 20) -> list[dict[str, Any]]:
    """How a canonical symbol maps onto this broker (search the broker's master)."""
    conn = await _owned(db, user.id, conn_id)
    await masters.ensure_loaded(conn.broker)
    if not q.strip():
        return []
    return [r.as_dict() for r in masters.INDEX.search(conn.broker, q, max(1, min(limit, 100)))]


@router.post("/connections/{conn_id}/test", response_model=ConnectionTestOut)
async def test_connection(conn_id: int, user: CurrentUser, db: DB) -> ConnectionTestOut:
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    try:
        prof = await adapter.get_profile()
        f = await adapter.get_funds()
        conn.status, conn.status_message = "connected", None
        return ConnectionTestOut(ok=True, profile=prof.model_dump(), funds=f.model_dump())
    except BrokerError as exc:
        if exc.code == "broker_auth":
            conn.status, conn.status_message = "expired", exc.message[:500]
        return ConnectionTestOut(ok=False, error=exc.message)
    finally:
        await adapter.close()


@router.get("/connections/{conn_id}/book/{kind}")
async def broker_book(conn_id: int, kind: str, user: CurrentUser, db: DB) -> list[dict[str, Any]]:
    """The broker's own order / trade / position / holding book, normalised (includes orders placed outside AlgoDesk)."""
    if kind not in ("orders", "trades", "positions", "holdings"):
        raise HTTPException(404, "Unknown book")
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    try:
        await adapter.prepare()
        rows: list[Any]
        if kind == "orders":
            rows = await adapter.get_order_book()
        elif kind == "trades":
            rows = await adapter.get_trade_book()
        elif kind == "positions":
            rows = await adapter.get_positions()
        else:
            rows = await adapter.get_holdings()
        return [r.model_dump(mode="json") for r in rows]
    except BrokerError as exc:
        raise HTTPException(401 if exc.code == "broker_auth" else 502, exc.message)
    finally:
        await adapter.close()


@router.get("/connections/{conn_id}/funds", response_model=FundsOut)
async def funds(conn_id: int, user: CurrentUser, db: DB) -> FundsOut:
    conn = await _owned(db, user.id, conn_id)
    adapter = build_adapter(conn)
    try:
        f = await adapter.get_funds()
    except BrokerError as exc:
        raise HTTPException(502, exc.message)
    finally:
        await adapter.close()
    return FundsOut(**f.model_dump(), mode="live")


@router.post("/connections/{conn_id}/default", response_model=Message)
async def make_default(conn_id: int, user: CurrentUser, db: DB) -> Message:
    conn = await _owned(db, user.id, conn_id)
    for c in (await db.execute(select(BrokerConnection).where(BrokerConnection.user_id == user.id))).scalars():
        c.is_default = c.id == conn.id
    return Message(message=f"{conn.label} is now the default broker")


@router.delete("/connections/{conn_id}", response_model=Message)
async def disconnect(conn_id: int, user: CurrentUser, db: DB) -> Message:
    conn = await _owned(db, user.id, conn_id)
    from algo_db.models import Deployment

    live = (await db.execute(select(Deployment.id).where(Deployment.broker_connection_id == conn.id,
                                                         Deployment.status.in_(("running", "paused"))))).first()
    if live:
        raise HTTPException(409, "Stop deployments using this broker first")
    from algo_db.models import ApiKey

    # a live API key pinned to this account must not silently fall back to another broker
    for key in (await db.execute(select(ApiKey).where(ApiKey.connection_id == conn.id, ApiKey.revoked_at.is_(None)))).scalars():
        key.revoked_at, key.connection_id = utcnow(), None
    await db.delete(conn)
    await audit(db, "broker.disconnect", user_id=user.id, entity_type="broker_connection", entity_id=conn_id)
    return Message(message="Broker disconnected and credentials erased")
