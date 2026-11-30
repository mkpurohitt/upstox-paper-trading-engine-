"""Thesis agent jobs: validation backtests and periodic reviews of running agents.

A review narrates new runner decisions into the agent's journal, checks the thesis' invalidation conditions,
compares live P&L with what the validation backtest implied (drift) and enforces the mandate (loss budget, end date).
Breaches pause or stop the agent's deployment and notify the user in-app (and on their chosen channels).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai_agent.thesis import check_invalidation, drift_state, evaluate, expected_band, narrate_log
from algo_common.bus import get_bus
from algo_common.logging import get_logger
from algo_common.schemas.market import Interval
from algo_common.timeutils import IST, is_market_open, utcnow
from algo_db.audit import audit
from algo_db.models import Agent, AgentEvent, Backtest, Deployment, DeploymentLog
from algo_db.session import session_scope
from algo_jobs.backtests import run_backtest
from algo_jobs.registry import cron, job
from market_data.base import MarketDataProvider
from market_data.registry import get_provider

log = get_logger("jobs.agents")
ACTIVE = ("running", "paused", "invalidated")


def _aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


async def add_event(db: AsyncSession, agent: Agent, kind: str, title: str, body: str = "", level: str = "info",
                    data: dict[str, Any] | None = None) -> AgentEvent:
    ev = AgentEvent(agent_id=agent.id, kind=kind, level=level, title=title[:200], body=body, data=data or {}, ts=utcnow())
    db.add(ev)
    await db.flush()
    await get_bus().publish(f"agent:{agent.user_id}", {"type": "event", "agent_id": agent.id, "kind": kind, "title": title,
                                                       "level": level, "status": agent.status})
    return ev


async def _notify(db: AsyncSession, agent: Agent, title: str, body: str) -> None:
    try:
        from broker_gateway.notify import notify

        await notify(db, agent.user_id, title, body, kind="deployment", data={"agent_id": agent.id})
    except Exception as exc:  # notifications must never break a review
        log.warning("agents.notify_failed", agent=agent.id, error=str(exc))


async def control_deployment(db: AsyncSession, dep: Deployment, action: str, *, square_off: bool = False) -> None:
    """pause | resume | stop the agent's deployment the same way the Deployments page does."""
    status = {"pause": "paused", "resume": "running", "stop": "stopped"}[action]
    if action == "stop" and square_off:
        from broker_gateway.router import OrderRouter

        try:
            await OrderRouter().square_off(db, dep.user_id, mode=dep.mode if dep.mode != "notify" else "paper",
                                           connection_id=dep.broker_connection_id, deployment_id=dep.id, strategy_id=dep.strategy_id,
                                           actor="agent", products=("MIS", "NRML", "CNC"))
            status = "squared_off"
        except Exception as exc:
            log.warning("agents.square_off_failed", deployment=dep.id, error=str(exc))
    dep.status = status
    if status in ("stopped", "squared_off"):
        dep.stopped_at = utcnow()
    await audit(db, f"deployment.{action}", user_id=dep.user_id, actor="agent", entity_type="deployment", entity_id=dep.id)
    await db.flush()
    await get_bus().publish("deploy:control", {"action": action, "deployment_id": dep.id})
    await get_bus().publish(f"deploy:{dep.user_id}", {"type": "status", "deployment_id": dep.id, "status": status})


# ------------------------------------------------------------------ validation
async def finish_validation(db: AsyncSession, agent: Agent, bt: Backtest) -> None:
    if bt.status == "failed":
        agent.status = "failed"
        await add_event(db, agent, "validation", "Validation backtest failed", bt.error or "", "bad")
        return
    if bt.status != "completed":
        return
    v = evaluate(bt.metrics or {}, bt.equity_curve or [], bt.extra or {}, int((agent.research or {}).get("alignment", 50)))
    v["backtest_id"] = bt.id
    v["window"] = {"start": (bt.params or {}).get("start"), "end": (bt.params or {}).get("end")}
    v["data_source"] = (bt.extra or {}).get("data_source")
    v["warnings"] = ((bt.extra or {}).get("warnings") or [])[:5]
    agent.validation, agent.confidence = v, v["confidence"]
    if agent.status in ("validating", "draft", "failed", "ready", "weak"):
        agent.status = v["verdict"]
    m = v["metrics"]
    await add_event(
        db, agent, "validation", f"Validated: confidence {v['confidence']:.0f}/100 ({'ready' if v['verdict'] == 'ready' else 'weak evidence'})",
        f"{v['headline']} {m.get('trades', 0)} trades, net {m.get('total_return_pct', 0):+.2f}%, max drawdown "
        f"{m.get('max_drawdown_pct', 0):.1f}%, win rate {m.get('win_rate_pct', 0) or 0:.0f}%.",
        "good" if v["verdict"] == "ready" else "warn", {"confidence": v["confidence"], "backtest_id": bt.id})


