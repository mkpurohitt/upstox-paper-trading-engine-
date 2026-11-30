"""Aggregate live ticks into OHLCV bars aligned to the exchange session (NSE/BSE 09:15-15:30, MCX 09:00-23:30)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from algo_common.timeutils import IST

TF_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "1d": 375}

#: (session open, session close) per exchange; anything not listed trades NSE hours.
SESSIONS: dict[str, tuple[time, time]] = {"MCX": (time(9, 0), time(23, 30))}
DEFAULT_SESSION = (time(9, 15), time(15, 30))


def exchange_of(symbol: str) -> str:
    """Exchange prefix of a canonical symbol ("MCX:CRUDEOIL26DECFUT" -> "MCX")."""
    return symbol.split(":", 1)[0].upper() if ":" in symbol else "NSE"


@dataclass
class Bar:
    ts: datetime  # bar open time (IST aware)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class BarBuilder:
    def __init__(self, timeframe: str, exchange: str = "NSE") -> None:
        self.minutes = TF_MINUTES[timeframe]
        self.daily = timeframe == "1d"
        self.open_t, self.close_t = SESSIONS.get(exchange.upper(), DEFAULT_SESSION)
        self.current: Bar | None = None
        self._last_cum_vol: float | None = None

    def bucket_start(self, ts: datetime) -> datetime:
        t = ts.astimezone(IST)
        session = t.replace(hour=self.open_t.hour, minute=self.open_t.minute, second=0, microsecond=0)
        if self.daily or t < session:
            return session
        k = int((t - session).total_seconds() // 60) // self.minutes
        return session + timedelta(minutes=k * self.minutes)

    def bucket_end(self, start: datetime) -> datetime:
        close = start.replace(hour=self.close_t.hour, minute=self.close_t.minute)
        if self.daily:
            return close
        # the last bucket of the day is cut at the session close (e.g. 15:15-15:30 on a 1h chart)
        return min(start + timedelta(minutes=self.minutes), max(close, start + timedelta(minutes=1)))

    def on_tick(self, ts: datetime, price: float, cum_volume: float | None = None) -> Bar | None:
        """Feed a tick; returns the *completed* bar when the tick opens a new bucket."""
        vol = 0.0
        if cum_volume is not None:
            if self._last_cum_vol is not None and cum_volume >= self._last_cum_vol:
                vol = cum_volume - self._last_cum_vol
            self._last_cum_vol = cum_volume
        start = self.bucket_start(ts)
        done = None
        if self.current is not None and start > self.current.ts:
            done = self.current
            self.current = None
        if self.current is None:
            self.current = Bar(start, price, price, price, price, vol)
        else:
            c = self.current
            c.high, c.low, c.close = max(c.high, price), min(c.low, price), price
            c.volume += vol
        return done

    def flush_if_due(self, now: datetime) -> Bar | None:
        """Close the current bar once wall-clock passes its end (quiet markets)."""
        if self.current is not None and now.astimezone(IST) >= self.bucket_end(self.current.ts):
            done, self.current = self.current, None
            return done
        return None
