"""Thesis agents: plain-English view -> research -> rules -> validation -> paper/notify run -> reviews.

Agents never trade live on their own: a launch creates a normal strategy + paper (or notify) deployment through the
standard deploy path (quotas, kill switch, risk limits, audit). Taking an agent's rules live is a separate, explicit
step on the Deployments flow with 2FA, like any other strategy.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import desc, func, select

from ai_agent import thesis as th
from algo_common.timeutils import utcnow
from algo_db.audit import audit
from algo_db.models import (
    Agent,
    AgentDesk,
    AgentEvent,
    Backtest,
    Deployment,
    NewsItem,
    Strategy,
    StrategyVersion,
)
from algo_jobs.agents import add_event, control_deployment, finish_validation, review_agent
from algo_jobs.queue import enqueue
from app.core.deps import DB, CurrentUser, client_ip
from app.schemas.agents import (
    AgentCreate,
    AgentEventOut,
    AgentLaunch,
    AgentOut,
    AgentPatch,
    AgentRevise,
    AgentSummary,
    DeskIn,
    DeskLaunchResult,
    DeskOut,
    ThesisExample,
)
from app.schemas.common import Message
from app.services.quotas import enforce
from market_data.registry import get_provider

router = APIRouter(prefix="/api/agents", tags=["agents"])

MAX_AGENTS = 50
EXAMPLES = [
    ThesisExample(title="Private bank re-rating", style="Swing · equity",
                  thesis="HDFC Bank will outperform over the next few weeks as credit growth picks up. I'm wrong if it closes below 1600."),
    ThesisExample(title="Range into policy", style="Options · premium selling",
                  thesis="Nifty will stay range-bound until the RBI policy, so sell premium with an iron condor."),
    ThesisExample(title="Budget rally", style="Options · bullish spread",
                  thesis="Bank Nifty will rally into the budget. Invalidate if it closes below 55000."),
    ThesisExample(title="Event volatility", style="Options · long volatility",
                  thesis="Expect a big move in Nifty either way after the election results."),
    ThesisExample(title="Weak guidance", style="Intraday · short",
                  thesis="Bearish on Infosys today after weak guidance; exit if it trades above 1700."),
    ThesisExample(title="Buy the dip", style="Swing · mean reversion",
                  thesis="Reliance and TCS are strong businesses - buy dips when RSI is below 35, stop loss 3%."),
    ThesisExample(title="Safe-haven bid", style="Commodity · trend",
                  thesis="Gold will keep rising this quarter while global rates fall."),
]


# ------------------------------------------------------------------ helpers
async def _owned(db: DB, user_id: int, agent_id: int) -> Agent:
    a = await db.get(Agent, agent_id)
    if a is None or a.user_id != user_id:
        raise HTTPException(404, "Agent not found")
    return a


def _summary(a: Agent) -> AgentSummary:
    s = AgentSummary.model_validate(a)
    s.direction = (a.spec or {}).get("direction", "")
    s.symbols = (a.spec or {}).get("symbols", [])
    s.mode = (a.mandate or {}).get("mode", "paper")
    s.capital = float((a.mandate or {}).get("capital") or 0)
    s.drift_status = (a.review or {}).get("drift_status")
    return s


def _thin(points: list[dict[str, Any]], n: int = 400) -> list[dict[str, Any]]:
    if len(points) <= n:
        return points
    step = len(points) / n
    return [points[int(i * step)] for i in range(n)] + [points[-1]]


async def _out(db: DB, a: Agent) -> AgentOut:
    base = _summary(a).model_dump()
    o = AgentOut(**base, spec=a.spec or {}, mandate=a.mandate or {}, research=a.research or {}, dsl=a.dsl or {},
                 rules_summary=a.rules_summary or "", validation=a.validation or {}, review=a.review or {})
    if a.backtest_id:
        bt = await db.get(Backtest, a.backtest_id)
        if bt is not None:
            o.backtest_status, o.backtest_progress, o.backtest_error = bt.status, bt.progress, bt.error
            o.equity_curve = _thin(bt.equity_curve or [])
    if a.deployment_id:
        dep = await db.get(Deployment, a.deployment_id)
        o.deployment_status = dep.status if dep else None
    return o


async def _recent_news(db: DB) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=7)
    rows = (await db.execute(select(NewsItem).where(NewsItem.published_at >= since).order_by(desc(NewsItem.published_at)).limit(400)
                             )).scalars().all()
    return [{"title": n.title, "url": n.url, "sentiment": n.sentiment, "tickers": n.tickers or []} for n in rows]


async def _pipeline(db: DB, a: Agent, thesis_text: str) -> None:
    """Parse -> research -> rules, journal each step and queue the validation backtest."""
    spec = th.parse_thesis(thesis_text)
    provider = get_provider()
    research = await th.research(provider, spec, await _recent_news(db))
    # anchor percentage invalidations to the price at research time
    resolved = []
    for inv in spec.invalidations:
        ref = (research["stats"].get(inv.symbol) or {}).get("last")
        resolved.append(inv.resolve(ref))
    spec.invalidations = resolved
    try:
        dsl, summary = th.draft_rules(thesis_text, spec, {**(a.mandate or {}), "name": a.name})
    except Exception as exc:
        a.spec, a.research, a.status = spec.as_dict(), research, "failed"
        await add_event(db, a, "rules", "Could not turn the thesis into rules", str(exc)[:500], "bad")
        return
    a.spec, a.research, a.dsl, a.rules_summary = spec.as_dict(), research, dsl, summary
    # a kill condition that is already true would invalidate the agent on its first review
    breached = []
    for inv in a.spec.get("invalidations", []):
        last = (research["stats"].get(inv["symbol"]) or {}).get("last")
        if th.check_invalidation(inv, last, last):
            inv["breached_at_research"] = True
            breached.append(f"{inv['describe']} (last ₹{last:,.2f})")
    if breached:
        await add_event(db, a, "research", "Invalidation level already breached",
                        "; ".join(breached) + ". The agent cannot launch until you revise the level (or the market moves back).", "bad")
    a.validation, a.confidence = {}, 0.0
    ev = research["evidence"]
    sup = sum(1 for e in ev if e["stance"] == "supports")
    con = sum(1 for e in ev if e["stance"] == "contradicts")
    inv_txt = "; ".join(i.describe() for i in spec.invalidations) or "none"
    await add_event(db, a, "research", f"Researched {', '.join(th.nlu.underlying_of(s) for s in spec.symbols)}: alignment "
                    f"{research['alignment']}/100", f"{research['brief']} Evidence: {sup} for, {con} against. "
                    f"Read as a {spec.direction} view, {spec.horizon} horizon. Invalidation: {inv_txt}.",
                    "good" if research["alignment"] >= 60 else ("warn" if research["alignment"] <= 40 else "info"),
                    {"alignment": research["alignment"]})
    await add_event(db, a, "rules", "Drafted the rules", summary, "info")
    start, end = th.validation_window(dsl.get("timeframe", "1d"))
    capital = float((a.mandate or {}).get("capital") or 500_000)
    bt = Backtest(user_id=a.user_id, kind="backtest", dsl=dsl, status="queued",
                  params={"start": start.isoformat(), "end": end.isoformat(), "initial_capital": capital, "broker": "zerodha",
                          "slippage_bps": 5, "fill": "next_open", "mode": "event",
                          "options": {"monte_carlo": True, "runs": 500, "source": "agent"}})
    db.add(bt)
    await db.flush()
    a.backtest_id, a.status = bt.id, "validating"


async def _queue_validation(a: Agent) -> None:
    if a.status == "validating" and a.backtest_id:
        await enqueue("agent_validate", agent_id=a.id, backtest_id=a.backtest_id)


# ------------------------------------------------------------------ agents
@router.get("/examples", response_model=list[ThesisExample])
async def examples() -> list[ThesisExample]:
    return EXAMPLES


@router.get("", response_model=list[AgentSummary])
async def list_agents(user: CurrentUser, db: DB) -> list[AgentSummary]:
    rows = (await db.execute(select(Agent).where(Agent.user_id == user.id).order_by(Agent.id.desc()).limit(200))).scalars().all()
    return [_summary(a) for a in rows]


@router.post("", response_model=AgentOut, status_code=201)
async def create_agent(body: AgentCreate, user: CurrentUser, db: DB) -> AgentOut:
    count = (await db.execute(select(func.count(Agent.id)).where(Agent.user_id == user.id))).scalar_one()
    if count >= MAX_AGENTS:
        raise HTTPException(409, f"You can keep up to {MAX_AGENTS} agents - delete old ones first")
    await enforce(db, user.id, "backtest")
    mandate = th.mandate_defaults(body.mandate.model_dump(exclude_none=True))
    spec = th.parse_thesis(body.thesis)
    a = Agent(user_id=user.id, name=(body.name or th.default_name(spec))[:120], thesis=body.thesis.strip(), status="draft",
              mandate=mandate, spec={}, research={}, dsl={}, validation={}, review={})
    db.add(a)
    await db.flush()
    await add_event(db, a, "note", "Agent created", f"Thesis: “{a.thesis[:600]}”. Mandate: ₹{mandate['capital']:,.0f} capital, "
                    f"₹{mandate['max_loss']:,.0f} loss budget, {mandate['days']} days, {mandate['mode']} mode.")
    await _pipeline(db, a, a.thesis)
    await audit(db, "agent.create", user_id=user.id, entity_type="agent", entity_id=a.id, payload={"status": a.status})
    await db.commit()
    await _queue_validation(a)
    return await _out(db, a)


@router.get("/desks", response_model=list[DeskOut])
async def list_desks(user: CurrentUser, db: DB) -> list[DeskOut]:
    rows = (await db.execute(select(AgentDesk).where(AgentDesk.user_id == user.id).order_by(AgentDesk.id.desc()))).scalars().all()
    return [await _desk_out(db, d, with_analysis=False) for d in rows]


async def _desk_agents(db: DB, user_id: int, ids: list[int]) -> list[Agent]:
    if not ids:
        return []
    rows = (await db.execute(select(Agent).where(Agent.user_id == user_id, Agent.id.in_(ids)))).scalars().all()
    by_id = {a.id: a for a in rows}
    return [by_id[i] for i in ids if i in by_id]


async def _desk_out(db: DB, d: AgentDesk, with_analysis: bool = True) -> DeskOut:
    agents = await _desk_agents(db, d.user_id, [int(i) for i in d.agent_ids or []])
    out = DeskOut.model_validate(d)
    out.agents = [_summary(a) for a in agents]
    if with_analysis:
        items = []
        for a in agents:
            bt = await db.get(Backtest, a.backtest_id) if a.backtest_id else None
            items.append({"id": a.id, "name": a.name, "confidence": a.confidence,
                          "equity_curve": bt.equity_curve if bt and bt.status == "completed" else []})
        out.analysis = th.desk_analysis(items, d.allocation, d.capital)
    return out


@router.post("/desks", response_model=DeskOut, status_code=201)
async def create_desk(body: DeskIn, user: CurrentUser, db: DB) -> DeskOut:
    found = await _desk_agents(db, user.id, list(dict.fromkeys(body.agent_ids)))
    if len(found) != len(set(body.agent_ids)):
        raise HTTPException(422, "Every agent in a desk must be one of your agents")
    d = AgentDesk(user_id=user.id, name=body.name, allocation=body.allocation, capital=body.capital,
                  agent_ids=[a.id for a in found], notes=body.notes)
    db.add(d)
    await db.flush()
    await audit(db, "agent_desk.create", user_id=user.id, entity_type="agent_desk", entity_id=d.id)
    return await _desk_out(db, d)


async def _owned_desk(db: DB, user_id: int, desk_id: int) -> AgentDesk:
    d = await db.get(AgentDesk, desk_id)
    if d is None or d.user_id != user_id:
        raise HTTPException(404, "Desk not found")
    return d


@router.get("/desks/{desk_id}", response_model=DeskOut)
async def get_desk(desk_id: int, user: CurrentUser, db: DB) -> DeskOut:
    return await _desk_out(db, await _owned_desk(db, user.id, desk_id))


@router.put("/desks/{desk_id}", response_model=DeskOut)
async def update_desk(desk_id: int, body: DeskIn, user: CurrentUser, db: DB) -> DeskOut:
    d = await _owned_desk(db, user.id, desk_id)
    found = await _desk_agents(db, user.id, list(dict.fromkeys(body.agent_ids)))
    if len(found) != len(set(body.agent_ids)):
        raise HTTPException(422, "Every agent in a desk must be one of your agents")
    d.name, d.allocation, d.capital, d.agent_ids, d.notes = body.name, body.allocation, body.capital, [a.id for a in found], body.notes
    await db.flush()
    return await _desk_out(db, d)


@router.delete("/desks/{desk_id}", response_model=Message)
async def delete_desk(desk_id: int, user: CurrentUser, db: DB) -> Message:
    d = await _owned_desk(db, user.id, desk_id)
    await db.delete(d)
    return Message(message="Desk deleted (its agents keep running)")


@router.post("/desks/{desk_id}/launch", response_model=DeskLaunchResult)
async def launch_desk(desk_id: int, user: CurrentUser, db: DB, request: Request) -> DeskLaunchResult:
    """Launch every validated, idle agent of the desk on paper with its share of the desk's capital."""
    d = await _owned_desk(db, user.id, desk_id)
    out = await _desk_out(db, d)
    weights = {w["agent_id"]: w for w in (out.analysis or {}).get("weights", [])}
    launched: list[int] = []
    skipped: list[dict[str, Any]] = []
    for a in await _desk_agents(db, user.id, [int(i) for i in d.agent_ids]):
        if a.status not in ("ready", "weak"):
            skipped.append({"agent_id": a.id, "reason": f"agent is {a.status}"})
            continue
        if a.id not in weights:
            skipped.append({"agent_id": a.id, "reason": "no validation curve"})
            continue
        mandate = dict(a.mandate or {})
        mandate["capital"] = max(10_000.0, round(float(weights[a.id]["capital"]), 2))
        mandate["max_loss"] = round(mandate["capital"] * 0.05, 2)
        a.mandate = mandate
        try:
            await _launch(db, user, a, AgentLaunch(mode="paper", acknowledge_risk=True, accept_weak=True), request)
            launched.append(a.id)
        except HTTPException as exc:
            skipped.append({"agent_id": a.id, "reason": str(exc.detail)})
    await audit(db, "agent_desk.launch", user_id=user.id, entity_type="agent_desk", entity_id=d.id,
                payload={"launched": launched, "skipped": skipped})
    await db.commit()
    return DeskLaunchResult(launched=launched, skipped=skipped)


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: int, user: CurrentUser, db: DB) -> AgentOut:
    a = await _owned(db, user.id, agent_id)
    if a.status == "validating" and a.backtest_id:
        bt = await db.get(Backtest, a.backtest_id)
        if bt is not None and bt.status in ("completed", "failed") and not a.validation:
            await finish_validation(db, a, bt)  # the job finished but its agent update was lost (e.g. a restart)
    return await _out(db, a)


