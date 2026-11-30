"""Thesis agents: pipeline, validation, launch, reviews (journal, invalidation, mandate), desks and isolation."""

from __future__ import annotations

import time
import uuid

from tests.conftest import register

THESIS = "HDFC Bank will outperform over the next few weeks as credit growth picks up. I'm wrong if it closes below 800."


def _user(client) -> dict[str, str]:
    tok = register(client, f"agent-{uuid.uuid4().hex[:8]}@example.com")
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _wait(client, h, agent_id: int, timeout: float = 90) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        a = client.get(f"/api/agents/{agent_id}", headers=h).json()
        if a["status"] not in ("draft", "validating"):
            return a
        time.sleep(0.3)
    raise AssertionError(f"agent {agent_id} still validating")


def _run(client, fn):
    from algo_db.session import session_scope

    async def go():
        async with session_scope() as db:
            return await fn(db)

    return client.portal.call(go)


def test_agent_pipeline_validates_launches_and_journals(client):
    h = _user(client)
    assert len(client.get("/api/agents/examples", headers=h).json()) >= 5
    r = client.post("/api/agents", json={"thesis": THESIS, "mandate": {"capital": 400000, "days": 20}}, headers=h)
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["status"] == "validating" and a["direction"] == "bullish" and a["symbols"] == ["NSE:HDFCBANK"]
    assert a["spec"]["horizon"] == "positional"
    inv = a["spec"]["invalidations"][0]
    assert (inv["symbol"], inv["op"], inv["level"], inv["basis"]) == ("NSE:HDFCBANK", "<", 800.0, "close")
    assert not inv.get("breached_at_research")
    assert a["research"]["evidence"] and 0 <= a["research"]["alignment"] <= 100
    assert a["dsl"]["universe"]["symbols"] == ["NSE:HDFCBANK"] and "short" not in a["dsl"]["entry"]
    assert "Buys when" in a["rules_summary"]
    assert a["mandate"]["max_loss"] == 20000.0 and a["mandate"]["mode"] == "paper"

    a = _wait(client, h, a["id"])
    assert a["status"] in ("ready", "weak"), a
    v = a["validation"]
    assert 0 <= v["confidence"] <= 100 and v["checks"] and v["metrics"]["trades"] is not None
    assert a["equity_curve"] and a["backtest_status"] == "completed"
    # launching a weak agent needs an explicit acknowledgement
    if a["status"] == "weak":
        r = client.post(f"/api/agents/{a['id']}/launch", json={"acknowledge_risk": True}, headers=h)
        assert r.status_code == 409
    r = client.post(f"/api/agents/{a['id']}/launch", json={"acknowledge_risk": False, "accept_weak": True}, headers=h)
    assert r.status_code == 422
    r = client.post(f"/api/agents/{a['id']}/launch", json={"acknowledge_risk": True, "accept_weak": True}, headers=h)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["status"] == "running" and a["deployment_id"] and a["strategy_id"] and a["deployment_status"] == "running"
    assert a["expires_at"] is not None
    dep = client.get(f"/api/deployments/{a['deployment_id']}", headers=h).json()
    assert dep["mode"] == "paper" and dep["risk_limits"]["capital"] == 400000
    # a second launch is refused
    assert client.post(f"/api/agents/{a['id']}/launch", json={"acknowledge_risk": True, "accept_weak": True},
                       headers=h).status_code == 409

    kinds = [e["kind"] for e in client.get(f"/api/agents/{a['id']}/journal", headers=h).json()]
    for k in ("note", "research", "rules", "validation", "launch"):
        assert k in kinds, kinds

    # runner decisions are narrated in plain English on the next review
    async def log_fill(db):
        from algo_db.models import DeploymentLog

        db.add(DeploymentLog(deployment_id=a["deployment_id"], level="order",
                             message="BUY 120 NSE:HDFCBANK (entry signal) -> complete @ 1701.5"))

    _run(client, log_fill)
    a = client.post(f"/api/agents/{a['id']}/review", headers=h).json()
    decisions = client.get(f"/api/agents/{a['id']}/journal?kind=decision", headers=h).json()
    assert decisions and decisions[0]["title"] == "Bought 120 HDFCBANK at ₹1,701.50"
    assert "entry rule fired" in decisions[0]["body"]
    assert a["review"]["drift_status"] in ("on_track", "below_expectation", "above_expectation", "drawdown_breach")

    # pause / resume / stop are mirrored on the deployment
    assert client.post(f"/api/agents/{a['id']}/pause", headers=h).json()["status"] == "paused"
    assert client.get(f"/api/deployments/{a['deployment_id']}", headers=h).json()["status"] == "paused"
    assert client.post(f"/api/agents/{a['id']}/resume", headers=h).json()["status"] == "running"
    a = client.post(f"/api/agents/{a['id']}/stop", headers=h).json()
    assert a["status"] == "stopped" and a["deployment_status"] in ("stopped", "squared_off")