@job("agent_validate")
async def agent_validate(ctx: dict[str, Any], agent_id: int, backtest_id: int) -> dict[str, Any]:
    await run_backtest(ctx, backtest_id)
    async with session_scope() as db:
        agent = await db.get(Agent, agent_id)
        bt = await db.get(Backtest, backtest_id)
        if agent is None or bt is None or agent.backtest_id != backtest_id:
            return {"status": "stale"}
        await finish_validation(db, agent, bt)
        status = agent.status
    await get_bus().publish(f"agent:{agent.user_id}", {"type": "status", "agent_id": agent_id, "status": status})
    return {"status": status}


# ------------------------------------------------------------------ review
async def _prices(provider: MarketDataProvider, symbol: str) -> tuple[float | None, float | None]:
    """(last price, last *completed* daily close)."""
    price = close = None
    try:
        q = (await provider.quotes([symbol])).get(symbol)
        price = q.ltp if q else None
    except Exception as exc:
        log.warning("agents.quote_failed", symbol=symbol, error=str(exc))
    try:
        end = utcnow()
        candles = await provider.candles(symbol, Interval.D1, end - timedelta(days=10), end)
        if candles:
            today = end.astimezone(IST).date()
            last = candles[-1]
            exch = "MCX" if symbol.startswith("MCX:") else "NSE"
            if last.ts.astimezone(IST).date() == today and is_market_open(end, exch):
                last = candles[-2] if len(candles) > 1 else None  # today's bar is still forming
            close = last.close if last else None
    except Exception as exc:
        log.warning("agents.candles_failed", symbol=symbol, error=str(exc))
    return price, close