@router.get("/{agent_id}/journal", response_model=list[AgentEventOut])
async def journal(agent_id: int, user: CurrentUser, db: DB, limit: int = Query(200, ge=1, le=1000),
                  kind: str | None = None) -> list[AgentEvent]:
    await _owned(db, user.id, agent_id)
    q = select(AgentEvent).where(AgentEvent.agent_id == agent_id)
    if kind:
        q = q.where(AgentEvent.kind == kind)
    return list((await db.execute(q.order_by(AgentEvent.ts.desc(), AgentEvent.id.desc()).limit(limit))).scalars())


@router.patch("/{agent_id}", response_model=AgentOut)
async def patch_agent(agent_id: int, body: AgentPatch, user: CurrentUser, db: DB) -> AgentOut:
    a = await _owned(db, user.id, agent_id)
    changes: list[str] = []
    if body.name and body.name != a.name:
        a.name = body.name
        changes.append(f"renamed to “{body.name}”")
    if body.mandate:
        m = dict(a.mandate or {})
        for k, v in body.mandate.model_dump(exclude_none=True).items():
            if m.get(k) != v:
                if k == "capital" and a.status in ("running", "paused", "invalidated"):
                    raise HTTPException(409, "Stop the agent before changing its capital")
                m[k] = v
                changes.append(f"{k.replace('_', ' ')} → {v}")
        if "days" in body.mandate.model_dump(exclude_none=True) and a.launched_at:
            a.expires_at = a.launched_at + timedelta(days=int(m["days"]))
        a.mandate = m
    if changes:
        await add_event(db, a, "control", "Mandate updated", "; ".join(changes))
    return await _out(db, a)


