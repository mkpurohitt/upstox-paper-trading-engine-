"""Broker instrument masters: download, normalise to canonical symbols, persist, look up.

Every broker publishes its own "scrip master" (CSV, JSON, zipped text, pipe-separated XTS dumps ...) with its own
column names, date formats and quirks (Angel strikes x100, Kite MCX lots in contracts ...). Instead of a parser per
broker, each adapter declares a :class:`MasterSpec` - which columns hold the token, trading symbol, exchange,
underlying, expiry, strike, option type, lot and tick - and :func:`build_rows` turns any of those files into
:class:`MasterRow` objects keyed by our canonical symbol (``NSE:SBIN``, ``NFO:NIFTY29DEC2626000CE``,
``NSE_INDEX:NIFTY``). Rows are stored in ``broker_instruments`` and served from an in-memory index so an order needs
no database round trip to find its token.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from algo_common.logging import get_logger
from algo_common.timeutils import IST, now_ist, utcnow
from market_data.symbols import future_symbol, option_symbol

log = get_logger("broker.masters")

CANONICAL_EXCHANGES = {"NSE", "BSE", "NFO", "BFO", "MCX", "CDS", "BCD", "NSE_INDEX", "BSE_INDEX", "MCX_INDEX"}
DERIVATIVE_EXCHANGES = {"NFO", "BFO", "MCX", "CDS", "BCD"}
INDEX_ALIASES = {
    "NIFTY 50": "NIFTY", "NIFTY50": "NIFTY", "NIFTY": "NIFTY", "NIFTY BANK": "BANKNIFTY", "BANKNIFTY": "BANKNIFTY",
    "NIFTY FIN SERVICE": "FINNIFTY", "NIFTY FINANCIAL SERVICES": "FINNIFTY", "FINNIFTY": "FINNIFTY",
    "NIFTY MID SELECT": "MIDCPNIFTY", "NIFTY MIDCAP SELECT": "MIDCPNIFTY", "MIDCPNIFTY": "MIDCPNIFTY",
    "NIFTY NEXT 50": "NIFTYNXT50", "NIFTY NXT 50": "NIFTYNXT50", "NIFTYNXT50": "NIFTYNXT50", "INDIA VIX": "INDIAVIX",
    "INDIAVIX": "INDIAVIX", "SENSEX": "SENSEX", "S&P BSE SENSEX": "SENSEX", "BSE SENSEX": "SENSEX", "BANKEX": "BANKEX",
    "S&P BSE BANKEX": "BANKEX", "BSE BANKEX": "BANKEX", "SENSEX 50": "SENSEX50", "SNSX50": "SENSEX50", "SENSEX50": "SENSEX50",
}
_EQ_SERIES = {"", "EQ", "BE", "BZ", "SM", "ST", "A", "B", "T", "X", "XT", "Z", "M", "MT", "MS", "P", "R", "F", "G"}


def index_code(name: str) -> str:
    n = re.sub(r"\s+", " ", str(name or "").upper().replace("-INDEX", "").replace("_INDEX", "")).strip()
    return INDEX_ALIASES.get(n) or re.sub(r"[^A-Z0-9&]", "", n)


@dataclass(slots=True)
class MasterRow:
    symbol: str  # canonical
    exchange: str  # canonical exchange
    brsymbol: str
    brexchange: str
    token: str
    lot_size: int = 1
    tick_size: float = 0.05
    expiry: date | None = None
    strike: float | None = None
    instrument_type: str = "EQ"  # EQ FUT CE PE IDX
    name: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__slots__}  # type: ignore[attr-defined]


Record = dict[str, Any]


@dataclass
class MasterSpec:
    """Where each field lives in a broker's master file (first matching column wins, case-insensitive)."""

    token: tuple[str, ...]
    brsymbol: tuple[str, ...]
    exchange: tuple[str, ...] = ()
    underlying: tuple[str, ...] = ()
    expiry: tuple[str, ...] = ()
    strike: tuple[str, ...] = ()
    option: tuple[str, ...] = ()
    instrument: tuple[str, ...] = ()
    lot: tuple[str, ...] = ()
    tick: tuple[str, ...] = ()
    name: tuple[str, ...] = ()
    series: tuple[str, ...] = ()
    #: broker exchange / segment value -> canonical exchange (cash ones; derivatives are inferred)
    exchange_map: dict[str, str] = field(default_factory=dict)
    strike_scale: float = 1.0
    tick_scale: float = 1.0
    #: full override: (record, values) -> canonical exchange or None to skip the row
    exchange_fn: Callable[[Record, dict[str, Any]], str | None] | None = None
    underlying_fn: Callable[[Record, dict[str, Any]], str] | None = None
    brexchange_fn: Callable[[Record, dict[str, Any]], str] | None = None
    #: last hook: may adjust or drop a finished row
    post: Callable[[MasterRow, Record], MasterRow | None] | None = None
    fixed_exchange: str | None = None  # every row of this file belongs to one exchange


