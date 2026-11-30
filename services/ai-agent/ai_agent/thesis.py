"""Thesis agents: turn a plain-English market view into researched, validated and monitored rules.

The pipeline is deliberately transparent - every step produces evidence a person can read:

1. ``parse_thesis``   direction, instruments, horizon and the conditions that would prove the view wrong
2. ``research``       market evidence for and against the view (trend, momentum, volatility, options, news)
3. ``draft_rules``    executable strategy DSL (built on the copilot's template drafting) + a plain-English summary
4. ``evaluate``       judge the validation backtest: in-sample vs out-of-sample, Monte Carlo, a 0-100 confidence score
5. ``check_*``        while running: thesis invalidation, live-vs-backtest drift and mandate limits
6. ``desk_analysis``  combine several agents into a portfolio (allocation, combined curve, correlations)

Nothing here places orders; the API/job layer launches paper or notify deployments through the normal deploy path.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from ai_agent import nlu
from ai_agent.drafts import draft_from_description
from algo_common.schemas.market import Interval
from algo_common.timeutils import IST, utcnow
from market_data.base import MarketDataProvider
from strategy_engine import indicators as ind
from strategy_engine.analytics.technical import trend_summary
from strategy_engine.data import candles_to_frame
from strategy_engine.dsl import StrategyDSL

OPTION_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX"}
DIRECTIONS = ("bullish", "bearish", "range", "volatile")

_DIR_PATTERNS: dict[str, list[str]] = {
    "bullish": [r"\bbull(?:ish)?\b", r"\b(?:go|goes|going|move|moves|head|heads|trend|grind)s?\s+(?:up|higher)\b", r"\brall(?:y|ies)\b",
                r"\boutperform", r"\bupside\b", r"\bbreak(?:s|ing)?\s*out\b", r"\brecover", r"\brise[sn]?\b", r"\brising\b",
                r"\bgain", r"\bnew highs?\b", r"\bre-?rat", r"\bupgrade", r"\bstrong\b", r"\bbuy(?:ing)?\b", r"\blong\b"],
    "bearish": [r"\bbear(?:ish)?\b", r"\b(?:fall|falls|falling|drop|drops|decline|declines|crash|slide|slides|sink|sinks)\b",
                r"\bcorrect(?:ion|s)?\b", r"\b(?:go|goes|going|move|moves|head|heads|trend)s?\s+(?:down|lower)\b", r"\bdownside\b",
                r"\bunderperform", r"\bsell[- ]?off\b", r"\bweak(?:en|ness)?\b", r"\bdowngrade", r"\bshort\b", r"\bnew lows?\b"],
    "range": [r"\brange[- ]?bound\b", r"\bsideways\b", r"\bconsolidat", r"\bflat\b", r"\bchoppy\b", r"\b(?:stay|stays|remain|remains|trade|trades)\s+"
              r"(?:between|within|in a range|range)", r"\bnot move much\b", r"\bcalm\b", r"\blow volatility\b", r"\bpremium decay\b",
              r"\btheta\b", r"\bpin(?:ned)?\b"],
    "volatile": [r"\bvolatil(?:e|ity)\s+(?:will\s+)?(?:spike|expand|rise|jump|increase)", r"\bbig move\b", r"\bsharp move\b",
                 r"\beither (?:way|direction|side)\b", r"\bswing wildly\b", r"\bexplosive\b", r"\bvix\s+(?:will\s+)?(?:spike|rise|jump)"],
}
_EVENT = re.compile(r"\b(?:budget|results|earnings|rbi|policy|fed|election|gdp|cpi|inflation data)\b", re.I)


@dataclass
class Invalidation:
    symbol: str
    op: str  # "<" or ">"
    level: float | None = None  # absolute price level
    pct: float | None = None  # or a % move from the price when the agent was researched
    basis: str = "close"  # close (daily close) | price (any trade)
    text: str = ""

    def resolve(self, ref_price: float | None) -> Invalidation:
        if self.level is None and self.pct is not None and ref_price:
            lvl = ref_price * (1 - self.pct / 100) if self.op == "<" else ref_price * (1 + self.pct / 100)
            return Invalidation(self.symbol, self.op, round(lvl, 2), self.pct, self.basis, self.text)
        return self

    def describe(self) -> str:
        what = "closes" if self.basis == "close" else "trades"
        side = "below" if self.op == "<" else "above"
        unit = "" if self.symbol.startswith(("NSE_INDEX:", "BSE_INDEX:")) else "₹"
        lvl = f"{unit}{self.level:,.2f}" if self.level is not None else f"{self.pct:g}% from entry"
        return f"{nlu.underlying_of(self.symbol)} {what} {side} {lvl}"


@dataclass
class ThesisSpec:
    direction: str
    symbols: list[str]  # research instruments (indices / equities / commodities)
    underlying: str | None  # options underlying when the view is expressed with options
    horizon: str  # intraday | swing | positional
    instrument: str  # equity | options
    invalidations: list[Invalidation] = field(default_factory=list)
    event: str | None = None
    confidence_words: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["invalidations"] = [asdict(i) | {"describe": i.describe()} for i in self.invalidations]
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> ThesisSpec:
        inv = [Invalidation(**{k: v for k, v in i.items() if k in Invalidation.__dataclass_fields__}) for i in d.get("invalidations", [])]
        keys = {k: v for k, v in d.items() if k in ThesisSpec.__dataclass_fields__ and k != "invalidations"}
        return ThesisSpec(**keys, invalidations=inv)


# ================================================================== 1. parse
def _direction(low: str) -> tuple[str, dict[str, int]]:
    scores = {k: sum(len(re.findall(p, low)) for p in pats) for k, pats in _DIR_PATTERNS.items()}
    # an explicit range / volatility view beats incidental directional words ("won't fall much, stays in a range")
    if scores["volatile"] and scores["volatile"] >= scores["range"]:
        return "volatile", scores
    if scores["range"]:
        return "range", scores
    if scores["bullish"] == scores["bearish"] == 0:
        return "bullish", scores
    return ("bullish" if scores["bullish"] >= scores["bearish"] else "bearish"), scores


def _strip_invalidation(low: str) -> str:
    """The directional read must ignore the 'wrong if it falls below X' clause."""
    return re.sub(r"\b(?:invalidat\w*|wrong|exit|stop|abort|give up|unless|cut)\b[^.;]*", " ", low)


_INV_RX = re.compile(
    r"(?:invalidat\w*|(?:i(?:'m| am)?|i'd be|thesis is|view is)?\s*wrong|exit(?: everything)?|stop(?: out)?|abort|give up|cut(?: it)?|unless)"
    r"\s*(?:the\s+(?:thesis|view|idea)\s*)?(?:if|when|once|should)?\s*(?P<what>[a-z0-9 &.'-]{0,40}?)\s*"
    r"(?P<verb>closes?|closing|settles?|trades?|falls?|drops?|declines?|slips?|breaks?|goes|moves?|rises?|crosses?|is)?\s*"
    r"(?P<dir>below|under|beneath|above|over|past|beyond)\s*(?:₹|rs\.?|inr)?\s*(?P<num>[\d,]+(?:\.\d+)?)\s*(?P<pct>%|percent)?",
    re.I,
)
_INV_PCT_RX = re.compile(
    r"(?:invalidat\w*|wrong|exit|stop|abort|give up|cut)\s*(?:if|when|once)?\s*(?P<what>[a-z0-9 &.'-]{0,40}?)\s*"
    r"(?P<verb>falls?|drops?|declines?|slips?|rises?|gains?|jumps?)\s*(?:more than|over|by)?\s*(?P<num>\d+(?:\.\d+)?)\s*(?:%|percent)",
    re.I,
)


def _invalidations(text: str, primary: str | None, direction: str) -> list[Invalidation]:
    out: list[Invalidation] = []
    for m in _INV_RX.finditer(text):
        sym = (nlu.find_symbols(m.group("what") or "") or [primary])[0]
        if sym is None:
            continue
        op = "<" if m.group("dir").lower() in ("below", "under", "beneath") else ">"
        num = float(m.group("num").replace(",", ""))
        basis = "close" if re.search(r"clos|settl", (m.group("verb") or "") + m.group(0), re.I) else "price"
        if m.group("pct"):
            out.append(Invalidation(sym, op, None, num, basis, m.group(0).strip()))
        elif num > 0:
            out.append(Invalidation(sym, op, num, None, basis, m.group(0).strip()))
    for m in _INV_PCT_RX.finditer(text):
        if any(m.start() <= text.find(i.text) <= m.end() for i in out if i.text):
            continue
        sym = (nlu.find_symbols(m.group("what") or "") or [primary])[0]
        if sym is None:
            continue
        op = "<" if re.match(r"fall|drop|declin|slip", m.group("verb"), re.I) else ">"
        out.append(Invalidation(sym, op, None, float(m.group("num")), "close", m.group(0).strip()))
    if not out and primary and direction in ("bullish", "bearish"):
        # no explicit kill condition: the agent uses a default one so it can never silently drift from the idea
        out.append(Invalidation(primary, "<" if direction == "bullish" else ">", None, 8.0, "close", "default: 8% adverse close"))
    return out[:4]


def parse_thesis(text: str) -> ThesisSpec:
    text = re.sub(r"\s+", " ", text).strip()
    low = text.lower()
    direction, _ = _direction(_strip_invalidation(low))
    syms = nlu.find_symbols(text)
    # instruments named only in the invalidation clause are not what the thesis trades
    main_syms = nlu.find_symbols(_strip_invalidation(low)) or syms
    equities = [s for s in main_syms if s.startswith(("NSE:", "BSE:"))]
    indices = [s for s in main_syms if s.startswith(("NSE_INDEX:", "BSE_INDEX:"))]
    commodities = [s for s in main_syms if s.startswith("MCX:")]
    notes: list[str] = []
    if not main_syms:
        indices = ["NSE_INDEX:NIFTY"]
        notes.append("no instrument named - using NIFTY 50")
    research_syms = (equities + indices + commodities)[:3]
    primary = research_syms[0]
    if re.search(r"\bintraday\b|\btoday\b|\bthis session\b|\bscalp", low):
        horizon = "intraday"
    elif re.search(r"\bweeks?\b|\bmonths?\b|\bquarter\b|\bpositional\b|\blong[- ]term\b|\bby (?:march|june|september|december|diwali|budget)",
                   low):
        horizon = "positional"
    else:
        horizon = "swing"
    und = None
    index_und = next((nlu.underlying_of(s) for s in indices if nlu.underlying_of(s) in OPTION_UNDERLYINGS), None)
    wants_options = bool(re.search(r"\boptions?\b|\bstraddle|\bstrangle|\bcondor|\bspread\b|\bcalls?\b|\bputs?\b|\bpremium\b", low))
    if direction in ("range", "volatile"):
        und = index_und or (nlu.underlying_of(equities[0]) if equities else "NIFTY")
        instrument = "options"
    elif not equities and (index_und or wants_options):
        und = index_und or "NIFTY"
        instrument = "options"
        if not wants_options:
            notes.append(f"{und} is an index - the view is expressed with a defined-risk option spread")
    elif wants_options and equities:
        und = nlu.underlying_of(equities[0])
        instrument = "options"
    else:
        instrument = "equity"
    if commodities and instrument == "equity" and not equities:
        notes.append("commodity views are researched and paper-traded on the MCX continuous price")
    ev = _EVENT.search(low)
    words = re.findall(r"\b(?:definitely|certainly|sure|likely|probably|maybe|might|could|expect|think|believe)\b", low)
    spec = ThesisSpec(direction, research_syms, und, horizon, instrument, [], ev.group(0).lower() if ev else None, words, notes)
    spec.invalidations = _invalidations(text, primary, direction)
    return spec


# ================================================================== 2. research
def _stance(supports: bool | None) -> str:
    return "neutral" if supports is None else ("supports" if supports else "contradicts")


def _pct(a: float, b: float) -> float:
    return (a / b - 1) * 100 if b else 0.0


def evidence_for_frame(df: pd.DataFrame, direction: str, label: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Evidence items for one instrument's daily history (pure: unit-testable without a provider)."""
    ev: list[dict[str, Any]] = []
    if len(df) < 60:
        return [{"label": f"{label}: history", "value": f"{len(df)} bars", "stance": "neutral",
                 "detail": "Not enough history to judge trend or volatility."}], {}
    close = df["close"]
    last = float(close.iloc[-1])
    ts = trend_summary(df)
    r1m = _pct(last, float(close.iloc[-22])) if len(close) > 22 else 0.0
    r3m = _pct(last, float(close.iloc[-64])) if len(close) > 64 else 0.0
    sma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else float(close.mean())
    rets = np.log(close).diff().dropna()
    rv20 = float(rets.tail(20).std() * math.sqrt(252) * 100)
    rv_hist = rets.rolling(20).std().dropna() * math.sqrt(252) * 100
    rv_med = float(rv_hist.tail(252).median()) if len(rv_hist) else rv20
    atr_pct = float(ind.atr(df).iloc[-1] / last * 100)
    hi52, lo52 = float(df["high"].tail(252).max()), float(df["low"].tail(252).min())
    bull, bear = direction == "bullish", direction == "bearish"
    trend = ts.get("trend", "neutral")

    def directional(up: bool | None) -> bool | None:
        if up is None or direction not in ("bullish", "bearish"):
            return None
        return up if bull else not up

    ev.append({"label": f"{label}: trend", "value": f"{trend} (score {ts.get('score', 0):+d})",
               "stance": _stance(directional(None if trend == "neutral" else trend == "bullish")
                                 if direction in ("bullish", "bearish") else (trend == "neutral" if direction == "range" else None)),
               "detail": f"Close {'above' if last > ts.get('ema20', last) else 'below'} the 20-day EMA, 20 EMA "
                         f"{'above' if ts.get('ema20', 0) > ts.get('ema50', 0) else 'below'} the 50 EMA, Supertrend {ts.get('supertrend')}."})
    ev.append({"label": f"{label}: momentum", "value": f"1M {r1m:+.1f}% · 3M {r3m:+.1f}%",
               "stance": _stance(directional(r3m > 0) if abs(r3m) > 1 else None),
               "detail": "Three-month price change; persistent moves tend to continue over weeks (time-series momentum)."})
    ev.append({"label": f"{label}: long-term trend", "value": f"{_pct(last, sma200):+.1f}% vs 200-day average",
               "stance": _stance(directional(last > sma200)),
               "detail": "Above the 200-day average is the classic definition of a primary uptrend."})
    rsi = float(ts.get("rsi", 50))
    rsi_supports: bool | None = None
    if rsi >= 70:
        rsi_supports = False if bull else (True if bear else None)
    elif rsi <= 30:
        rsi_supports = True if bull else (False if bear else None)
    ev.append({"label": f"{label}: RSI(14)", "value": f"{rsi:.0f}", "stance": _stance(rsi_supports),
               "detail": "Overbought (>70) entries are stretched; oversold (<30) entries have room to mean-revert."
               if rsi_supports is not None else "Neither stretched nor washed out."})
    adx = float(ts.get("adx", 20))
    if direction == "range":
        ev.append({"label": f"{label}: trend strength", "value": f"ADX {adx:.0f}", "stance": _stance(adx < 22),
                   "detail": "A low ADX means no established trend, which suits a range view."})
    elif direction in ("bullish", "bearish"):
        ev.append({"label": f"{label}: trend strength", "value": f"ADX {adx:.0f}", "stance": _stance(True if adx >= 25 else None),
                   "detail": "ADX above 25 confirms a trending market; below 20 directional trades whipsaw more."})
    vol_rel = rv20 / rv_med if rv_med else 1.0
    vol_supports: bool | None = None
    if direction == "range":
        vol_supports = vol_rel <= 1.0
    elif direction == "volatile":
        vol_supports = vol_rel <= 0.9  # buying volatility is cheaper when it is compressed
    ev.append({"label": f"{label}: volatility", "value": f"{rv20:.1f}% (1y median {rv_med:.1f}%)", "stance": _stance(vol_supports),
               "detail": f"20-day realised volatility; average daily range (ATR) is {atr_pct:.2f}% of price."})
    ev.append({"label": f"{label}: 52-week range", "value": f"{_pct(last, hi52):+.1f}% from high · {_pct(last, lo52):+.1f}% from low",
               "stance": _stance(directional(last >= hi52 * 0.97) if (last >= hi52 * 0.97 or last <= lo52 * 1.03) else None),
               "detail": "Prices pressing on a 52-week extreme often extend in that direction."})
    stats = {"last": round(last, 2), "ret_1m_pct": round(r1m, 2), "ret_3m_pct": round(r3m, 2), "rv20_pct": round(rv20, 2),
             "rv_median_pct": round(rv_med, 2), "atr_pct": round(atr_pct, 2), "rsi": round(rsi, 1), "adx": round(adx, 1),
             "trend": trend, "high_52w": round(hi52, 2), "low_52w": round(lo52, 2), "sma200": round(sma200, 2)}
    return ev, stats


