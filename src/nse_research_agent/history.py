from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from nse_research_agent.calendar import expected_sessions
from nse_research_agent.clock import now_ist, parse_bar_timestamp, to_ist_iso, today_ist
from nse_research_agent.config import (
    FRESHNESS_DELAYED_REST,
    HISTORICAL_CANDLE_URL,
    INTERVAL_DAILY,
    SOURCE_NAME,
    Settings,
)
from nse_research_agent.rate_limit import RateLimitScheduler
from nse_research_agent.redact import redact_text
from nse_research_agent.store import Store, json_detail
from nse_research_agent.token import require_live_token


class CandleClient(Protocol):
    def fetch_daily(self, instrument_key: str, from_date: date, to_date: date) -> list[list[Any]]:
        ...


class HistoryError(RuntimeError):
    pass


def ohlc_reason(open_: float, high: float, low: float, close: float) -> str | None:
    if min(open_, high, low, close) <= 0:
        return "non_positive_price"
    if high < low:
        return "high_below_low"
    if close > high or close < low or open_ > high or open_ < low:
        return "close_or_open_outside_range"
    return None


def parse_vendor_candles(
    instrument_key: str,
    rows: list[list[Any]],
    as_of: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    candles: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, list) or len(row) < 6:
            rejected.append(
                {
                    "instrument_key": instrument_key,
                    "interval": INTERVAL_DAILY,
                    "missing_date": "unknown",
                    "reason": "malformed_candle",
                    "marked_at": as_of,
                }
            )
            continue
        stamp = parse_bar_timestamp(str(row[0]))
        bar_date = stamp.date().isoformat()
        try:
            open_ = float(row[1])
            high = float(row[2])
            low = float(row[3])
            close = float(row[4])
            volume = float(row[5])
            open_interest = float(row[6]) if len(row) > 6 and row[6] is not None else None
        except (TypeError, ValueError):
            rejected.append(
                {
                    "instrument_key": instrument_key,
                    "interval": INTERVAL_DAILY,
                    "missing_date": bar_date,
                    "reason": "malformed_candle",
                    "marked_at": as_of,
                }
            )
            continue
        reason = ohlc_reason(open_, high, low, close)
        if reason:
            rejected.append(
                {
                    "instrument_key": instrument_key,
                    "interval": INTERVAL_DAILY,
                    "missing_date": bar_date,
                    "reason": reason,
                    "marked_at": as_of,
                }
            )
            continue
        if bar_date in seen:
            rejected.append(
                {
                    "instrument_key": instrument_key,
                    "interval": INTERVAL_DAILY,
                    "missing_date": bar_date,
                    "reason": "duplicate_bar",
                    "marked_at": as_of,
                }
            )
            continue
        seen.add(bar_date)
        candles.append(
            {
                "instrument_key": instrument_key,
                "interval": INTERVAL_DAILY,
                "bar_start": bar_date,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "open_interest": open_interest,
                "source": SOURCE_NAME,
                "as_of": as_of,
                "freshness": FRESHNESS_DELAYED_REST,
            }
        )
    candles.sort(key=lambda item: item["bar_start"])
    return candles, rejected


def mark_gaps(
    instrument_key: str,
    candles: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    from_date: date,
    to_date: date,
    as_of: str,
) -> list[dict[str, Any]]:
    present = {item["bar_start"] for item in candles}
    gaps = [item for item in rejected if item["missing_date"] != "unknown"]
    marked = {item["missing_date"] for item in gaps}
    if candles:
        start = date.fromisoformat(candles[0]["bar_start"])
        window_start = max(from_date, start)
        window_end = to_date
    else:
        window_start, window_end = from_date, to_date
    for session in expected_sessions(window_start, window_end):
        iso = session.isoformat()
        if iso not in present and iso not in marked:
            gaps.append(
                {
                    "instrument_key": instrument_key,
                    "interval": INTERVAL_DAILY,
                    "missing_date": iso,
                    "reason": "missing_session",
                    "marked_at": as_of,
                }
            )
    gaps.sort(key=lambda item: item["missing_date"])
    return gaps