def test_review_pauses_on_invalidation_and_loss_budget(client):
    h = _user(client)
    # a kill level that is already true blocks the launch
    bad = client.post("/api/agents", json={"thesis": "Reliance will rally over the coming weeks; invalidate if it trades below 5000"},
                      headers=h).json()
    bad = _wait(client, h, bad["id"])
    assert bad["spec"]["invalidations"][0]["breached_at_research"] is True
    r = client.post(f"/api/agents/{bad['id']}/launch", json={"acknowledge_risk": True, "accept_weak": True}, headers=h)
    assert r.status_code == 409 and "already true" in r.json()["detail"]

    a = client.post("/api/agents", json={"thesis": "Reliance will rally over the coming weeks; invalidate if it trades below 900",
                                         "mandate": {"capital": 300000, "max_loss": 15000}}, headers=h).json()
    a = _wait(client, h, a["id"])
    assert a["spec"]["invalidations"][0]["level"] == 900.0 and a["spec"]["invalidations"][0]["basis"] == "price"
    a = client.post(f"/api/agents/{a['id']}/launch", json={"acknowledge_risk": True, "accept_weak": True}, headers=h).json()
    assert a["status"] == "running"

    # the market "moves": the kill level is now above the simulated price, so the next review invalidates and pauses
    async def move(db):
        from algo_db.models import Agent

        ag = await db.get(Agent, a["id"])
        spec = dict(ag.spec)
        spec["invalidations"] = [{**spec["invalidations"][0], "level": 5000.0}]
        ag.spec = spec

    _run(client, move)
    a = client.post(f"/api/agents/{a['id']}/review", headers=h).json()
    assert a["status"] == "invalidated" and a["deployment_status"] == "paused"
    j = client.get(f"/api/agents/{a['id']}/journal?kind=invalidation", headers=h).json()
    assert j and j[0]["level"] == "bad" and "trades below" in j[0]["body"]
    notes = client.get("/api/notifications", headers=h).json()
    assert any("invalidated" in n["title"] for n in notes["items"])
    # resuming is the user's call; then a loss beyond the budget pauses it again
    assert client.post(f"/api/agents/{a['id']}/resume", headers=h).json()["status"] == "running"

    async def lose(db):
        from algo_db.models import Deployment

        dep = await db.get(Deployment, a["deployment_id"])
        dep.pnl_realised = -16000.0

    _run(client, lose)
    a = client.post(f"/api/agents/{a['id']}/review", headers=h).json()
    assert a["status"] == "paused" and a["pnl"] == -16000.0
    assert client.get(f"/api/agents/{a['id']}/journal?kind=mandate", headers=h).json()[0]["title"] == "Loss budget exhausted"

    # term end stops (and squares off) the deployment
    async def expire(db):
        from datetime import timedelta

        from algo_common.timeutils import utcnow
        from algo_db.models import Agent

        ag = await db.get(Agent, a["id"])
        ag.expires_at = utcnow() - timedelta(minutes=1)

    _run(client, expire)
    a = client.post(f"/api/agents/{a['id']}/review", headers=h).json()
    assert a["status"] == "expired" and a["deployment_status"] in ("stopped", "squared_off")