def alignment(evidence: list[dict[str, Any]]) -> int:
    sup = sum(1 for e in evidence if e["stance"] == "supports")
    con = sum(1 for e in evidence if e["stance"] == "contradicts")
    if sup + con == 0:
        return 50
    return round(50 + 50 * (sup - con) / (sup + con))


async def research(provider: MarketDataProvider, spec: ThesisSpec, news: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Collect evidence for and against the thesis. ``news`` = recent headlines already tagged with tickers/sentiment."""
    end = utcnow()
    evidence: list[dict[str, Any]] = []
    stats: dict[str, Any] = {}
    for sym in spec.symbols:
        label = nlu.underlying_of(sym)
        try:
            candles = await provider.candles(sym, Interval.D1, end - timedelta(days=560), end)
        except Exception as exc:  # pragma: no cover - provider outage
            evidence.append({"label": f"{label}: data", "value": "unavailable", "stance": "neutral", "detail": str(exc)[:200]})
            continue
        ev, st = evidence_for_frame(candles_to_frame(candles), spec.direction, label)
        evidence.extend(ev)
        stats[sym] = st
    if spec.underlying and spec.instrument == "options":
        try:
            chain = await provider.option_chain(spec.underlying, strikes=8)
            atm = min(chain.rows, key=lambda r: abs(r.strike - chain.spot)) if chain.rows else None
            iv = (atm.call.iv + atm.put.iv) / 2 if atm and atm.call.iv and atm.put.iv else None
            rv = next((v.get("rv20_pct") for k, v in stats.items() if nlu.underlying_of(k) == spec.underlying), None)
            pcr = chain.pcr
            stats["options"] = {"underlying": spec.underlying, "expiry": chain.expiry.isoformat(), "atm_iv_pct": iv, "pcr": pcr,
                                "max_pain": chain.max_pain, "spot": chain.spot}
            if iv and rv:
                rich = iv > rv
                supports = rich if spec.direction == "range" else (not rich if spec.direction == "volatile" else None)
                evidence.append({"label": f"{spec.underlying}: implied vs realised", "value": f"IV {iv:.1f}% vs RV {rv:.1f}%",
                                 "stance": _stance(supports),
                                 "detail": "Selling premium pays when implied volatility exceeds what the market actually realises; "
                                           "buying it pays in the opposite case."})
            if pcr:
                tilt = True if pcr >= 1.2 else False if pcr <= 0.7 else None  # heavy put writing = support below the market
                evidence.append({"label": f"{spec.underlying}: put-call ratio", "value": f"{pcr:.2f}",
                                 "stance": _stance(None if tilt is None or spec.direction not in ("bullish", "bearish")
                                                   else (tilt if spec.direction == "bullish" else not tilt)),
                                 "detail": f"Open-interest PCR for the {chain.expiry:%d %b} expiry; max pain {chain.max_pain:g}."})
        except Exception as exc:  # options data is optional context
            evidence.append({"label": "options data", "value": "unavailable", "stance": "neutral", "detail": str(exc)[:160]})
    if news is not None:
        mine = [n for n in news if set(n.get("tickers") or []) & set(spec.symbols)] or []
        pos = sum(1 for n in mine if n.get("sentiment") == "positive")
        neg = sum(1 for n in mine if n.get("sentiment") == "negative")
        tilt = None if pos == neg else pos > neg
        evidence.append({"label": "news flow (7 days)", "value": f"{len(mine)} stories · {pos} positive · {neg} negative",
                         "stance": _stance(None if tilt is None or spec.direction not in ("bullish", "bearish")
                                           else (tilt if spec.direction == "bullish" else not tilt)),
                         "detail": "; ".join(n["title"][:110] for n in mine[:3]) or "No recent tagged headlines.",
                         "headlines": [{"title": n["title"][:200], "url": n.get("url"), "sentiment": n.get("sentiment")} for n in mine[:5]]})
    score = alignment(evidence)
    sup = [e for e in evidence if e["stance"] == "supports"]
    con = [e for e in evidence if e["stance"] == "contradicts"]
    brief = (f"The market evidence {'leans toward' if score >= 60 else 'leans against' if score <= 40 else 'is mixed on'} this "
             f"{spec.direction} view ({len(sup)} for, {len(con)} against). "
             + (f"Strongest support: {sup[0]['label'].split(': ')[-1]} — {sup[0]['value']}. " if sup else "")
             + (f"Main risk: {con[0]['label'].split(': ')[-1]} — {con[0]['value']}. " if con else "")
             + ("A scheduled event (" + spec.event + ") can move prices sharply either way. " if spec.event else ""))
    return {"evidence": evidence, "stats": stats, "alignment": score, "brief": brief.strip(), "as_of": end.isoformat(),
            "data_source": provider.name}


# ================================================================== 3. rules
def _drop_side(dsl: dict[str, Any], side: str) -> None:
    dsl.get("entry", {}).pop(side, None)
    dsl.get("exit", {}).pop(side, None)


_OPS = {"crosses_above": "crosses above", "crosses_below": "crosses below", ">": "is above", "<": "is below",
        ">=": "is at or above", "<=": "is at or below", "==": "equals"}


def _operand(o: dict[str, Any], inds: dict[str, dict[str, Any]]) -> str:
    t = o.get("type")
    if t == "const":
        return f"{float(o['value']):g}"
    if t == "price":
        return f"the {o.get('field', 'close')}"
    ref = str(o.get("ref", ""))
    base, _, sub = ref.partition(".")
    spec = inds.get(base)
    if spec is None:
        return ref
    params = ",".join(f"{v:g}" if isinstance(v, int | float) else str(v) for v in spec.get("params", {}).values())
    name = f"{spec['kind']}({params})" if params else spec["kind"]
    return f"{name} {sub}".strip() if sub else name


def _condition(c: dict[str, Any], inds: dict[str, dict[str, Any]]) -> str:
    k = c.get("kind")
    if k == "compare":
        return f"{_operand(c['left'], inds)} {_OPS.get(c['op'], c['op'])} {_operand(c['right'], inds)}"
    if k in ("all", "any"):
        parts = [_condition(x, inds) for x in c.get("conditions", [])]
        return (" and " if k == "all" else " or ").join(p for p in parts if p)
    if k == "pattern":
        return f"a {c['name'].replace('_', ' ')} pattern forms"
    if k == "time":
        return f"time is {('after ' + c['after']) if c.get('after') else ''}{' and ' if c.get('after') and c.get('before') else ''}" \
               f"{('before ' + c['before']) if c.get('before') else ''}"
    if k == "day_of_week":
        return "day is " + "/".join(c.get("days", []))
    return ""


def _stop(st: dict[str, Any] | None) -> str | None:
    if not st:
        return None
    if st["type"] == "percent":
        return f"{float(st['value']):g}%"
    if st["type"] == "atr":
        return f"{float(st['value']):g}x ATR({st.get('atr_period', 14)})"
    return f"{float(st['value']):g} points"


def describe_dsl(dsl: dict[str, Any]) -> str:
    """Plain-English rules for any strategy DSL the agent produces."""
    if dsl.get("kind") == "options":
        und = dsl.get("universe", {}).get("underlying") or "the index"
        legs = []
        for lg in dsl.get("legs", []):
            st = lg.get("strike", {})
            where = ("ATM" if not st.get("offset") else f"ATM{st['offset']:+d}") if st.get("mode", "ATM_OFFSET") == "ATM_OFFSET" else (
                f"{st.get('delta')} delta" if st.get("mode") == "DELTA" else f"~₹{st.get('premium')} premium")
            legs.append(f"{lg['action'].lower()} {lg.get('lots', 1)} lot {lg['option_type']} {where}")
        sch = dsl.get("schedule", {})
        ox = dsl.get("options_exit", {})
        expiry = {"current": "nearest weekly", "next": "next weekly", "monthly": "monthly"}.get((dsl.get("legs") or [{}])[0].get("expiry", "current"))
        out = (f"On {und} ({expiry} expiry): {', '.join(legs)}. Enters between {sch.get('entry_after') or 'the open'} and "
               f"{sch.get('entry_before') or 'the close'}; " + (f"squares off at {sch['square_off']}" if sch.get("square_off")
                                                                   else "holds the position across sessions"))
        if ox.get("combined_target_pct"):
            out += f"; takes profit at {ox['combined_target_pct']:g}% of the net premium"
        if ox.get("combined_stop_loss_pct"):
            out += f"; stops out at a {ox['combined_stop_loss_pct']:g}% premium loss"
        sl = [lg.get("stop_loss_pct") for lg in dsl.get("legs", []) if lg.get("stop_loss_pct")]
        if sl:
            out += f"; {sl[0]:g}% stop-loss on each short leg"
        return out + "."
    inds = {i["id"]: i for i in dsl.get("indicators", [])}
    syms = ", ".join(nlu.underlying_of(x) for x in dsl.get("universe", {}).get("symbols", [])) or "the universe"
    parts = [f"{dsl.get('timeframe', '1d')} bars on {syms} ({dsl.get('product', 'MIS')})."]
    for side in ("long", "short"):
        e = dsl.get("entry", {}).get(side)
        if e:
            parts.append(f"{'Buys' if side == 'long' else 'Sells short'} when {_condition(e, inds)}.")
        x = dsl.get("exit", {}).get(side)
        if x:
            parts.append(f"Exits the {side} when {_condition(x, inds)}.")
    ex = dsl.get("exit", {})
    risk = [f"stop-loss {_stop(ex.get('stop_loss'))}" if ex.get("stop_loss") else None,
            f"target {_stop(ex.get('target'))}" if ex.get("target") else None,
            f"trailing stop {_stop(ex.get('trailing_sl'))}" if ex.get("trailing_sl") else None,
            f"square-off {dsl['schedule']['square_off']}" if dsl.get("schedule", {}).get("square_off") else None]
    risk = [r for r in risk if r]
    if risk:
        parts.append("Risk: " + ", ".join(risk) + ".")
    sz = dsl.get("sizing", {})
    if sz.get("mode") == "capital_pct":
        parts.append(f"Sizing: {float(sz['value']):g}% of capital per position.")
    return " ".join(parts)


def draft_rules(text: str, spec: ThesisSpec, mandate: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
    """Strategy DSL expressing the thesis, validated against the schema, plus a plain-English summary."""
    mandate = mandate or {}
    low = text.lower()
    hints: list[str] = []
    if spec.instrument == "options":
        und = spec.underlying or "NIFTY"
        has_structure = re.search(r"straddle|strangle|condor|iron fly|butterfly|bull call|bear put", low)
        if not has_structure:
            structure = {"range": "iron condor", "volatile": "long straddle", "bullish": "bull call spread",
                         "bearish": "bear put spread"}[spec.direction]
            hints.append(f"{structure} on {und}")
        if spec.horizon == "positional":
            hints.append("monthly positional")
        elif spec.horizon == "swing":
            hints.append("positional")  # held across sessions on the weekly expiry instead of squared off daily
        prompt = f"{text}. {' '.join(hints)}" if hints else text
        if und not in prompt.upper():
            prompt += f" on {und}"
        dsl, expl = draft_from_description(prompt)
    else:
        prompt = text
        if spec.horizon == "intraday" or spec.direction == "bearish":
            # cash-market shorts must be intraday in India; a bearish stock view becomes an intraday short-only system
            prompt += " intraday 15m"
        elif spec.horizon in ("swing", "positional") and not re.search(r"\b\d+\s*(?:m|min|minute)\b|hourly|1h", low):
            prompt += " daily"
        dsl, expl = draft_from_description(prompt)
        if spec.direction == "bullish":
            _drop_side(dsl, "short")
        elif spec.direction == "bearish":
            _drop_side(dsl, "long")
            if "short" not in dsl.get("entry", {}):
                raise ValueError("could not express the bearish view as short entries")
        # trade exactly what the thesis is about (the template's default universe is only a placeholder)
        tradeable = [s for s in spec.symbols if s.startswith(("NSE:", "BSE:", "MCX:"))]
        if tradeable:
            dsl["universe"] = {"symbols": tradeable[:3]}
        if any(s.startswith("MCX:") for s in dsl["universe"].get("symbols", [])) and dsl.get("product") == "CNC":
            dsl["product"] = "NRML"  # commodity positions are carried as NRML, there is no delivery product
        ex = dsl.setdefault("exit", {})
        if dsl.get("timeframe") == "1d":
            # a multi-week view needs room: volatility-scaled stop, exits from the rules rather than a tight template target
            if not re.search(r"stop[- ]?loss|\bsl\b|% stop", low):
                ex["stop_loss"] = {"type": "atr", "value": 2.5, "atr_period": 14}
            if not re.search(r"target|take[- ]?profit|\btp\b", low):
                ex.pop("target", None)
            if "trailing" not in low:
                ex.pop("trailing_sl", None)
    # mandate -> sizing and risk
    cap = float(mandate.get("capital") or 0)
    if dsl.get("kind") == "equity" and cap > 0:
        per = max(1, len(dsl.get("universe", {}).get("symbols", [])))
        dsl["sizing"] = {"mode": "capital_pct", "value": round(min(100.0, 95.0 / per), 2)}
    # The mandate's loss budget is enforced on the live run (deployment risk limits + agent reviews), not baked into the
    # rules: a 3-year validation backtest must not stop at the first 5% drawdown.
    dsl["name"] = (mandate.get("name") or dsl.get("name") or "Thesis agent")[:120]
    dsl["description"] = f"Thesis agent: {text[:400]}"
    dsl["tags"] = [*(t for t in dsl.get("tags", []) if t not in ("copilot", "agent")), "agent"][:10]
    StrategyDSL.model_validate(dsl)  # never hand back something the engine cannot run
    if dsl.get("kind") == "options":
        side = {"bullish": "bullish option spread", "bearish": "bearish option spread", "range": "premium-selling",
                "volatile": "premium-buying"}
    else:
        side = {"bullish": "long-only", "bearish": "short-only (intraday)", "range": "range", "volatile": "breakout"}
    notes = [n for n in re.findall(r"Note: (.*)$", expl) if not (spec.direction == "bullish" and n.startswith("short entries removed"))]
    summary = f"{side[spec.direction].capitalize()} rules. {describe_dsl(dsl)}" + (f" Note: {notes[0]}" if notes else "")
    return dsl, summary


# ================================================================== 4. validation
def validation_window(timeframe: str, end: datetime | None = None) -> tuple[datetime, datetime]:
    end = end or utcnow()
    days = {"1m": 30, "3m": 60, "5m": 90, "15m": 180, "30m": 240, "1h": 365}.get(timeframe, 3 * 365)
    return end - timedelta(days=days), end


def _curve(points: list[dict[str, Any]]) -> pd.Series:
    if not points:
        return pd.Series(dtype=float)
    s = pd.Series([float(p["value"]) for p in points], index=pd.to_datetime([p["ts"] for p in points], utc=True))
    return s[~s.index.duplicated(keep="last")].sort_index()


def _max_dd(s: pd.Series) -> float:
    if s.empty:
        return 0.0
    return float(((s / s.cummax()) - 1).min() * 100)


def split_stats(points: list[dict[str, Any]], oos_fraction: float = 0.3) -> dict[str, Any]:
    """In-sample vs out-of-sample (last ``oos_fraction`` of time) return/drawdown from an equity curve."""
    s = _curve(points)
    if len(s) < 10:
        return {"available": False}
    cut = s.index[0] + (s.index[-1] - s.index[0]) * (1 - oos_fraction)
    ins, oos = s[s.index <= cut], s[s.index >= cut]
    if len(ins) < 3 or len(oos) < 3:
        return {"available": False}
    days_in = max(1.0, (ins.index[-1] - ins.index[0]).total_seconds() / 86400)
    days_oos = max(1.0, (oos.index[-1] - oos.index[0]).total_seconds() / 86400)
    r_in, r_oos = _pct(float(ins.iloc[-1]), float(ins.iloc[0])), _pct(float(oos.iloc[-1]), float(oos.iloc[0]))
    return {"available": True, "split_at": cut.isoformat(),
            "in_sample": {"return_pct": round(r_in, 2), "max_drawdown_pct": round(_max_dd(ins), 2), "days": round(days_in),
                          "return_per_30d_pct": round(r_in / days_in * 30, 3)},
            "out_of_sample": {"return_pct": round(r_oos, 2), "max_drawdown_pct": round(_max_dd(oos), 2), "days": round(days_oos),
                              "return_per_30d_pct": round(r_oos / days_oos * 30, 3)}}


def evaluate(metrics: dict[str, Any], equity_curve: list[dict[str, Any]], extra: dict[str, Any], alignment_score: int = 50
             ) -> dict[str, Any]:
    """Score a finished validation backtest (0-100) with a readable checklist."""
    trades = int(metrics.get("trades") or 0)
    ret = float(metrics.get("total_return_pct") or 0)
    pf = metrics.get("profit_factor")
    dd = abs(float(metrics.get("max_drawdown_pct") or 0))
    split = split_stats(equity_curve)
    mc = extra.get("monte_carlo") or {}
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool | None, pts: float, detail: str) -> float:
        checks.append({"name": name, "status": "pass" if ok else ("n/a" if ok is None else "fail"), "detail": detail})
        return pts if ok else 0.0

    score = 0.0
    score += check("Profitable over the test", ret > 0, 18, f"Net return {ret:+.2f}% after charges and slippage.")
    score += check("Profit factor above 1.2", (pf or 0) > 1.2, 10, f"Gross wins / gross losses = {pf if pf is not None else '—'}.")
    if split.get("available"):
        o, i = split["out_of_sample"], split["in_sample"]
        score += check("Holds up out of sample", o["return_pct"] > 0, 18,
                       f"Last 30% of the period returned {o['return_pct']:+.2f}% (first 70%: {i['return_pct']:+.2f}%).")
        decay_ok = i["return_per_30d_pct"] <= 0 or o["return_per_30d_pct"] >= 0.4 * i["return_per_30d_pct"]
        score += check("No sharp decay after the split", decay_ok, 8,
                       f"Return per 30 days: {i['return_per_30d_pct']:+.2f}% in sample vs {o['return_per_30d_pct']:+.2f}% out of sample.")
    else:
        check("Holds up out of sample", None, 0, "Equity curve too short for a split.")
    score += check("Enough trades to trust", trades >= 30, 14 if trades >= 30 else 0,
                   f"{trades} trades; fewer than 30 makes every statistic noisy.") or (7.0 if trades >= 10 else 0.0)
    score += check("Drawdown within 20%", dd <= 20, 10, f"Worst peak-to-trough fall {dd:.1f}%.")
    if mc.get("probability_of_profit") is not None:
        pop = float(mc["probability_of_profit"])
        score += check("Monte Carlo: 60%+ of reshuffled paths profitable", pop >= 0.6, 14,
                       f"{pop * 100:.0f}% of {mc.get('runs', 0)} resampled trade sequences ended in profit; risk of ruin "
                       f"{float(mc.get('risk_of_ruin', 0)) * 100:.1f}%.") or (6.0 if pop >= 0.5 else 0.0)
    else:
        check("Monte Carlo", None, 0, "Needs at least 5 trades.")
    score += (alignment_score - 50) / 10  # research tilt: +-5
    if trades < 10:
        score = min(score, 45.0)  # a handful of trades proves nothing, however good they look
    elif trades < 30:
        score = min(score, 75.0)
    score = float(max(0.0, min(100.0, score)))
    verdict = "ready" if score >= 60 else "weak"
    headline = ("Evidence supports running this on paper." if verdict == "ready" else
                "Weak evidence - paper-trade it only to learn, and expect results to differ from the backtest.")
    if trades == 0:
        verdict, headline = "weak", "The rules never triggered in the test window - loosen them or pick another instrument."
    return {"confidence": round(score, 1), "verdict": verdict, "headline": headline, "checks": checks, "split": split,
            "monte_carlo": {k: mc.get(k) for k in ("runs", "probability_of_profit", "risk_of_ruin", "final_equity", "max_drawdown_pct")}
            if mc else None,
            "metrics": {k: metrics.get(k) for k in ("total_return_pct", "cagr_pct", "sharpe", "max_drawdown_pct", "win_rate_pct",
                                                     "profit_factor", "trades", "expectancy", "net_pnl", "benchmark_return_pct")}}


# ================================================================== 5. monitoring
def check_invalidation(inv: dict[str, Any], price: float | None, close: float | None) -> bool:
    lvl = inv.get("level")
    v = close if inv.get("basis") == "close" else price
    if lvl is None or v is None:
        return False
    return v < lvl if inv.get("op") == "<" else v > lvl


def expected_band(equity_curve: list[dict[str, Any]], capital: float, days_live: float) -> dict[str, Any] | None:
    """Expected P&L after ``days_live`` days from the backtest's daily return distribution (mean +- 2 sd)."""
    s = _curve(equity_curve)
    if len(s) < 15 or capital <= 0:
        return None
    daily = s.resample("1D").last().dropna()
    r = daily.pct_change().dropna()
    if len(r) < 10:
        return None
    n = max(1.0, days_live)
    mu, sd = float(r.mean()) * capital, float(r.std()) * capital
    return {"days": round(n, 1), "expected": round(mu * n, 2), "low": round(mu * n - 2 * sd * math.sqrt(n), 2),
            "high": round(mu * n + 2 * sd * math.sqrt(n), 2), "daily_mean": round(mu, 2), "daily_sd": round(sd, 2)}


def drift_state(live_pnl: float, band: dict[str, Any] | None, peak: float, bt_max_dd_pct: float, capital: float) -> dict[str, Any]:
    """Compare the live run with what the backtest implied."""
    out: dict[str, Any] = {"live_pnl": round(live_pnl, 2), "peak_pnl": round(max(peak, live_pnl), 2), "status": "on_track",
                           "band": band}
    dd_live = (max(peak, live_pnl) - live_pnl) / capital * 100 if capital else 0.0
    out["live_drawdown_pct"] = round(dd_live, 2)
    if band:
        if live_pnl < band["low"]:
            out["status"] = "below_expectation"
        elif live_pnl > band["high"]:
            out["status"] = "above_expectation"
    if bt_max_dd_pct and dd_live > abs(bt_max_dd_pct) * 1.2:
        out["status"] = "drawdown_breach"
    return out


def narrate_log(level: str, message: str, rules_summary: str = "") -> tuple[str, str, str] | None:
    """(title, body, journal level) for a runner log line, or None when it is routine noise."""
    m = re.match(r"(BUY|SELL) (\d+) (\S+) \(([^)]*)\)(?: -> (\w+) @ ([\d.]+|None))?", message)
    if level in ("order", "signal") and m:
        side, qty, sym, reason, status, px = m.groups()
        name = nlu.underlying_of(sym)
        verb = "Bought" if side == "BUY" else "Sold"
        why = {"entry signal": "the entry rule fired", "stop_loss": "the stop-loss was hit", "target": "the profit target was hit",
               "square_off": "the scheduled square-off time arrived", "exit signal": "the exit rule fired"}.get(reason, reason)
        if level == "signal":
            return f"Signal: {side.lower()} {qty} {name}", f"Notify mode - {why}; no order was placed.", "info"
        if status and status.lower() in ("rejected", "cancelled"):
            return f"{side.title()} {qty} {name} {status.lower()}", f"Tried because {why}, but the order was {status.lower()}.", "warn"
        price = f" at ₹{float(px):,.2f}" if px and px != "None" else ""
        body = f"{verb} because {why}." + (f" Rules: {rules_summary[:220]}" if reason == "entry signal" and rules_summary else "")
        return f"{verb} {qty} {name}{price}", body, "good" if reason == "target" else ("bad" if reason == "stop_loss" else "info")
    if level == "risk":
        return "Risk engine blocked an order", message, "warn"
    if level == "error":
        return "Runner error", message, "bad"
    if message.startswith("Option set closed"):
        return "Closed the option position", message, "info"
    if message.startswith("Runner started"):
        return "Started trading", message, "info"
    return None


# ================================================================== 6. desks
def desk_analysis(agents: list[dict[str, Any]], method: str, capital: float) -> dict[str, Any]:
    """agents: [{"id", "name", "confidence", "equity_curve": [{ts, value}], "capital"}]."""
    rets: dict[str, pd.Series] = {}
    for a in agents:
        s = _curve(a.get("equity_curve") or [])
        if len(s) < 5:
            continue
        daily = s.resample("1D").last().dropna()
        r = daily.pct_change().dropna()
        if len(r) >= 3:
            rets[str(a["id"])] = r
    names = {str(a["id"]): a["name"] for a in agents}
    if not rets:
        return {"available": False, "reason": "Validate at least one agent to see the combined portfolio.", "weights": []}
    df = pd.DataFrame(rets).sort_index()
    df = df.loc[df.notna().sum(axis=1) > 0].fillna(0.0)
    ids = list(df.columns)
    conf = {str(a["id"]): max(1.0, float(a.get("confidence") or 0)) for a in agents}
    if method == "inverse_vol":
        vol = df.std().replace(0, np.nan)
        raw = (1 / vol).fillna(0)
        w = raw / raw.sum() if raw.sum() > 0 else pd.Series(1 / len(ids), index=ids)
    elif method == "confidence":
        raw = pd.Series({i: conf.get(i, 1.0) for i in ids})
        w = raw / raw.sum()
    else:
        w = pd.Series(1 / len(ids), index=ids)
    port = (df * w).sum(axis=1)
    eq = capital * (1 + port).cumprod()
    ann = math.sqrt(252)
    vol_p = float(port.std() * ann * 100)
    sharpe = float(port.mean() / port.std() * ann) if port.std() > 0 else 0.0
    wavg_vol = float((df.std() * w).sum() * ann * 100)
    corr = df.corr().round(2).fillna(0.0)
    total = _pct(float(eq.iloc[-1]), capital)
    return {
        "available": True, "method": method, "capital": capital,
        "weights": [{"agent_id": int(i), "name": names.get(i, i), "weight": round(float(w[i]), 4),
                     "capital": round(float(w[i]) * capital, 2), "vol_pct": round(float(df[i].std() * ann * 100), 2)} for i in ids],
        "equity_curve": [{"ts": ts.isoformat(), "value": round(float(v), 2)} for ts, v in eq.items()],
        "metrics": {"total_return_pct": round(total, 2), "volatility_pct": round(vol_p, 2), "sharpe": round(sharpe, 2),
                    "max_drawdown_pct": round(_max_dd(eq), 2),
                    "diversification_ratio": round(wavg_vol / vol_p, 2) if vol_p > 0 else None, "days": len(port)},
        "correlation": {"ids": [int(i) for i in ids], "names": [names.get(i, i) for i in ids], "matrix": corr.values.tolist()},
    }


def default_name(spec: ThesisSpec) -> str:
    what = ", ".join(nlu.underlying_of(s) for s in spec.symbols[:2]) or (spec.underlying or "Market")
    return f"{what} {spec.direction} ({spec.horizon})"


def mandate_defaults(m: dict[str, Any] | None) -> dict[str, Any]:
    m = copy.deepcopy(m or {})
    m.setdefault("capital", 500_000.0)
    m.setdefault("mode", "paper")
    m.setdefault("max_loss", round(float(m["capital"]) * 0.05, 2))
    m.setdefault("days", 30)
    m.setdefault("auto_pause", True)
    m.setdefault("square_off_on_stop", True)
    return m


def now_ist_date() -> str:
    return utcnow().astimezone(IST).date().isoformat()