# ------------------------------------------------------------------ readers
def read_csv(data: bytes | str, delimiter: str = ",", header: list[str] | None = None) -> list[Record]:
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    if header is not None:
        return [dict(zip(header, row, strict=False)) for row in csv.reader(io.StringIO(text), delimiter=delimiter) if row]
    return [{(k or "").strip(): v for k, v in r.items()} for r in csv.DictReader(io.StringIO(text), delimiter=delimiter)]


def read_json(data: bytes | str) -> list[Record]:
    obj = json.loads(data)
    if isinstance(obj, dict):
        for key in ("data", "result", "records", "instruments", "values"):
            if isinstance(obj.get(key), list):
                return obj[key]
        if all(isinstance(v, list) for v in obj.values()):  # {"NSE": [...], "NFO": [...]}
            return [r for v in obj.values() for r in v if isinstance(r, dict)]
        if all(isinstance(v, dict) for v in obj.values()):  # {"NSE:SBIN-EQ": {...}}
            return [{"_key": k, **v} for k, v in obj.items()]
        return []
    return [r for r in obj if isinstance(r, dict)]


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}


def maybe_decompress(name: str, data: bytes) -> list[tuple[str, bytes]]:
    if data[:2] == b"\x1f\x8b":
        return [(name.removesuffix(".gz"), gzip.decompress(data))]
    if data[:2] == b"PK":
        return list(unzip(data).items())
    return [(name, data)]


def records_from(name: str, data: bytes, delimiter: str | None = None, header: list[str] | None = None) -> list[Record]:
    out: list[Record] = []
    for n, raw in maybe_decompress(name, data):
        head = raw.lstrip()[:1]
        if head in (b"[", b"{"):
            out += read_json(raw)
        else:
            sample = raw[:2000].decode("utf-8", errors="ignore")
            delim = delimiter or ("|" if sample.count("|") > sample.count(",") else ",")
            out += read_csv(raw, delim, header)
        for r in out:
            r.setdefault("_file", n)
    return out


# ------------------------------------------------------------------ value parsing
_DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d%b%Y", "%d-%b-%y", "%d%b%y", "%d-%m-%Y", "%d/%m/%Y", "%Y%m%d", "%d%m%Y", "%d %b %Y",
                 "%b %d %Y", "%d-%B-%Y", "%Y/%m/%d", "%d.%m.%Y", "%d %b %y", "%d/%b/%y", "%d/%b/%Y")


def parse_date(v: Any) -> date | None:
    if v in (None, "", "0", 0, "-1", -1, "NA", "N/A", "nan", "None", "XX"):
        return None
    if isinstance(v, date):
        return v if not isinstance(v, datetime) else v.astimezone(IST).date() if v.tzinfo else v.date()
    s = str(v).strip()
    m = re.match(r"/?Date\((\d+)", s)
    if m:
        return datetime.fromtimestamp(int(m.group(1)) / 1000, tz=UTC).astimezone(IST).date()
    if re.fullmatch(r"\d{9,13}(\.0+)?", s):
        n = int(float(s))
        if n > 10**11:  # epoch milliseconds
            n //= 1000
        if n > 10**9 // 2:  # epoch seconds (not a YYYYMMDD number)
            return datetime.fromtimestamp(n, tz=UTC).astimezone(IST).date()
    s10 = s.replace("T", " ").split(" ")[0] if re.match(r"\d{4}-\d{2}-\d{2}", s) else s
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s10.title() if "%b" in fmt or "%B" in fmt else s10, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s).date()
    except ValueError:
        return None


