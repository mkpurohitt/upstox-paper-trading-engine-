"""Thesis agents: parsing, evidence, rules, validation scoring, drift and desk maths (pure functions)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from ai_agent import thesis as th
from strategy_engine.dsl import StrategyDSL


@pytest.mark.parametrize(
    ("text", "direction", "instrument", "horizon"),
    [
        ("HDFC Bank will outperform over the next few weeks. I'm wrong if it closes below 900.", "bullish", "equity", "positional"),
        ("Nifty will stay range-bound until the RBI policy; sell premium", "range", "options", "swing"),
        ("Bearish on Infosys today after weak guidance", "bearish", "equity", "intraday"),
        ("Expect a big move in Nifty either way after the election results", "volatile", "options", "swing"),
        ("Bank Nifty will rally into the budget, invalidate if it closes below 55000", "bullish", "options", "swing"),
        ("markets will fall", "bearish", "options", "swing"),
    ],
)
def test_parse_direction_instrument_horizon(text, direction, instrument, horizon):
    s = th.parse_thesis(text)
    assert (s.direction, s.instrument, s.horizon) == (direction, instrument, horizon)
    assert s.symbols


def test_invalidation_clause_does_not_flip_the_direction():
    # "falls" / "below" live only in the kill clause; the view itself is bullish
    s = th.parse_thesis("TCS will grind higher this month; exit if it falls below 3000")
    assert s.direction == "bullish"
    inv = s.invalidations[0]
    assert (inv.symbol, inv.op, inv.level, inv.basis) == ("NSE:TCS", "<", 3000.0, "price")
    assert inv.describe() == "TCS trades below ₹3,000.00"


def test_percentage_and_default_invalidations_resolve_against_price():
    s = th.parse_thesis("Bullish on SBI; I'm wrong if it drops 6%")
    inv = s.invalidations[0]
    assert inv.level is None and inv.pct == 6.0 and inv.op == "<"
    assert inv.resolve(800.0).level == 752.0
    d = th.parse_thesis("Infosys looks strong").invalidations[0]
    assert d.pct == 8.0 and d.text.startswith("default")
    idx = th.parse_thesis("Bank Nifty will rally, invalidate if it closes below 55000").invalidations[0]
    assert idx.describe() == "BANKNIFTY closes below 55,000.00"  # index levels are points, not rupees


def test_rules_match_the_view_and_validate():
    for text in ("HDFC Bank will outperform over the next few weeks", "Bearish on Infosys today", "Gold will keep rising this quarter",
                 "Nifty will stay range-bound, sell premium", "Expect a big move in Bank Nifty either way"):
        spec = th.parse_thesis(text)
        dsl, summary = th.draft_rules(text, spec, th.mandate_defaults({"capital": 300_000}))
        StrategyDSL.model_validate(dsl)
        assert "agent" in dsl["tags"] and summary
        if spec.direction == "bullish" and dsl["kind"] == "equity":
            assert "short" not in dsl["entry"] and dsl["exit"]["stop_loss"]["type"] == "atr"
        if spec.direction == "bearish" and dsl["kind"] == "equity":
            assert "long" not in dsl["entry"] and dsl["product"] == "MIS"  # no overnight cash shorts in India
    gold, _ = th.draft_rules("Gold will keep rising this quarter", th.parse_thesis("Gold will keep rising this quarter"))
    assert gold["universe"]["symbols"] == ["MCX:GOLD"] and gold["product"] == "NRML"


def _frame(trend: float, n: int = 400, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(trend + rng.normal(0, 0.01, n)))
    idx = pd.date_range("2025-01-01", periods=n, freq="B", tz="Asia/Kolkata")
    return pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e5}, index=idx)


def test_evidence_supports_a_view_that_agrees_with_the_tape():
    up = _frame(0.003)
    ev_bull, stats = th.evidence_for_frame(up, "bullish", "X")
    ev_bear, _ = th.evidence_for_frame(up, "bearish", "X")
    assert th.alignment(ev_bull) > 60 > 40 > th.alignment(ev_bear)
    assert stats["trend"] == "bullish" and stats["ret_3m_pct"] > 0
    short, _ = th.evidence_for_frame(up.tail(30), "bullish", "X")
    assert short[0]["stance"] == "neutral"
    assert th.alignment([]) == 50


def _curve(daily_ret: float, days: int = 300, start: float = 1e6) -> list[dict]:
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    rng = np.random.default_rng(3)
    v = start * np.cumprod(1 + daily_ret + rng.normal(0, 0.004, days))
    return [{"ts": (t0 + timedelta(days=i)).isoformat(), "value": float(x)} for i, x in enumerate(v)]


def test_evaluate_scores_and_caps_small_samples():
    good = th.evaluate({"trades": 60, "total_return_pct": 25, "profit_factor": 1.6, "max_drawdown_pct": -8},
                       _curve(0.001), {"monte_carlo": {"runs": 500, "probability_of_profit": 0.8, "risk_of_ruin": 0.0}}, 70)
    assert good["verdict"] == "ready" and good["confidence"] >= 80
    assert good["split"]["available"] and good["split"]["out_of_sample"]["return_pct"] > 0
    few = th.evaluate({"trades": 6, "total_return_pct": 25, "profit_factor": 3, "max_drawdown_pct": -2}, _curve(0.001),
                      {"monte_carlo": {"runs": 500, "probability_of_profit": 0.9}}, 90)
    assert few["confidence"] <= 45 and few["verdict"] == "weak"
    none = th.evaluate({"trades": 0}, [], {}, 50)
    assert none["verdict"] == "weak" and "never triggered" in none["headline"]


def test_invalidation_check_and_drift():
    inv = {"op": "<", "level": 100.0, "basis": "close"}
    assert th.check_invalidation(inv, price=90, close=101) is False  # intraday dip does not count for a close basis
    assert th.check_invalidation(inv, price=101, close=99) is True
    assert th.check_invalidation({**inv, "basis": "price"}, price=99, close=None) is True
    assert th.check_invalidation({"op": ">", "level": None}, 1, 1) is False
    band = th.expected_band(_curve(0.001), 1e6, 10)
    assert band and band["low"] < band["expected"] < band["high"]
    assert th.drift_state(band["low"] - 1, band, 0, -10, 1e6)["status"] == "below_expectation"
    assert th.drift_state(0, band, 200_000, -10, 1e6)["status"] == "drawdown_breach"  # 20% off the peak vs 10% backtest DD
    assert th.drift_state(band["expected"], band, 0, -10, 1e6)["status"] == "on_track"


def test_narration_of_runner_logs():
    t = th.narrate_log("order", "SELL 50 NSE:INFY (stop_loss) -> complete @ 1590.25")
    assert t == ("Sold 50 INFY at ₹1,590.25", "Sold because the stop-loss was hit.", "bad")
    assert th.narrate_log("signal", "BUY 10 NSE:SBIN (entry signal) @ ~812")[0] == "Signal: buy 10 SBIN"
    assert th.narrate_log("info", "heartbeat") is None


def test_desk_allocation_methods():
    a = {"id": 1, "name": "calm", "confidence": 80, "equity_curve": _curve(0.0005)}
    b = {"id": 2, "name": "wild", "confidence": 20, "equity_curve": [
        {"ts": p["ts"], "value": 1e6 + (p["value"] - 1e6) * 4} for p in _curve(0.0005)]}
    eq = th.desk_analysis([a, b], "equal", 1e6)
    assert [w["weight"] for w in eq["weights"]] == [0.5, 0.5]
    iv = th.desk_analysis([a, b], "inverse_vol", 1e6)
    w = {x["agent_id"]: x["weight"] for x in iv["weights"]}
    assert w[1] > w[2] and math.isclose(sum(w.values()), 1.0)
    cf = th.desk_analysis([a, b], "confidence", 1e6)
    assert {x["agent_id"]: x["weight"] for x in cf["weights"]}[1] == 0.8
    assert len(cf["correlation"]["matrix"]) == 2 and cf["metrics"]["days"] > 100
    assert th.desk_analysis([{"id": 3, "name": "x", "equity_curve": []}], "equal", 1e6)["available"] is False