def test_options_thesis_desk_and_isolation(client):
    h = _user(client)
    r = client.post("/api/agents", json={"thesis": "Nifty will stay range-bound until the RBI policy, sell premium",
                                         "name": "Range NIFTY"}, headers=h)
    assert r.status_code == 201, r.text
    opt = r.json()
    assert opt["direction"] == "range" and opt["dsl"]["kind"] == "options" and len(opt["dsl"]["legs"]) == 4
    assert "premium" in opt["rules_summary"]
    eq = client.post("/api/agents", json={"thesis": "Gold will keep rising this quarter"}, headers=h).json()
    assert eq["dsl"]["universe"]["symbols"] == ["MCX:GOLD"] and eq["dsl"]["product"] == "NRML"
    opt, eq = _wait(client, h, opt["id"]), _wait(client, h, eq["id"])

    r = client.post("/api/agents/desks", json={"name": "Core desk", "allocation": "inverse_vol", "capital": 1000000,
                                               "agent_ids": [opt["id"], eq["id"]]}, headers=h)
    assert r.status_code == 201, r.text
    desk = r.json()
    an = desk["analysis"]
    assert an["available"] and abs(sum(w["weight"] for w in an["weights"]) - 1) < 1e-6
    assert len(an["correlation"]["matrix"]) == len(an["weights"]) and an["equity_curve"]
    assert [x["id"] for x in client.get("/api/agents/desks", headers=h).json()] == [desk["id"]]

    # other users cannot see or use these agents
    other = _user(client)
    assert client.get(f"/api/agents/{opt['id']}", headers=other).status_code == 404
    assert client.post("/api/agents/desks", json={"name": "x", "agent_ids": [opt["id"]]}, headers=other).status_code == 422
    assert client.get(f"/api/agents/desks/{desk['id']}", headers=other).status_code == 404

    res = client.post(f"/api/agents/desks/{desk['id']}/launch", headers=h).json()
    assert sorted(res["launched"]) == sorted([opt["id"], eq["id"]]), res
    caps = [client.get(f"/api/agents/{i}", headers=h).json()["capital"] for i in res["launched"]]
    assert abs(sum(caps) - 1_000_000) < 50
    # deleting an agent stops it and removes it from desks
    assert client.delete(f"/api/agents/{eq['id']}", headers=h).status_code == 200
    assert client.get(f"/api/agents/desks/{desk['id']}", headers=h).json()["agent_ids"] == [opt["id"]]
    data = client.get("/api/account/export", headers=h)
    assert data.status_code == 200 and data.json()["agents"] and data.json()["agent_desks"] and data.json()["agent_events"]


def test_revise_and_validation_errors(client):
    h = _user(client)
    assert client.post("/api/agents", json={"thesis": "short"}, headers=h).status_code == 422
    a = client.post("/api/agents", json={"thesis": "Bearish on Infosys today after weak guidance"}, headers=h).json()
    assert a["dsl"]["product"] == "MIS" and "long" not in a["dsl"]["entry"] and "short" in a["dsl"]["entry"]
    a = _wait(client, h, a["id"])
    r = client.post(f"/api/agents/{a['id']}/revise", json={"thesis": "Infosys will grind higher for the next two months"},
                    headers=h)
    assert r.status_code == 200 and r.json()["direction"] == "bullish" and r.json()["status"] == "validating"
    r = client.patch(f"/api/agents/{a['id']}", json={"name": "INFY swing", "mandate": {"max_loss": 9000, "days": 45}}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "INFY swing" and r.json()["mandate"]["days"] == 45
