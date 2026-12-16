"""Live monitor on the passer set.

One WebSocket where possible. Subscribe passers and open paper ideas in LTPC.
Forming bars stay in memory. Stale feed mutes live-looking alerts. No orders.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from nse_research_agent.calendar import is_expected_session, last_session_on_or_before
from nse_research_agent.candles import CandleBuilder, parse_clock, session_bounds
from nse_research_agent.clock import IST, now_ist, to_ist_iso
from nse_research_agent.config import (
    FRESHNESS_CLOSED_BAR,
    INTERVAL_DAILY,
    SOURCE_LIVE,
    Settings,
)
from nse_research_agent.feed import (
    FeedError,
    FeedEvent,
    LiveFeed,
    SimulatedFeed,
    Tick,
    live_feed,
    subscribe_bytes,
    ticks_from_feed_bytes,
)
from nse_research_agent.feed_config import FEED_CONFIG, FeedConfig, feed_versions
from nse_research_agent.pipeline import STAGE_PASSER, run_pipeline
from nse_research_agent.session import open_paper_symbols
from nse_research_agent.store import Store, json_detail
from nse_research_agent.token import require_live_token


class MonitorError(RuntimeError):
    pass


def subscribe_universe(store: Store) -> list[dict[str, str]]:
    pipeline = store.latest_pipeline()
    if pipeline is None:
        raise MonitorError("No universe pipeline run is stored. Run the funnel before the live monitor.")
    chosen: dict[str, dict[str, str]] = {}
    for item in pipeline.get("outcomes") or []:
        if item["stage"] == STAGE_PASSER:
            chosen[item["instrument_key"]] = {
                "instrument_key": item["instrument_key"],
                "trading_symbol": item["trading_symbol"],
            }
    paper = set(open_paper_symbols(store))
    if paper:
        members = {row["instrument_key"]: row for row in store.snapshot_members()}
        by_symbol = {row["trading_symbol"]: row for row in store.snapshot_members()}
        for token in paper:
            row = members.get(token) or by_symbol.get(token)
            if row:
                chosen[row["instrument_key"]] = {
                    "instrument_key": row["instrument_key"],
                    "trading_symbol": row["trading_symbol"],
                }
    return [chosen[key] for key in sorted(chosen, key=lambda item: chosen[item]["trading_symbol"])]


def live_alert_allowed(feed_healthy: bool, symbol_healthy: bool = True) -> bool:
    return bool(feed_healthy and symbol_healthy)


def mute_live_alerts(payloads: list[dict[str, Any]], *, feed_healthy: bool) -> list[dict[str, Any]]:
    if feed_healthy:
        return payloads
    for row in payloads:
        row["alert_eligible"] = False
        row["phone_alert"] = False
        row["cap_selected"] = False
        row["live_alert_muted"] = True
        row["freshness_label"] = "stale"
        row["mute_reason"] = "stale_feed"
    return payloads


def synthetic_session_events(
    members: list[dict[str, str]],
    session: date,
    prices: dict[str, float],
    *,
    until: datetime | None = None,
    every_seconds: int = 20,
    config: FeedConfig = FEED_CONFIG,
) -> list[FeedEvent]:
    start = datetime(session.year, session.month, session.day, tzinfo=IST)
    open_at, close_at = session_bounds(start, config)
    end = until.astimezone(IST) if until is not None else close_at
    events: list[FeedEvent] = [
        FeedEvent(kind="heartbeat", at=open_at, detail="session_open"),
    ]
    cursor = open_at
    step = timedelta(seconds=every_seconds)
    last_tick_at = open_at
    while cursor < end:
        events.append(FeedEvent(kind="heartbeat", at=cursor, detail="tick_window"))
        for member in members:
            key = member["instrument_key"]
            price = float(prices.get(key) or prices.get(member["trading_symbol"]) or 100.0)
            events.append(
                FeedEvent(
                    kind="tick",
                    at=cursor,
                    tick=Tick(
                        instrument_key=key,
                        ltp=price,
                        ltq=10,
                        ltt_ms=int(cursor.timestamp() * 1000),
                        received_at=cursor,
                        cp=price,
                        source="simulated",
                    ),
                )
            )
        last_tick_at = cursor
        cursor += step
    events.append(FeedEvent(kind="heartbeat", at=end, detail="session_mark"))
    _ = last_tick_at
    return events


def last_closes(store: Store, members: list[dict[str, str]], session: date) -> dict[str, float]:
    prices: dict[str, float] = {}
    cutoff = session.isoformat()
    for member in members:
        bars = [
            row
            for row in store.candles_for(member["instrument_key"], INTERVAL_DAILY)
            if str(row["bar_start"])[:10] <= cutoff
        ]
        if bars:
            prices[member["instrument_key"]] = float(bars[-1]["close"])
            prices[member["trading_symbol"]] = float(bars[-1]["close"])
    return prices


class MonitorState:
    def __init__(
        self,
        session: date,
        members: list[dict[str, str]],
        *,
        feed_mode: str,
        config: FeedConfig = FEED_CONFIG,
    ) -> None:
        self.session = session
        self.members = members
        self.keys = [row["instrument_key"] for row in members]
        self.symbols = {row["instrument_key"]: row["trading_symbol"] for row in members}
        self.feed_mode = feed_mode
        self.config = config
        self.builder = CandleBuilder(config=config)
        self.reconnects = 0
        self.host_sleep = False
        self.socket_up = True
        self.feed_healthy = True
        self.started_at: datetime | None = None
        self.last_event_at: datetime | None = None
        self.last_tick_at: datetime | None = None
        self.last_heartbeat_at: datetime | None = None
        self.last_loop_at: datetime | None = None
        self.symbol_last_tick: dict[str, datetime] = {}
        self.symbol_last_price: dict[str, float] = {}
        self.symbol_ticks: dict[str, int] = {key: 0 for key in self.keys}
        self.stale_now: set[str] = set()
        self.incidents: list[dict[str, Any]] = []
        self.incomplete_reasons: list[str] = []
        self.closed_rows: list[dict[str, Any]] = []

    def incident(self, kind: str, at: datetime, *, instrument_key: str | None = None, detail: str | None = None) -> None:
        self.incidents.append(
            {
                "session_date": self.session.isoformat(),
                "kind": kind,
                "instrument_key": instrument_key,
                "detail": detail,
                "created_at": to_ist_iso(at),
            }
        )


def run_monitor(
    store: Store,
    settings: Settings,
    feed: SimulatedFeed | LiveFeed,
    *,
    as_of: date | None = None,
    until: datetime | None = None,
    config: FeedConfig = FEED_CONFIG,
    persist: bool = True,
) -> dict[str, Any]:
    session = as_of or last_session_on_or_before(now_ist().date())
    if not is_expected_session(session) and as_of is not None:
        session = last_session_on_or_before(as_of)
    if store.latest_pipeline() is None:
        run_pipeline(store, settings, as_of=session)
    members = subscribe_universe(store)
    if not members:
        raise MonitorError("Passer subscribe list is empty.")
    if len(members) > config.ltpc_key_cap:
        raise MonitorError(
            f"Passer subscribe list has {len(members)} keys, above the LTPC cap of {config.ltpc_key_cap}."
        )
    started = to_ist_iso(now_ist())
    run_id = store.start_run("monitor", feed.mode, started) if persist else None
    state = MonitorState(session, members, feed_mode=feed.mode, config=config)
    try:
        if isinstance(feed, LiveFeed):
            _run_live(feed, state, until=until)
        else:
            _run_events(feed.events(), state)
        end_at = until or parse_clock(
            datetime(session.year, session.month, session.day, tzinfo=IST),
            config.session_close,
        )
        _finish_bars(state, end_at)
        result = _persist_monitor(store, settings, state, persist=persist)
        if persist and run_id is not None:
            store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail(result["counts"]))
        return result
    except Exception as exc:
        if persist and run_id is not None:
            store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise


def _run_events(events: Iterable[FeedEvent], state: MonitorState) -> None:
    for event in events:
        _on_event(state, event)


def _on_event(state: MonitorState, event: FeedEvent) -> None:
    at = event.at.astimezone(IST)
    if state.started_at is None:
        state.started_at = at
    if state.last_loop_at is not None:
        gap = (at - state.last_loop_at).total_seconds()
        if gap > state.config.host_sleep_seconds:
            state.host_sleep = True
            state.incident("host_sleep", at, detail=f"gap_seconds={int(gap)}")
    state.last_loop_at = at
    state.last_event_at = at
    if event.kind == "heartbeat":
        state.last_heartbeat_at = at
        state.socket_up = True
    elif event.kind == "disconnect":
        state.socket_up = False
        state.feed_healthy = False
        state.reconnects += 1
        state.incident("socket_down", at, detail=event.detail)
    elif event.kind == "reconnect":
        state.socket_up = True
        state.last_heartbeat_at = at
        state.incident("reconnect", at, detail=event.detail or "resubscribe_ltpc")
    elif event.kind == "token_expired":
        state.socket_up = False
        state.feed_healthy = False
        state.incident("token_expired", at, detail="live path stopped")
    elif event.kind == "tick" and event.tick is not None:
        _on_tick(state, event.tick, at)
    _refresh_health(state, at)
    closed = state.builder.close_through(at)
    state.closed_rows.extend(row for row in closed if not row.get("rejected"))


def _on_tick(state: MonitorState, tick: Tick, at: datetime) -> None:
    if tick.instrument_key not in state.symbols:
        return
    state.last_tick_at = at
    state.symbol_last_tick[tick.instrument_key] = at
    state.symbol_last_price[tick.instrument_key] = tick.ltp
    state.symbol_ticks[tick.instrument_key] = state.symbol_ticks.get(tick.instrument_key, 0) + 1
    closed = state.builder.on_tick(
        tick.instrument_key,
        price=tick.ltp,
        quantity=tick.ltq,
        trade_ms=tick.ltt_ms,
        received_at=at,
    )
    state.closed_rows.extend(row for row in closed if not row.get("rejected"))


def _refresh_health(state: MonitorState, at: datetime) -> None:
    stale: set[str] = set()
    open_at, close_at = session_bounds(at, state.config)
    in_session = open_at <= at <= close_at
    if not state.socket_up:
        state.feed_healthy = False
    elif state.last_heartbeat_at is not None:
        age = (at - state.last_heartbeat_at).total_seconds()
        if in_session and age > state.config.stale_seconds:
            state.feed_healthy = False
        elif state.socket_up:
            state.feed_healthy = True
    if in_session:
        for key in state.keys:
            last = state.symbol_last_tick.get(key)
            if last is None:
                if (at - open_at).total_seconds() > state.config.stale_seconds:
                    stale.add(key)
            elif (at - last).total_seconds() > state.config.stale_seconds:
                stale.add(key)
    newly = stale - state.stale_now
    for key in sorted(newly):
        state.incident("stale_symbol", at, instrument_key=key, detail="ticks_stopped")
    if stale and state.feed_healthy and not newly and state.stale_now == stale:
        pass
    if stale:
        # Symbol stale does not by itself drop the socket, but live-looking alerts stay muted.
        pass
    recovered = state.stale_now - stale
    for key in sorted(recovered):
        state.incident("stale_cleared", at, instrument_key=key)
    state.stale_now = stale
    if not state.socket_up:
        state.feed_healthy = False


def _finish_bars(state: MonitorState, end_at: datetime) -> None:
    closed = state.builder.close_through(end_at)
    state.closed_rows.extend(row for row in closed if not row.get("rejected"))
    _refresh_health(state, end_at)
    reasons: list[str] = []
    if state.host_sleep:
        reasons.append("host_sleep")
    if not state.socket_up:
        reasons.append("socket_down")
    if not state.feed_healthy:
        reasons.append("feed_unhealthy")
    open_at, close_at = session_bounds(end_at, state.config)
    if end_at.astimezone(IST) < close_at:
        reasons.append("monitor_ended_early")
    if state.started_at is None or state.started_at > open_at + timedelta(seconds=state.config.stale_seconds):
        reasons.append("monitor_started_late")
    missing = [key for key in state.keys if state.symbol_ticks.get(key, 0) == 0]
    if missing:
        reasons.append("subscribed_symbol_silent")
    if state.stale_now:
        reasons.append("stale_symbols_at_close")
    # Deduplicate while keeping order.
    seen: set[str] = set()
    ordered = []
    for item in reasons:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    state.incomplete_reasons = ordered


def _persist_monitor(
    store: Store,
    settings: Settings,
    state: MonitorState,
    *,
    persist: bool,
) -> dict[str, Any]:
    session_iso = state.session.isoformat()
    status = "complete" if not state.incomplete_reasons else "incomplete"
    marked_at = to_ist_iso(state.last_event_at or now_ist())
    closed_unique: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for row in state.closed_rows:
        closed_unique[(row["instrument_key"], row["interval"], row["bar_start"], row["source"])] = row
    closed_rows = list(closed_unique.values())
    forming_left = [
        {"instrument_key": key[0], "interval": key[1], "bar_start": to_ist_iso(bar.bar_start)}
        for key, bar in state.builder.forming.items()
    ]
    health_rows = []
    for member in state.members:
        key = member["instrument_key"]
        last = state.symbol_last_tick.get(key)
        stale = key in state.stale_now or state.symbol_ticks.get(key, 0) == 0
        health_rows.append(
            {
                "instrument_key": key,
                "trading_symbol": member["trading_symbol"],
                "last_tick_at": to_ist_iso(last) if last else None,
                "last_price": state.symbol_last_price.get(key),
                "tick_count": state.symbol_ticks.get(key, 0),
                "stale": stale,
                "unhealthy": stale or not state.feed_healthy,
                "reason": "no_ticks" if state.symbol_ticks.get(key, 0) == 0 else ("stale" if stale else None),
            }
        )
    if persist:
        store.upsert_candles(closed_rows)
        gap_rows = []
        open_at, close_at = session_bounds(
            datetime(state.session.year, state.session.month, state.session.day, tzinfo=IST),
            state.config,
        )
        for member in state.members:
            gap_rows.extend(
                state.builder.mark_missing_minutes(
                    member["instrument_key"],
                    start=open_at,
                    end=close_at,
                    marked_at=marked_at,
                )
            )
        store.append_gaps(gap_rows)
        store.replace_symbol_health(session_iso, health_rows)
        for incident in state.incidents:
            store.insert_incident(incident)
        store.upsert_live_session(
            {
                "session_date": session_iso,
                "status": status,
                "feed_mode": state.feed_mode,
                "subscribe_mode": state.config.subscribe_mode,
                "subscribed_count": len(state.members),
                "reconnects": state.reconnects,
                "stale_symbol_count": sum(1 for row in health_rows if row["stale"]),
                "host_sleep": state.host_sleep,
                "started_at": to_ist_iso(state.started_at) if state.started_at else None,
                "finished_at": marked_at,
                "last_tick_at": to_ist_iso(state.last_tick_at) if state.last_tick_at else None,
                "last_heartbeat_at": to_ist_iso(state.last_heartbeat_at) if state.last_heartbeat_at else None,
                "incomplete_reasons": state.incomplete_reasons,
                "detail": {
                    "versions": feed_versions(state.config),
                    "forming_bars_discarded": len(forming_left),
                    "closed_bars": len(closed_rows),
                    "live_alerts_allowed": live_alert_allowed(state.feed_healthy and not state.stale_now),
                    "orders": "disabled",
                },
            }
        )
        _promote_missing_daily(store, state, closed_rows)
    counts = {
        "subscribed": len(state.members),
        "closed_bars": len(closed_rows),
        "reconnects": state.reconnects,
        "stale_symbols": sum(1 for row in health_rows if row["stale"]),
        "incidents": len(state.incidents),
        "forming_bars_held": len(forming_left),
    }
    return {
        "as_of_session": session_iso,
        "status": status,
        "incomplete_reasons": state.incomplete_reasons,
        "feed_mode": state.feed_mode,
        "subscribe_mode": state.config.subscribe_mode,
        "subscribed": [
            {"instrument_key": row["instrument_key"], "trading_symbol": row["trading_symbol"]}
            for row in state.members
        ],
        "counts": counts,
        "feed_healthy": state.feed_healthy,
        "live_alerts_allowed": live_alert_allowed(state.feed_healthy and not bool(state.stale_now)),
        "host_sleep": state.host_sleep,
        "versions": feed_versions(state.config),
        "orders": "disabled",
        "phone_alerts": "deferred",
        "note": "Forming bars are not stored and are not strategy inputs. REST is never labeled live.",
    }


def _promote_missing_daily(store: Store, state: MonitorState, closed_rows: list[dict[str, Any]]) -> None:
    session_iso = state.session.isoformat()
    promoted = []
    for row in closed_rows:
        if row["interval"] != INTERVAL_DAILY:
            continue
        existing = [
            item
            for item in store.candles_for(row["instrument_key"], INTERVAL_DAILY)
            if str(item["bar_start"])[:10] == session_iso
        ]
        delayed = [item for item in existing if item.get("freshness") == "delayed_rest" or item.get("source") == "upstox"]
        if delayed:
            continue
        promoted.append(
            {
                **row,
                "interval": INTERVAL_DAILY,
                "bar_start": session_iso,
                "source": SOURCE_LIVE,
                "freshness": FRESHNESS_CLOSED_BAR,
            }
        )
    if promoted:
        store.upsert_candles(promoted)


def _run_live(feed: LiveFeed, state: MonitorState, *, until: datetime | None) -> None:
    require_live_token()
    try:
        asyncio.run(_live_loop(feed, state, until=until))
    except FeedError:
        raise
    except Exception as exc:
        raise FeedError(f"Live monitor failed: {type(exc).__name__}") from exc


async def _live_loop(feed: LiveFeed, state: MonitorState, *, until: datetime | None) -> None:
    try:
        import websockets
    except ImportError as exc:
        raise FeedError("Live monitor needs the websockets package.") from exc

    session = state.session
    open_at, close_at = session_bounds(
        datetime(session.year, session.month, session.day, tzinfo=IST),
        state.config,
    )
    stop_at = until.astimezone(IST) if until is not None else close_at
    backoff = state.config.reconnect_backoff_seconds
    first = True
    while True:
        now = now_ist()
        if now >= stop_at:
            break
        try:
            uri = feed.authorize()
            async with websockets.connect(uri, ping_interval=20, ping_timeout=20, max_size=2**23) as socket:
                if not first:
                    _on_event(state, FeedEvent(kind="reconnect", at=now_ist(), detail="resubscribe_ltpc"))
                first = False
                state.socket_up = True
                for index in range(0, len(state.keys), state.config.subscribe_chunk):
                    chunk = state.keys[index : index + state.config.subscribe_chunk]
                    await socket.send(subscribe_bytes(chunk, mode=state.config.subscribe_mode))
                backoff = state.config.reconnect_backoff_seconds
                while now_ist() < stop_at:
                    try:
                        raw = await asyncio.wait_for(socket.recv(), timeout=state.config.stale_seconds)
                    except asyncio.TimeoutError:
                        stamp = now_ist()
                        _refresh_health(state, stamp)
                        state.last_loop_at = stamp
                        continue
                    stamp = now_ist()
                    _on_event(state, FeedEvent(kind="heartbeat", at=stamp, detail="frame"))
                    if isinstance(raw, str):
                        raw = raw.encode("utf-8")
                    try:
                        ticks = ticks_from_feed_bytes(raw, stamp)
                    except FeedError as exc:
                        state.incident("decode_error", stamp, detail=str(exc))
                        continue
                    for tick in ticks:
                        _on_event(state, FeedEvent(kind="tick", at=stamp, tick=tick))
        except Exception as exc:
            stamp = now_ist()
            message = str(exc)
            if "401" in message or "403" in message or "token" in message.lower():
                _on_event(state, FeedEvent(kind="token_expired", at=stamp, detail="authorize_or_socket"))
                break
            _on_event(state, FeedEvent(kind="disconnect", at=stamp, detail=type(exc).__name__))
            if now_ist() >= stop_at:
                break
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, state.config.reconnect_backoff_max_seconds)
    feed.close()
    _ = open_at