async def review_agent(db: AsyncSession, agent: Agent, provider: MarketDataProvider | None = None) -> dict[str, Any]:
    provider = provider or get_provider()
    now = utcnow()
    dep = await db.get(Deployment, agent.deployment_id) if agent.deployment_id else None
    if dep is None:
        agent.last_review_at = now
        return agent.review or {}
    # 1. journal: narrate new runner decisions
    logs = (await db.execute(select(DeploymentLog).where(DeploymentLog.deployment_id == dep.id, DeploymentLog.id > agent.journal_cursor)
                             .order_by(DeploymentLog.id).limit(300))).scalars().all()
    for row in logs:
        told = narrate_log(row.level, row.message, agent.rules_summary)
        if told:
            title, body, level = told
            db.add(AgentEvent(agent_id=agent.id, ts=_aware(row.ts) or now, kind="decision", level=level, title=title[:200], body=body,
                              data={"log_id": row.id, **({"details": row.data} if row.data else {})}))
        agent.journal_cursor = row.id
    # 2. deployment status changes made elsewhere (Deployments page, kill switch, runner error)
    prev = dict(agent.review or {})
    if dep.status in ("stopped", "squared_off") and agent.status in ("running", "paused", "invalidated"):
        agent.status = "stopped"
        await add_event(db, agent, "control", "Deployment stopped", f"The deployment is {dep.status.replace('_', ' ')}.", "info")
    elif dep.status == "error" and prev.get("dep_status") != "error":
        await add_event(db, agent, "control", "Deployment hit an error", dep.error or "", "bad")
    elif dep.status == "paused" and agent.status == "running":
        agent.status = "paused"
    elif dep.status == "running" and agent.status == "paused":
        agent.status = "running"
    # 3. drift vs validation
    mandate = agent.mandate or {}
    capital = float(mandate.get("capital") or (dep.risk_limits or {}).get("capital") or 0)
    live = float(dep.pnl_realised or 0) + float(dep.pnl_unrealised or 0)
    agent.pnl = round(live, 2)
    bt = await db.get(Backtest, agent.backtest_id) if agent.backtest_id else None
    launched = _aware(agent.launched_at) or now
    days_live = max(0.0, (now - launched).total_seconds() / 86400)
    band = expected_band(bt.equity_curve or [], capital, days_live) if bt and bt.status == "completed" else None
    bt_dd = float((bt.metrics or {}).get("max_drawdown_pct") or 0) if bt else 0.0
    drift = drift_state(live, band, float(prev.get("peak_pnl", 0.0)), bt_dd, capital)
    if drift["status"] != prev.get("drift_status") and drift["status"] in ("below_expectation", "drawdown_breach"):
        msg = ("Live P&L is below the range the backtest implied" if drift["status"] == "below_expectation"
               else "Live drawdown exceeds the worst backtest drawdown by 20%+")
        detail = f"Live P&L ₹{live:,.0f}" + (f" vs expected ₹{band['low']:,.0f} to ₹{band['high']:,.0f} after {band['days']:.0f} days." if band
                                             else ".")
        await add_event(db, agent, "drift", msg, detail + " Markets may have changed since the validation window.",
                        "bad" if drift["status"] == "drawdown_breach" else "warn", drift)
        await _notify(db, agent, f"Agent '{agent.name}': {msg.lower()}", detail)
    elif drift["status"] == "on_track" and prev.get("drift_status") in ("below_expectation", "drawdown_breach"):
        await add_event(db, agent, "drift", "Back within the expected range", f"Live P&L ₹{live:,.0f}.", "good", drift)
    # 4. thesis invalidation
    triggered = list(prev.get("invalidated", []))
    if agent.status == "running":
        for i, inv in enumerate((agent.spec or {}).get("invalidations", [])):
            if i in triggered or inv.get("level") is None:
                continue
            price, close = await _prices(provider, inv["symbol"])
            if check_invalidation(inv, price, close):
                triggered.append(i)
                what = inv.get("describe") or inv.get("text") or "invalidation level"
                seen = close if inv.get("basis") == "close" else price
                body = f"{what} (last {'close' if inv.get('basis') == 'close' else 'price'} ₹{(seen or 0):,.2f})."
                if mandate.get("auto_pause", True):
                    await control_deployment(db, dep, "pause")
                    agent.status = "invalidated"
                    body += " The agent paused its deployment as instructed by the mandate; resume it if you still hold the view."
                await add_event(db, agent, "invalidation", "Thesis invalidated", body, "bad", {"condition": inv, "price": seen})
                await _notify(db, agent, f"Agent '{agent.name}': thesis invalidated", body)
                break
    # 5. mandate: loss budget and end date
    max_loss = float(mandate.get("max_loss") or 0)
    if max_loss and live <= -max_loss and agent.status == "running" and not prev.get("loss_budget_hit"):
        await control_deployment(db, dep, "pause")
        agent.status = "paused"
        body = f"Live P&L ₹{live:,.0f} breached the mandate's ₹{max_loss:,.0f} loss budget; the deployment is paused."
        await add_event(db, agent, "mandate", "Loss budget exhausted", body, "bad")
        await _notify(db, agent, f"Agent '{agent.name}': loss budget exhausted", body)
        prev["loss_budget_hit"] = True
    expires = _aware(agent.expires_at)
    if expires and now >= expires and agent.status in ("running", "paused", "invalidated"):
        await control_deployment(db, dep, "stop", square_off=bool(mandate.get("square_off_on_stop", True)))
        agent.status = "expired"
        body = f"The mandate's {mandate.get('days')} day term ended; final P&L ₹{live:,.0f}."
        await add_event(db, agent, "mandate", "Mandate term ended", body, "info")
        await _notify(db, agent, f"Agent '{agent.name}' finished its term", body)
    agent.review = {**prev, "at": now.isoformat(), "dep_status": dep.status, "drift_status": drift["status"], "drift": drift,
                    "peak_pnl": drift["peak_pnl"], "invalidated": triggered, "days_live": round(days_live, 2)}
    agent.last_review_at = now
    return agent.review


@job("review_agents")
async def review_agents(ctx: dict[str, Any]) -> dict[str, Any]:
    reviewed = 0
    async with session_scope() as db:
        ids = (await db.execute(select(Agent.id).where(Agent.status.in_(ACTIVE)))).scalars().all()
    for agent_id in ids:
        try:
            async with session_scope() as db:
                agent = await db.get(Agent, agent_id)
                if agent is not None:
                    await review_agent(db, agent)
                    reviewed += 1
        except Exception:
            log.exception("agents.review_failed", agent=agent_id)
    return {"reviewed": reviewed}


cron("review_agents", minute=set(range(0, 60, 5)))