@router.post("/{agent_id}/revise", response_model=AgentOut)
async def revise(agent_id: int, body: AgentRevise, user: CurrentUser, db: DB) -> AgentOut:
    a = await _owned(db, user.id, agent_id)
    if a.status in ("running", "paused", "invalidated"):
        raise HTTPException(409, "Stop the agent before revising its thesis")
    await enforce(db, user.id, "backtest")
    a.thesis = body.thesis.strip()
    await add_event(db, a, "note", "Thesis revised", f"“{a.thesis[:600]}”")
    a.deployment_id, a.launched_at, a.expires_at, a.review, a.journal_cursor, a.pnl = None, None, None, {}, 0, 0.0
    await _pipeline(db, a, a.thesis)
    await db.commit()
    await _queue_validation(a)
    return await _out(db, a)


@router.post("/{agent_id}/validate", response_model=AgentOut)
async def revalidate(agent_id: int, user: CurrentUser, db: DB) -> AgentOut:
    """Re-research and re-validate on fresh data (same thesis)."""
    return await revise(agent_id, AgentRevise(thesis=(await _owned(db, user.id, agent_id)).thesis), user, db)


async def _launch(db: DB, user: Any, a: Agent, body: AgentLaunch, request: Request) -> None:
    from app.routes import deployments as dep_routes
    from app.schemas.trading import DeploymentIn, RiskLimitsIn

    if not body.acknowledge_risk:
        raise HTTPException(422, "Confirm the risk disclosure to launch")
    if a.status in ("running", "paused", "invalidated"):
        raise HTTPException(409, f"Agent is already {a.status}")
    if a.status not in ("ready", "weak", "stopped", "expired"):
        raise HTTPException(409, f"Agent is {a.status} - wait for validation to finish")
    if not a.validation:
        raise HTTPException(409, "Validate the agent before launching it")
    for inv in (a.spec or {}).get("invalidations", []):
        if inv.get("breached_at_research"):
            raise HTTPException(409, f"The invalidation condition is already true ({inv.get('describe')}) - revise the thesis first")
    if a.validation.get("verdict") != "ready" and not body.accept_weak:
        raise HTTPException(409, "Validation evidence is weak - confirm you understand before launching")
    mandate = dict(a.mandate or {})
    mode = body.mode or mandate.get("mode", "paper")
    mandate["mode"] = mode
    dsl = a.dsl
    s = Strategy(user_id=a.user_id, name=a.name[:120], description=f"Thesis agent #{a.id}: {a.thesis[:300]}", dsl=dsl,
                 kind=dsl.get("kind", "equity"), source="ai", tags=["agent"], version=1)
    db.add(s)
    await db.flush()
    db.add(StrategyVersion(strategy_id=s.id, version=1, dsl=dsl, note=f"thesis agent #{a.id}"))
    dep_in = DeploymentIn(strategy_id=s.id, mode=mode, capital=float(mandate.get("capital") or 500_000),
                          risk_limits=RiskLimitsIn(max_loss_per_day=float(mandate["max_loss"]) if mandate.get("max_loss") else None),
                          notify_channels=["in_app"], acknowledge_risk=True)
    dep = await dep_routes.deploy(dep_in, user, db, request)
    now = utcnow()
    a.strategy_id, a.deployment_id, a.mandate = s.id, dep.id, mandate
    a.launched_at, a.expires_at = now, now + timedelta(days=int(mandate.get("days") or 30))
    a.status, a.pnl, a.journal_cursor = "running", 0.0, 0
    a.review = {"peak_pnl": 0.0, "invalidated": []}
    await add_event(db, a, "launch", f"Launched on {mode}", f"Deployment #{dep.id} with ₹{float(mandate.get('capital') or 0):,.0f}; "
                    f"runs until {a.expires_at:%d %b %Y}. The agent reviews itself every few minutes and pauses on "
                    f"invalidation or when the ₹{float(mandate.get('max_loss') or 0):,.0f} loss budget is used up.", "good",
                    {"deployment_id": dep.id, "strategy_id": s.id})


