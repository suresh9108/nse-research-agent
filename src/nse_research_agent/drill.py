"""Offline stale-feed drill.

Uses a simulated LTPC tape. One subscribed name goes silent past the stale
rule. Live-looking alerts must stay muted. This is not a live Upstox test.
No orders.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from nse_research_agent.clock import IST, now_ist, to_ist_iso
from nse_research_agent.config import Settings
from nse_research_agent.feed import FeedEvent, SimulatedFeed, Tick
from nse_research_agent.feed_config import FEED_CONFIG
from nse_research_agent.monitor import last_closes, run_monitor, subscribe_universe
from nse_research_agent.notify import SENT_STATUSES, dispatch_primary_alerts
from nse_research_agent.pipeline import run_pipeline
from nse_research_agent.store import Store


class DrillError(RuntimeError):
    pass


def _tick(key: str, at: datetime, price: float) -> FeedEvent:
    return FeedEvent(
        kind="tick",
        at=at,
        tick=Tick(
            instrument_key=key,
            ltp=price,
            ltq=5,
            ltt_ms=int(at.timestamp() * 1000),
            received_at=at,
            cp=price,
            source="simulated",
        ),
    )


def stale_feed_events(
    members: list[dict[str, str]],
    session: date,
    prices: dict[str, float],
    *,
    stale_key: str,
    stale_after_seconds: int = FEED_CONFIG.stale_seconds,
) -> tuple[list[FeedEvent], datetime]:
    start = datetime(session.year, session.month, session.day, 9, 15, tzinfo=IST)
    later = start + timedelta(seconds=stale_after_seconds + 15)
    events = [FeedEvent(kind="heartbeat", at=start, detail="drill_open")]
    for member in members:
        key = member["instrument_key"]
        price = float(prices.get(key) or prices.get(member["trading_symbol"]) or 100.0)
        events.append(_tick(key, start, price))
    events.append(FeedEvent(kind="heartbeat", at=later, detail="drill_stale_window"))
    for member in members:
        key = member["instrument_key"]
        if key == stale_key:
            continue
        price = float(prices.get(key) or prices.get(member["trading_symbol"]) or 100.0)
        events.append(_tick(key, later, price))
    return events, later


def run_stale_feed_drill(
    store: Store,
    settings: Settings,
    *,
    as_of: date,
) -> dict[str, Any]:
    if store.latest_snapshot() is None:
        raise DrillError("No cash snapshot stored. Run offline-bootstrap or ingest first.")
    if store.latest_pipeline() is None:
        run_pipeline(store, settings, as_of=as_of)
    members = subscribe_universe(store)
    if not members:
        raise DrillError("Passer set is empty. The drill needs at least one subscribed name.")
    stale_member = members[0]
    prices = last_closes(store, members, as_of)
    events, until = stale_feed_events(
        members,
        as_of,
        prices,
        stale_key=stale_member["instrument_key"],
    )
    monitor = run_monitor(
        store,
        settings,
        SimulatedFeed(events),
        as_of=as_of,
        until=until,
    )
    ideas_before = [
        (idea.get("idea_id"), idea.get("status"), idea.get("outcome"))
        for idea in store.paper_ideas()
    ]
    dispatch = dispatch_primary_alerts(store, settings, as_of=as_of)
    ideas_after = [
        (idea.get("idea_id"), idea.get("status"), idea.get("outcome"))
        for idea in store.paper_ideas()
    ]
    health = {row["instrument_key"]: row for row in store.symbol_health(as_of.isoformat())}
    stale_row = health.get(stale_member["instrument_key"]) or {}
    notes = store.notifications_for(as_of.isoformat())
    sent = [row for row in notes if row.get("status") in SENT_STATUSES]
    live = store.live_session(as_of.isoformat()) or {}
    checks = {
        "feed_mode_simulated": monitor.get("feed_mode") == "simulated",
        "session_incomplete": monitor.get("status") == "incomplete",
        "stale_symbol_marked": bool(stale_row.get("stale")),
        "live_alerts_disallowed": monitor.get("live_alerts_allowed") is False,
        "dispatch_muted": bool(dispatch.get("muted")) and int(dispatch.get("alerts_sent") or 0) == 0,
        "no_sent_or_logged_alert": not sent,
        "live_session_incomplete": live.get("status") == "incomplete",
        "paper_ledger_unchanged": ideas_before == ideas_after,
        "orders_disabled": monitor.get("orders") == "disabled",
    }
    passed = all(checks.values())
    result = {
        "as_of_session": as_of.isoformat(),
        "passed": passed,
        "checks": checks,
        "stale_symbol": stale_member["trading_symbol"],
        "stale_instrument_key": stale_member["instrument_key"],
        "stale_rule_seconds": FEED_CONFIG.stale_seconds,
        "monitor": {
            "status": monitor.get("status"),
            "incomplete_reasons": monitor.get("incomplete_reasons"),
            "feed_mode": monitor.get("feed_mode"),
            "live_alerts_allowed": monitor.get("live_alerts_allowed"),
            "stale_symbols": (monitor.get("counts") or {}).get("stale_symbols"),
        },
        "dispatch": {
            "muted": dispatch.get("muted"),
            "mute_reason": dispatch.get("mute_reason"),
            "alerts_sent": dispatch.get("alerts_sent"),
        },
        "live_upstox_tested": False,
        "orders": "disabled",
        "note": (
            "Simulated stale-feed drill. This does not prove the live Upstox socket. "
            "No live-looking alert may fire while the feed is stale."
        ),
    }
    path = write_drill_file(settings, result)
    result["drill_path"] = str(path)
    result["finished_at"] = to_ist_iso(now_ist())
    return result


def write_drill_file(settings: Settings, result: dict[str, Any]) -> Path:
    directory = settings.data_dir / "drills"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"stale-feed-{result['as_of_session']}.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    latest = directory / "stale-feed-latest.json"
    latest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path
