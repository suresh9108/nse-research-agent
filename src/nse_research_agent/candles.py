"""Build closed IST candles from ticks.

The forming bar is held in memory only. Rules must never read a forming bar.
Missing minutes are marked as gaps. Bars are never invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from nse_research_agent.clock import IST, to_ist_iso
from nse_research_agent.config import (
    FRESHNESS_CLOSED_BAR,
    INTERVAL_15M,
    INTERVAL_1M,
    INTERVAL_5M,
    INTERVAL_DAILY,
    SOURCE_LIVE,
)
from nse_research_agent.feed_config import FEED_CONFIG, FeedConfig
from nse_research_agent.history import ohlc_reason


INTERVAL_MINUTES = {
    INTERVAL_1M: 1,
    INTERVAL_5M: 5,
    INTERVAL_15M: 15,
}


def parse_clock(session_day: datetime, clock: str) -> datetime:
    hour, minute, second = (int(part) for part in clock.split(":"))
    return session_day.replace(hour=hour, minute=minute, second=second, microsecond=0)


def session_bounds(moment: datetime, config: FeedConfig = FEED_CONFIG) -> tuple[datetime, datetime]:
    local = moment.astimezone(IST)
    open_at = parse_clock(local, config.session_open)
    close_at = parse_clock(local, config.session_close)
    return open_at, close_at


def in_continuous_session(moment: datetime, config: FeedConfig = FEED_CONFIG) -> bool:
    open_at, close_at = session_bounds(moment, config)
    local = moment.astimezone(IST)
    return open_at <= local < close_at


def floor_interval(moment: datetime, minutes: int) -> datetime:
    local = moment.astimezone(IST).replace(second=0, microsecond=0)
    discard = local.minute % minutes
    return local - timedelta(minutes=discard)


def interval_end(bar_start: datetime, minutes: int, close_at: datetime) -> datetime:
    end = bar_start + timedelta(minutes=minutes)
    return min(end, close_at)


@dataclass
class FormingBar:
    instrument_key: str
    interval: str
    bar_start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    last_as_of: datetime

    def update(self, price: float, quantity: float, as_of: datetime) -> None:
        self.high = max(self.high, price)
        self.low = min(self.low, price)
        self.close = price
        self.volume += max(quantity, 0.0)
        self.last_as_of = as_of

    def as_row(self, *, bar_start_text: str | None = None) -> dict[str, Any]:
        return {
            "instrument_key": self.instrument_key,
            "interval": self.interval,
            "bar_start": bar_start_text or to_ist_iso(self.bar_start),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "open_interest": None,
            "source": SOURCE_LIVE,
            "as_of": to_ist_iso(self.last_as_of),
            "freshness": FRESHNESS_CLOSED_BAR,
        }


@dataclass
class CandleBuilder:
    config: FeedConfig = FEED_CONFIG
    forming: dict[tuple[str, str], FormingBar] = field(default_factory=dict)
    closed: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    last_trade: dict[str, tuple[int | None, float, float]] = field(default_factory=dict)

    def forming_bar(self, instrument_key: str, interval: str) -> FormingBar | None:
        return self.forming.get((instrument_key, interval))

    def on_tick(
        self,
        instrument_key: str,
        *,
        price: float,
        quantity: float,
        trade_ms: int | None,
        received_at: datetime,
    ) -> list[dict[str, Any]]:
        if price <= 0:
            return []
        open_at, close_at = session_bounds(received_at, self.config)
        local = received_at.astimezone(IST)
        if local < open_at or local > close_at:
            return []
        counted_qty = self._count_quantity(instrument_key, trade_ms, price, quantity)
        closed_now: list[dict[str, Any]] = []
        for interval, minutes in INTERVAL_MINUTES.items():
            closed_now.extend(
                self._apply(instrument_key, interval, minutes, price, counted_qty, received_at)
            )
        closed_now.extend(
            self._apply_daily(instrument_key, price, counted_qty, received_at)
        )
        self.closed.extend(closed_now)
        return closed_now

    def close_through(self, moment: datetime) -> list[dict[str, Any]]:
        closed_now: list[dict[str, Any]] = []
        local = moment.astimezone(IST)
        _, close_at = session_bounds(local, self.config)
        for key, bar in list(self.forming.items()):
            instrument_key, interval = key
            if interval == INTERVAL_DAILY:
                end = close_at
            else:
                minutes = INTERVAL_MINUTES[interval]
                end = interval_end(bar.bar_start, minutes, close_at)
            if local >= end:
                closed_now.append(self._close_bar(bar))
                del self.forming[key]
        self.closed.extend(closed_now)
        return closed_now

    def mark_missing_minutes(
        self,
        instrument_key: str,
        *,
        start: datetime,
        end: datetime,
        marked_at: str,
    ) -> list[dict[str, Any]]:
        present = {
            row["bar_start"]
            for row in self.closed
            if row["instrument_key"] == instrument_key and row["interval"] == INTERVAL_1M
        }
        gaps = []
        cursor = floor_interval(start, 1)
        stop = end.astimezone(IST)
        while cursor < stop:
            stamp = to_ist_iso(cursor)
            if stamp not in present:
                gaps.append(
                    {
                        "instrument_key": instrument_key,
                        "interval": INTERVAL_1M,
                        "missing_date": stamp,
                        "reason": "missing_minute",
                        "marked_at": marked_at,
                    }
                )
            cursor += timedelta(minutes=1)
        self.gaps.extend(gaps)
        return gaps

    def _count_quantity(
        self,
        instrument_key: str,
        trade_ms: int | None,
        price: float,
        quantity: float,
    ) -> float:
        previous = self.last_trade.get(instrument_key)
        marker = (trade_ms, price, quantity)
        if previous == marker:
            return 0.0
        if previous is not None and trade_ms is not None and previous[0] is not None:
            if trade_ms < previous[0]:
                return 0.0
        self.last_trade[instrument_key] = marker
        return max(float(quantity or 0.0), 0.0)

    def _apply(
        self,
        instrument_key: str,
        interval: str,
        minutes: int,
        price: float,
        quantity: float,
        received_at: datetime,
    ) -> list[dict[str, Any]]:
        start = floor_interval(received_at, minutes)
        key = (instrument_key, interval)
        closed_now: list[dict[str, Any]] = []
        current = self.forming.get(key)
        if current is not None and current.bar_start != start:
            closed_now.append(self._close_bar(current))
            current = None
        if current is None:
            current = FormingBar(
                instrument_key=instrument_key,
                interval=interval,
                bar_start=start,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=quantity,
                last_as_of=received_at,
            )
            self.forming[key] = current
        else:
            current.update(price, quantity, received_at)
        return closed_now

    def _apply_daily(
        self,
        instrument_key: str,
        price: float,
        quantity: float,
        received_at: datetime,
    ) -> list[dict[str, Any]]:
        open_at, close_at = session_bounds(received_at, self.config)
        local = received_at.astimezone(IST)
        if local < open_at:
            return []
        key = (instrument_key, INTERVAL_DAILY)
        current = self.forming.get(key)
        closed_now: list[dict[str, Any]] = []
        if current is not None and local >= close_at:
            closed_now.append(self._close_bar(current, daily=True))
            del self.forming[key]
            return closed_now
        if current is None:
            self.forming[key] = FormingBar(
                instrument_key=instrument_key,
                interval=INTERVAL_DAILY,
                bar_start=open_at,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=quantity,
                last_as_of=received_at,
            )
        else:
            current.update(price, quantity, received_at)
        return closed_now

    def _close_bar(self, bar: FormingBar, *, daily: bool = False) -> dict[str, Any]:
        problem = ohlc_reason(bar.open, bar.high, bar.low, bar.close)
        start_text = bar.bar_start.date().isoformat() if daily or bar.interval == INTERVAL_DAILY else None
        row = bar.as_row(bar_start_text=start_text)
        if problem:
            row["rejected"] = problem
        return row