@router.post("/{agent_id}/launch", response_model=AgentOut)
async def launch(agent_id: int, body: AgentLaunch, user: CurrentUser, db: DB, request: Request) -> AgentOut:
    a = await _owned(db, user.id, agent_id)
    await _launch(db, user, a, body, request)
    await audit(db, "agent.launch", user_id=user.id, entity_type="agent", entity_id=a.id, ip=client_ip(request),
                payload={"deployment_id": a.deployment_id, "mode": (a.mandate or {}).get("mode")})
    await db.commit()
    return await _out(db, a)


async def _control(db: DB, user: Any, agent_id: int, action: str, request: Request, square_off: bool = False) -> Agent:
    user_id = user.id
    a = await _owned(db, user_id, agent_id)
    dep = await db.get(Deployment, a.deployment_id) if a.deployment_id else None
    if dep is None:
        raise HTTPException(409, "Agent has no deployment")
    if action == "pause":
        if a.status != "running":
            raise HTTPException(409, f"Agent is {a.status}")
        await control_deployment(db, dep, "pause")
        a.status = "paused"
    elif action == "resume":
        if a.status not in ("paused", "invalidated"):
            raise HTTPException(409, f"Agent is {a.status}")
        from broker_gateway.risk import global_kill_engaged

        if user.kill_switch or await global_kill_engaged(db):
            raise HTTPException(409, "Kill switch is engaged - release it before resuming")
        await control_deployment(db, dep, "resume")
        a.status = "running"
    else:
        if a.status not in ("running", "paused", "invalidated"):
            raise HTTPException(409, f"Agent is {a.status}")
        await control_deployment(db, dep, "stop", square_off=square_off)
        a.status = "stopped"
    await add_event(db, a, "control", {"pause": "Paused by you", "resume": "Resumed by you", "stop": "Stopped by you"}[action],
                    "Open positions were squared off." if square_off else "", "info")
    await audit(db, f"agent.{action}", user_id=user_id, entity_type="agent", entity_id=a.id, ip=client_ip(request))
    await db.commit()
    return a