class LiveCandleClient:
    def __init__(self, settings: Settings, token: str, scheduler: RateLimitScheduler) -> None:
        self.settings = settings
        self._token = token
        self.scheduler = scheduler
        self._client = httpx.Client(timeout=settings.http_timeout_seconds)

    def close(self) -> None:
        self._client.close()

    def fetch_daily(self, instrument_key: str, from_date: date, to_date: date) -> list[list[Any]]:
        url = HISTORICAL_CANDLE_URL.format(
            instrument_key=quote(instrument_key, safe=""),
            to_date=to_date.isoformat(),
            from_date=from_date.isoformat(),
        )
        last_error = "history request failed"
        for attempt in range(self.settings.max_retries + 1):
            self.scheduler.wait_turn()
            try:
                response = self._client.get(
                    url,
                    headers={
                        "Accept": "application/json",
                        "Authorization": f"Bearer {self._token}",
                    },
                )
            except httpx.HTTPError as exc:
                last_error = redact_text(str(exc), [self._token])
                self.scheduler.backoff(attempt + 1)
                continue
            if response.status_code == 429:
                last_error = "Upstox rate limit (HTTP 429). Backing off."
                self.scheduler.backoff(attempt + 1)
                continue
            if response.status_code in {401, 403}:
                raise HistoryError(
                    "Upstox rejected the market-data token. Refresh UPSTOX_ACCESS_TOKEN "
                    "or UPSTOX_TOKEN_FILE on the host. Token values are never printed."
                )
            if response.status_code >= 400:
                raise HistoryError(
                    f"Upstox historical candle request failed with HTTP {response.status_code}."
                )
            payload = response.json()
            if payload.get("status") != "success":
                raise HistoryError("Upstox historical candle response was not successful.")
            candles = payload.get("data", {}).get("candles") or []
            return candles
        raise HistoryError(last_error)


class FixtureCandleClient:
    def __init__(self, fixture_path: Path) -> None:
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.as_of = payload.get("as_of")
        self._candles: dict[str, list[list[Any]]] = payload["candles"]

    def fetch_daily(self, instrument_key: str, from_date: date, to_date: date) -> list[list[Any]]:
        rows = self._candles.get(instrument_key, [])
        selected = []
        for row in rows:
            bar_date = parse_bar_timestamp(str(row[0])).date()
            if from_date <= bar_date <= to_date:
                selected.append(row)
        return selected


def download_history(
    store: Store,
    settings: Settings,
    client: CandleClient,
    *,
    live: bool,
    from_date: date | None = None,
    to_date: date | None = None,
) -> dict[str, Any]:
    started = to_ist_iso(now_ist())
    mode = "live" if live else "offline"
    run_id = store.start_run("history", mode, started)
    try:
        members = store.snapshot_members()
        if not members:
            raise HistoryError("No NSE cash snapshot is stored. Run instrument ingest first.")
        end = to_date or today_ist()
        start = from_date or (end - timedelta(days=settings.history_lookback_days))
        as_of = to_ist_iso(now_ist())
        complete = 0
        gap_marks = 0
        stored_bars = 0
        for member in members:
            key = member["instrument_key"]
            raw = client.fetch_daily(key, start, end)
            candles, rejected = parse_vendor_candles(key, raw, as_of)
            gaps = mark_gaps(key, candles, rejected, start, end, as_of)
            store.upsert_candles(candles)
            store.replace_gaps(key, INTERVAL_DAILY, gaps)
            last_bar = candles[-1]["bar_start"] if candles else None
            first_bar = candles[0]["bar_start"] if candles else None
            is_complete = bool(candles) and not gaps
            store.upsert_freshness(
                {
                    "instrument_key": key,
                    "interval": INTERVAL_DAILY,
                    "last_bar_date": last_bar,
                    "first_bar_date": first_bar,
                    "bar_count": len(candles),
                    "gap_count": len(gaps),
                    "source": SOURCE_NAME,
                    "as_of": as_of,
                    "freshness": FRESHNESS_DELAYED_REST,
                    "complete": 1 if is_complete else 0,
                }
            )
            stored_bars += len(candles)
            gap_marks += len(gaps)
            if is_complete:
                complete += 1
        result = {
            "mode": mode,
            "symbols": len(members),
            "symbols_complete": complete,
            "stored_bars": stored_bars,
            "gap_marks": gap_marks,
            "from_date": start.isoformat(),
            "to_date": end.isoformat(),
            "source": SOURCE_NAME,
            "as_of": as_of,
            "freshness": FRESHNESS_DELAYED_REST,
            "interval": INTERVAL_DAILY,
        }
        store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail(result))
        return result
    except Exception as exc:
        store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise


def live_history_client(settings: Settings, scheduler: RateLimitScheduler | None = None) -> LiveCandleClient:
    token = require_live_token()
    limiter = scheduler or RateLimitScheduler(
        min_interval_seconds=settings.min_request_interval_seconds,
        max_per_second=settings.max_requests_per_second,
        max_per_minute=settings.max_requests_per_minute,
        max_per_30_minutes=settings.max_requests_per_30_minutes,
    )
    return LiveCandleClient(settings, token, limiter)