def to_float(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def option_kind(v: Any) -> str | None:
    s = str(v or "").strip().upper()
    if s in ("CE", "CALL", "C", "OPTCE", "CA"):
        return "CE"
    if s in ("PE", "PUT", "P", "OPTPE", "PA"):
        return "PE"
    if s in ("FUT", "FF", "FUTURE", "FUTURES", "XX"):
        return "FUT" if s != "XX" else None
    return None


def _pick(rec: Record, lower: dict[str, str], names: tuple[str, ...]) -> Any:
    for n in names:
        k = lower.get(n.lower())
        if k is not None:
            v = rec.get(k)
            if v not in (None, ""):
                return v
    return None


def clean_equity(s: str) -> str:
    s = str(s or "").strip().upper()
    for suf in ("-EQ", "-BE", "-BZ", "-SM", "-ST", "-BL", "-IL", "-N1"):
        if s.endswith(suf):
            return s[: -len(suf)]
    return s


_DERIV_EXCH = {"NSE": "NFO", "BSE": "BFO", "MCX": "MCX", "NFO": "NFO", "BFO": "BFO", "CDS": "CDS", "BCD": "BCD"}
_GENERIC_EXCH = {
    "NSE": "NSE", "NSE_EQ": "NSE", "NSECM": "NSE", "NSE_CM": "NSE", "NSE-EQ": "NSE", "N": "NSE",
    "BSE": "BSE", "BSE_EQ": "BSE", "BSECM": "BSE", "BSE_CM": "BSE", "B": "BSE",
    "NFO": "NFO", "NSE_FO": "NFO", "NSE_FNO": "NFO", "NSEFO": "NFO", "NSE-FO": "NFO",
    "BFO": "BFO", "BSE_FO": "BFO", "BSE_FNO": "BFO", "BSEFO": "BFO",
    "MCX": "MCX", "MCX_FO": "MCX", "MCXFO": "MCX", "MCX_COMM": "MCX", "MCXCOMM": "MCX", "M": "MCX",
    "CDS": "CDS", "NSE_CD": "CDS", "NSECD": "CDS", "CDE_FO": "CDS", "NSE_CURRENCY": "CDS", "BCD": "BCD", "BSE_CD": "BCD",
    "NSE_INDEX": "NSE_INDEX", "BSE_INDEX": "BSE_INDEX", "MCX_INDEX": "MCX_INDEX", "IDX_I": "NSE_INDEX",
}


def build_rows(spec: MasterSpec, records: Iterable[Record], *, today: date | None = None) -> list[MasterRow]:
    """Normalise raw master records into canonical rows (expired contracts and unknown segments are dropped)."""
    today = today or now_ist().date()
    out: list[MasterRow] = []
    lower: dict[str, str] | None = None
    keys_seen: frozenset[str] | None = None
    emap = {k.upper(): v for k, v in (spec.exchange_map or {}).items()}
    for rec in records:
        ks = frozenset(rec)
        if ks != keys_seen:
            keys_seen = ks
            lower = {k.lower().strip(): k for k in rec}
        assert lower is not None
        vals = {f: _pick(rec, lower, getattr(spec, f)) for f in
                ("token", "brsymbol", "exchange", "underlying", "expiry", "strike", "option", "instrument", "lot", "tick",
                 "name", "series")}
        token = vals["token"]
        if token in (None, ""):
            continue
        token = str(token).split(".")[0] if re.fullmatch(r"\d+\.0+", str(token)) else str(token).strip()
        brsym = str(vals["brsymbol"] or "").strip()
        raw_exch = str(vals["exchange"] or spec.fixed_exchange or "").strip()
        expiry = parse_date(vals["expiry"])
        strike = to_float(vals["strike"])
        if strike is not None:
            strike = round(strike * spec.strike_scale, 4)
        # a custom exchange resolver may also fill in fields (e.g. the option side from a description)
        exch_custom = spec.exchange_fn(rec, vals) if spec.exchange_fn is not None else None
        opt = option_kind(vals["option"])
        inst = str(vals["instrument"] or "").strip().upper()
        if opt is None and inst:
            if inst.startswith("OPT") or inst in ("CE", "PE"):
                opt = option_kind(vals["option"]) or (inst if inst in ("CE", "PE") else None)
            if "FUT" in inst:
                opt = "FUT"
        # canonical exchange
        if spec.exchange_fn is not None:
            exch = exch_custom
        else:
            exch = emap.get(raw_exch.upper()) or _GENERIC_EXCH.get(raw_exch.upper())
            if exch in ("NSE", "BSE", "MCX") and (expiry is not None or opt in ("CE", "PE", "FUT")):
                exch = _DERIV_EXCH.get(exch, exch)
        if not exch or exch not in CANONICAL_EXCHANGES:
            continue
        is_index = exch.endswith("_INDEX") or inst in ("INDEX", "IDX", "INDICES", "INDEXES", "UNDIND", "IND")
        lot = to_float(vals["lot"]) or 1.0
        tick = to_float(vals["tick"])
        tick = round(tick * spec.tick_scale, 6) if tick else 0.05
        name = str(vals["name"] or "").strip()
        brexch = spec.brexchange_fn(rec, vals) if spec.brexchange_fn else (raw_exch or exch)
        if exch in DERIVATIVE_EXCHANGES:
            if expiry is None or expiry < today:
                continue
            und = spec.underlying_fn(rec, vals) if spec.underlying_fn else str(vals["underlying"] or name or "").strip().upper()
            und = re.sub(r"\s+", "", und)
            if not und:
                continue
            if opt in ("CE", "PE") and strike is not None and strike > 0:
                sym = option_symbol(und, expiry, strike, opt, exchange=exch)
                itype = opt
            elif opt == "FUT" or ("FUT" in inst) or (opt is None and not strike):
                sym = future_symbol(und, expiry, exchange=exch)
                itype = "FUT"
            else:
                continue
            row = MasterRow(sym, exch, brsym, brexch, token, int(lot), tick, expiry, strike if itype != "FUT" else None, itype,
                            name or und)
        else:
            if is_index:
                code = index_code(vals["underlying"] or name or brsym)
                iexch = exch if exch.endswith("_INDEX") else ("BSE_INDEX" if exch == "BSE" else "MCX_INDEX" if exch == "MCX" else "NSE_INDEX")
                row = MasterRow(f"{iexch}:{code}", iexch, brsym, brexch, token, 1, tick, None, None, "IDX", name or code)
            else:
                series = str(vals["series"] or "").strip().upper()
                if spec.series and series not in _EQ_SERIES:
                    continue
                base = clean_equity(spec.underlying_fn(rec, vals) if spec.underlying_fn else (vals["underlying"] or brsym))
                if not base or " " in base:
                    base = clean_equity(brsym)
                if not base:
                    continue
                row = MasterRow(f"{exch}:{base}", exch, brsym, brexch, token, int(lot) or 1, tick, None, None, "EQ", name or base)
        if spec.post is not None:
            row = spec.post(row, rec)  # type: ignore[assignment]
            if row is None:
                continue
        out.append(row)
    return dedupe(out)


def dedupe(rows: list[MasterRow]) -> list[MasterRow]:
    """One row per canonical symbol: prefer the plain ``EQ`` series and the row seen first."""
    best: dict[str, MasterRow] = {}
    for r in rows:
        cur = best.get(r.symbol)
        if cur is None:
            best[r.symbol] = r
        elif r.instrument_type == "EQ" and cur.brsymbol.upper().endswith(("-BE", "-BL", "-BZ")) and r.brsymbol.upper().endswith("-EQ"):
            best[r.symbol] = r
    return list(best.values())


# ------------------------------------------------------------------ in-memory index
class MasterIndex:
    """broker -> canonical symbol -> MasterRow, plus reverse maps by token and broker symbol."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, MasterRow]] = {}
        self.by_token: dict[str, dict[str, str]] = {}
        self.by_brsymbol: dict[str, dict[str, str]] = {}
        self.loaded_at: dict[str, datetime] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def put(self, broker: str, rows: Iterable[MasterRow]) -> int:
        fwd: dict[str, MasterRow] = {}
        tok: dict[str, str] = {}
        brs: dict[str, str] = {}
        for r in rows:
            fwd[r.symbol] = r
            if r.token:
                tok.setdefault(f"{r.brexchange.upper()}|{r.token}", r.symbol)
                tok.setdefault(r.token, r.symbol)
            if r.brsymbol:
                brs.setdefault(f"{r.brexchange.upper()}|{r.brsymbol.upper()}", r.symbol)
                brs.setdefault(r.brsymbol.upper(), r.symbol)
        self.rows[broker], self.by_token[broker], self.by_brsymbol[broker] = fwd, tok, brs
        self.loaded_at[broker] = utcnow()
        return len(fwd)

    def has(self, broker: str) -> bool:
        return bool(self.rows.get(broker))

    def get(self, broker: str, symbol: str) -> MasterRow | None:
        return self.rows.get(broker, {}).get(symbol)

    def canonical(self, broker: str, *, token: Any = None, brsymbol: Any = None, brexchange: Any = None) -> str | None:
        ex = str(brexchange or "").upper()
        if token not in (None, ""):
            t = str(token)
            hit = self.by_token.get(broker, {}).get(f"{ex}|{t}") if ex else None
            hit = hit or self.by_token.get(broker, {}).get(t)
            if hit:
                return hit
        if brsymbol:
            b = str(brsymbol).upper()
            hit = self.by_brsymbol.get(broker, {}).get(f"{ex}|{b}") if ex else None
            return hit or self.by_brsymbol.get(broker, {}).get(b)
        return None

    def search(self, broker: str, query: str, limit: int = 20) -> list[MasterRow]:
        """Every word must match (canonical symbol, broker symbol, name or exact token): "NIFTY 26000 CE", "sbin", "40001"."""
        words = query.strip().upper().split()
        if not words:
            return []
        rows = self.rows.get(broker, {})

        def match(r: MasterRow) -> bool:
            hay = f"{r.symbol} {r.brsymbol.upper()} {(r.name or '').upper()} {r.instrument_type}"
            return all(w in hay or w == r.token for w in words)

        hits = [r for r in rows.values() if match(r)]
        first = words[0]
        hits.sort(key=lambda r: (not r.symbol.split(":", 1)[-1].startswith(first), r.expiry or date.min, r.strike or 0, r.symbol))
        return hits[:limit]

    def lock(self, broker: str) -> asyncio.Lock:
        return self._locks.setdefault(broker, asyncio.Lock())

    def clear(self, broker: str | None = None) -> None:
        for d in (self.rows, self.by_token, self.by_brsymbol, self.loaded_at):
            if broker is None:
                d.clear()
            else:
                d.pop(broker, None)  # type: ignore[arg-type]


INDEX = MasterIndex()


# ------------------------------------------------------------------ persistence
def status_key(broker: str) -> str:
    return f"broker_master:{broker}"


async def save_rows(broker: str, rows: list[MasterRow], source: str = "") -> int:
    from sqlalchemy import delete, insert

    from algo_db.models import BrokerInstrument, SystemFlag
    from algo_db.session import session_scope

    async with session_scope() as db:
        await db.execute(delete(BrokerInstrument).where(BrokerInstrument.broker == broker))
        payload = [{"broker": broker, "symbol": r.symbol, "exchange": r.exchange, "brsymbol": r.brsymbol[:96],
                    "brexchange": r.brexchange[:24], "token": r.token[:64], "lot_size": r.lot_size, "tick_size": r.tick_size,
                    "expiry": r.expiry, "strike": r.strike, "instrument_type": r.instrument_type, "name": r.name[:120]}
                   for r in rows]
        for i in range(0, len(payload), 5000):
            await db.execute(insert(BrokerInstrument), payload[i:i + 5000])
        flag = await db.get(SystemFlag, status_key(broker))
        value = {"rows": len(rows), "updated_at": utcnow().isoformat(), "error": None, "source": source,
                 "trading_day": now_ist().date().isoformat()}
        if flag is None:
            db.add(SystemFlag(key=status_key(broker), value=value))
        else:
            flag.value = value
    return len(rows)


async def load_rows(broker: str) -> list[MasterRow]:
    from sqlalchemy import select

    from algo_db.models import BrokerInstrument
    from algo_db.session import session_scope

    async with session_scope() as db:
        res = await db.execute(select(BrokerInstrument.symbol, BrokerInstrument.exchange, BrokerInstrument.brsymbol,
                                      BrokerInstrument.brexchange, BrokerInstrument.token, BrokerInstrument.lot_size,
                                      BrokerInstrument.tick_size, BrokerInstrument.expiry, BrokerInstrument.strike,
                                      BrokerInstrument.instrument_type, BrokerInstrument.name)
                               .where(BrokerInstrument.broker == broker))
        return [MasterRow(*r) for r in res.all()]


async def master_status(broker: str) -> dict[str, Any]:
    from algo_db.models import SystemFlag
    from algo_db.session import session_scope

    async with session_scope() as db:
        flag = await db.get(SystemFlag, status_key(broker))
        return dict(flag.value) if flag else {"rows": 0, "updated_at": None, "error": None}


async def _record_error(broker: str, error: str) -> None:
    from algo_db.models import SystemFlag
    from algo_db.session import session_scope

    async with session_scope() as db:
        flag = await db.get(SystemFlag, status_key(broker))
        if flag is None:
            db.add(SystemFlag(key=status_key(broker), value={"rows": 0, "updated_at": None, "error": error[:500]}))
        else:
            flag.value = {**(flag.value or {}), "error": error[:500], "failed_at": utcnow().isoformat()}


def is_fresh(status: dict[str, Any]) -> bool:
    """Masters change every trading day (new contracts, expiries): refresh once per day after 08:00 IST."""
    day = status.get("trading_day")
    if not day or not status.get("rows"):
        return False
    now = now_ist()
    cutoff = now.date() if now.hour >= 8 else now.date() - timedelta(days=1)
    return date.fromisoformat(day) >= cutoff


async def refresh(adapter: Any, *, force: bool = False) -> dict[str, Any]:
    """Download + parse + store one broker's master (serialised per broker)."""
    broker = adapter.name
    async with INDEX.lock(broker):
        status = await master_status(broker)
        if not force and is_fresh(status):
            if not INDEX.has(broker):
                INDEX.put(broker, await load_rows(broker))
            return status
        try:
            files = await adapter.download_master()
            rows = adapter.parse_master(files)
            if not rows:
                raise ValueError("the master contained no usable instruments")
            await save_rows(broker, rows, source=", ".join(sorted(files))[:300])
            INDEX.put(broker, rows)
            log.info("broker.master_refreshed", broker=broker, rows=len(rows))
            return await master_status(broker)
        except Exception as exc:
            log.warning("broker.master_failed", broker=broker, error=str(exc))
            await _record_error(broker, f"{type(exc).__name__}: {exc}")
            if not INDEX.has(broker):
                INDEX.put(broker, await load_rows(broker))
            raise


async def ensure_loaded(broker: str) -> bool:
    """Load a broker's stored master into memory once (cheap no-op afterwards)."""
    if INDEX.has(broker):
        return True
    async with INDEX.lock(broker):
        if not INDEX.has(broker):
            rows = await load_rows(broker)
            if rows:
                INDEX.put(broker, rows)
    return INDEX.has(broker)


def iter_files(files: dict[str, bytes]) -> Iterator[tuple[str, bytes]]:
    for name, data in files.items():
        yield from maybe_decompress(name, data)


def option_from_suffix(symbol_cols: tuple[str, ...], exchange_cols: tuple[str, ...] = (), mapping: dict[str, str] | None = None
                       ) -> Callable[[Record, dict[str, Any]], str | None]:
    """exchange_fn for masters without an option-type column: CE/PE from the trading symbol's suffix."""
    emap = {k.upper(): v for k, v in (mapping or {}).items()}

    def fn(rec: Record, vals: dict[str, Any]) -> str | None:
        sym = next((str(rec[c]) for c in symbol_cols if rec.get(c)), "").upper().strip()
        inst = str(vals.get("instrument") or "").upper()
        if vals.get("option") in (None, "") and (inst.startswith("OPT") or inst in ("CE", "PE")):
            vals["option"] = "CE" if sym.endswith("CE") else "PE" if sym.endswith("PE") else None
        raw = next((str(rec[c]) for c in exchange_cols if rec.get(c)), str(vals.get("exchange") or "")).upper().strip()
        exch = emap.get(raw) or _GENERIC_EXCH.get(raw)
        if inst in ("AMXIDX", "INDEX", "IDX", "INDICES"):
            return {"NSE": "NSE_INDEX", "BSE": "BSE_INDEX", "MCX": "MCX_INDEX"}.get(exch or "", exch)
        if exch in ("NSE", "BSE") and (vals.get("expiry") or inst.startswith(("OPT", "FUT"))):
            return {"NSE": "NFO", "BSE": "BFO"}[exch]
        return exch

    return fn