@router.post("/{agent_id}/pause", response_model=AgentOut)
async def pause(agent_id: int, user: CurrentUser, db: DB, request: Request) -> AgentOut:
    return await _out(db, await _control(db, user, agent_id, "pause", request))


@router.post("/{agent_id}/resume", response_model=AgentOut)
async def resume(agent_id: int, user: CurrentUser, db: DB, request: Request) -> AgentOut:
    return await _out(db, await _control(db, user, agent_id, "resume", request))


@router.post("/{agent_id}/stop", response_model=AgentOut)
async def stop(agent_id: int, user: CurrentUser, db: DB, request: Request, square_off: bool = True) -> AgentOut:
    return await _out(db, await _control(db, user, agent_id, "stop", request, square_off))


@router.post("/{agent_id}/review", response_model=AgentOut)
async def review_now(agent_id: int, user: CurrentUser, db: DB) -> AgentOut:
    a = await _owned(db, user.id, agent_id)
    await review_agent(db, a)
    await add_event(db, a, "review", "Reviewed on request",
                    f"Live P&L ₹{a.pnl:,.0f}; drift: {(a.review or {}).get('drift_status', 'n/a').replace('_', ' ')}.")
    return await _out(db, a)


@router.delete("/{agent_id}", response_model=Message)
async def delete_agent(agent_id: int, user: CurrentUser, db: DB, request: Request) -> Message:
    a = await _owned(db, user.id, agent_id)
    if a.status in ("running", "paused", "invalidated") and a.deployment_id:
        dep = await db.get(Deployment, a.deployment_id)
        if dep is not None and dep.status not in ("stopped", "squared_off"):
            await control_deployment(db, dep, "stop", square_off=True)
    for d in (await db.execute(select(AgentDesk).where(AgentDesk.user_id == user.id))).scalars():
        if a.id in (d.agent_ids or []):
            d.agent_ids = [i for i in d.agent_ids if i != a.id]
    await audit(db, "agent.delete", user_id=user.id, entity_type="agent", entity_id=a.id, ip=client_ip(request))
    await db.delete(a)
    return Message(message="Agent deleted (its strategy and order history are kept)")
