"""Phone read models for Home, Signals, History, Paper, Report, and Settings.

Payloads come from stored evaluations and the paper ledger. Prices are never invented.
"""

from __future__ import annotations

import socket
from collections import Counter
from datetime import datetime
from typing import Any

from nse_research_agent.calendar import is_expected_session
from nse_research_agent.clock import IST, now_ist
from nse_research_agent.costs import COST_MODEL, round_trip_pnl
from nse_research_agent.feed_config import FEED_CONFIG, feed_versions
from nse_research_agent.filters import versions_payload
from nse_research_agent.fcm import fcm_configured
from nse_research_agent.notify import FOOTER, alert_card, phone_alerts_enabled
from nse_research_agent.pairing import pairing_state
from nse_research_agent.paper import STATUS_CLOSED, STATUS_OPEN, STATUS_PENDING
from nse_research_agent.store import Store
from nse_research_agent.strategies import STRATEGY_CONFIG, strategy_versions
from nse_research_agent.token import token_configured
from nse_research_agent.versions import frozen_versions


BANNER = "Laptop analyzes. Phone alerts. You trade manually. This app never places orders."


def host_name() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return "host"


def market_session_label(now: datetime | None = None) -> str:
    current = now.astimezone(IST) if now is not None else now_ist()
    day = current.date()
    if not is_expected_session(day):
        return "closed"
    minutes = current.hour * 60 + current.minute
    if 9 * 60 <= minutes < 9 * 60 + 15:
        return "pre_open"
    if 9 * 60 + 15 <= minutes <= 15 * 60 + 30:
        return "open"
    return "closed"


def _pipeline_counts(store: Store) -> dict[str, Any]:
    pipeline = store.latest_pipeline()
    strategy = store.latest_strategy_run()
    counts = dict((pipeline or {}).get("counts") or {})
    strategy_counts = dict((strategy or {}).get("counts") or {})
    notes = store.notifications_for((strategy or {}).get("as_of_session"))
    alerts_pushed = sum(1 for row in notes if row.get("status") in {"logged", "sent", "fcm_sent"})
    return {
        "cash_loaded": counts.get("cash_loaded", 0),
        "broken_dropped": counts.get("broken_dropped", 0),
        "illiquid_dropped": counts.get("illiquid_dropped", 0),
        "survivors": counts.get("survivors", 0),
        "screen_passers": counts.get("screen_passers", 0),
        "full_evaluations": strategy_counts.get("full_evaluations", 0),
        "alerts_pushed": alerts_pushed,
        "evaluations_logged": strategy_counts.get("evaluations_logged", 0),
        "as_of_session": (pipeline or {}).get("as_of_session"),
        "incomplete_universe": pipeline is None or counts.get("cash_loaded", 0) == 0,
    }


def _feed_status(store: Store) -> dict[str, Any]:
    live = store.latest_live_session()
    if live is None:
        return {
            "status": "unknown",
            "feed_mode": None,
            "last_tick_at": None,
            "freshness_label": "delayed_rest",
            "stale": False,
        }
    stale = live.get("status") != "complete" or int(live.get("stale_symbol_count") or 0) > 0
    if live.get("feed_mode") == "live" and not stale:
        label = "live"
    elif stale:
        label = "stale"
    elif live.get("feed_mode") == "simulated":
        label = "simulated"
    else:
        label = "closed_bar"
    return {
        "status": live.get("status"),
        "feed_mode": live.get("feed_mode"),
        "subscribe_mode": live.get("subscribe_mode"),
        "last_tick_at": live.get("last_tick_at"),
        "freshness_label": label,
        "stale": stale,
        "session_date": live.get("session_date"),
        "incomplete_reasons": live.get("incomplete_reasons") or [],
    }


def home_payload(store: Store) -> dict[str, Any]:
    funnel = _pipeline_counts(store)
    strategy = store.latest_strategy_run()
    ideas = store.paper_ideas()
    open_ideas = [
        idea
        for idea in ideas
        if idea.get("status") in {STATUS_PENDING, STATUS_OPEN} and idea.get("strategy_id") != "B0"
    ]
    paper_pnl = sum(
        float(idea["pnl_after_costs"])
        for idea in ideas
        if idea.get("pnl_after_costs") is not None and idea.get("strategy_id") != "B0"
    )
    feed = _feed_status(store)
    live = store.latest_live_session()
    snapshot = store.latest_snapshot()
    return {
        "market_session": market_session_label(),
        "feed_status": feed["status"],
        "feed": feed,
        "last_update": (live or {}).get("last_tick_at")
        or (strategy or {}).get("created_at")
        or (snapshot or {}).get("created_at"),
        "engine_health": "ok",
        "host_name": host_name(),
        "funnel": {key: funnel[key] for key in funnel if key != "incomplete_universe"},
        "today": {
            "active_paper_ideas": len(open_ideas),
            "no_trade_count": (strategy or {}).get("counts", {}).get("no_trade", 0),
            "paper_pnl_after_costs": paper_pnl,
            "paper_only": True,
        },
        "banner": BANNER,
        "incomplete_universe": funnel["incomplete_universe"],
        "bootstrap_note": (
            "Universe load is incomplete. Home does not claim that all NSE names are live."
            if funnel["incomplete_universe"]
            else None
        ),
        "orders": "disabled",
        "paper_only": True,
        "footer": FOOTER,
    }


def _signal_tab(row: dict[str, Any]) -> str:
    payload = row.get("payload") or {}
    strategy_id = row.get("strategy_id")
    decision = row.get("decision")
    if strategy_id in {"S1", "S2"} and decision == "BUY":
        return "alert"
    if strategy_id == "C2":
        return "research"
    if decision in {"NO_TRADE", "SCREEN_FAIL", "BROKEN", "ILLIQUID"} or strategy_id == "PIPELINE":
        return "digest"
    if decision == "HOLD":
        return "alert"
    return "digest"


def _card_from_evaluation(row: dict[str, Any]) -> dict[str, Any]:
    payload = dict(row.get("payload") or {})
    card = alert_card(payload, freshness_label=payload.get("freshness_label"))
    card.update(
        {
            "evaluation_id": row.get("evaluation_id"),
            "decision": row.get("decision"),
            "reason": row.get("reason") or payload.get("reason"),
            "one_line_reason": row.get("reason") or payload.get("reason"),
            "tab": _signal_tab(row),
            "alert_eligible": bool(row.get("alert_eligible")),
            "phone_alert": bool(row.get("phone_alert")),
            "cap_overflow": bool(payload.get("cap_overflow")),
            "silent": bool(payload.get("silent") or row.get("strategy_id") == "C2"),
            "strategy_id": row.get("strategy_id"),
            "strategy_version": row.get("strategy_version") or payload.get("strategy_version"),
            "symbol": row.get("trading_symbol") or payload.get("symbol"),
        }
    )
    if row.get("decision") != "BUY":
        card["side"] = None
    return card


def signals_payload(store: Store, tab: str | None = None) -> dict[str, Any]:
    run = store.latest_strategy_run()
    if run is None:
        return {
            "strategy_run": None,
            "cards": [],
            "tabs": {"alert": 0, "research": 0, "digest": 0},
            "message": "No strategy session stored yet.",
            "orders": "disabled",
        }
    cards = [
        _card_from_evaluation(row)
        for row in run["evaluations"]
        if row.get("strategy_id") in {"S1", "S2", "C2", "PIPELINE"}
    ]
    wanted = (tab or "").strip().lower()
    if wanted in {"alert", "research", "digest"}:
        cards = [card for card in cards if card["tab"] == wanted]
    counts = Counter(card["tab"] for card in [_card_from_evaluation(row) for row in run["evaluations"] if row.get("strategy_id") in {"S1", "S2", "C2", "PIPELINE"}])
    return {
        "as_of_session": run["as_of_session"],
        "tab": wanted or "all",
        "cards": cards,
        "tabs": {
            "alert": counts.get("alert", 0),
            "research": counts.get("research", 0),
            "digest": counts.get("digest", 0),
        },
        "orders": "disabled",
        "footer": FOOTER,
    }


def signal_detail(store: Store, evaluation_id: int) -> dict[str, Any] | None:
    row = store.evaluation(evaluation_id)
    if row is None:
        return None
    card = _card_from_evaluation(row)
    payload = dict(row.get("payload") or {})
    card["payload"] = payload
    card["freshness_badge"] = card.get("freshness_label")
    card["orders"] = "disabled"
    card["place_order"] = False
    return card


def history_payload(store: Store, strategy_version: str | None = None) -> dict[str, Any]:
    ideas = [
        idea
        for idea in store.paper_ideas()
        if idea.get("status") == STATUS_CLOSED and idea.get("strategy_id") != "B0"
    ]
    if strategy_version:
        ideas = [idea for idea in ideas if idea.get("strategy_version") == strategy_version]
    rows = []
    for idea in ideas:
        rows.append(
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "strategy_version": idea.get("strategy_version"),
                "status": idea.get("status"),
                "outcome": idea.get("outcome"),
                "signal_session": idea.get("signal_session"),
                "fill_session": idea.get("fill_session"),
                "exit_session": idea.get("exit_session"),
                "pnl_after_costs": idea.get("pnl_after_costs"),
                "r_multiple": idea.get("r_multiple"),
                "paper_only": True,
            }
        )
    losers = [row for row in rows if row.get("outcome") == "HIT_SL"]
    expired = [row for row in rows if row.get("outcome") == "EXPIRED"]
    return {
        "ideas": rows,
        "losers_visible": True,
        "loser_count": len(losers),
        "expired_count": len(expired),
        "strategy_version": strategy_version,
        "label": "paper-only",
        "orders": "disabled",
    }


def _stress_pnl(idea: dict[str, Any]) -> float | None:
    if idea.get("fill_price") is None or idea.get("exit_price") is None:
        return idea.get("pnl_after_costs")
    quantity = idea.get("quantity")
    if not quantity:
        return idea.get("pnl_after_costs")
    # Stored fills already include 1x slippage. Rebuild from the slipped prices
    # by applying the extra 1x band for the 2x toggle, without inventing a new print.
    entry = float(idea["fill_price"]) * (1.0 + COST_MODEL.slippage_pct)
    exit_price = float(idea["exit_price"]) * (1.0 - COST_MODEL.slippage_pct)
    return float(round_trip_pnl(float(quantity), entry, exit_price)["pnl_after_costs"])


def paper_payload(store: Store, *, stress: bool = False) -> dict[str, Any]:
    ideas = [idea for idea in store.paper_ideas() if idea.get("strategy_id") != "B0"]
    closed = [idea for idea in ideas if idea.get("status") == STATUS_CLOSED]
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    curve = []
    pnls = []
    for idea in closed:
        pnl = _stress_pnl(idea) if stress else idea.get("pnl_after_costs")
        if pnl is None:
            continue
        value = float(pnl)
        pnls.append(value)
        equity += value
        peak = max(peak, equity)
        max_drawdown = min(max_drawdown, equity - peak)
        curve.append({"idea_id": idea.get("idea_id"), "equity": equity, "pnl_after_costs": value})
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value <= 0]
    return {
        "label": "paper-only",
        "stress_slippage": "2x" if stress else "1x",
        "trade_count": len(pnls),
        "open_count": sum(1 for idea in ideas if idea.get("status") in {STATUS_PENDING, STATUS_OPEN}),
        "pnl_after_costs": sum(pnls),
        "win_count": len(wins),
        "loss_count": len(losses),
        "max_drawdown": max_drawdown,
        "curve": curve,
        "ideas": [
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "status": idea.get("status"),
                "outcome": idea.get("outcome"),
                "pnl_after_costs": (_stress_pnl(idea) if stress else idea.get("pnl_after_costs")),
                "paper_only": True,
            }
            for idea in ideas
        ],
        "cost_version": COST_MODEL.version,
        "orders": "disabled",
        "note": "Paper P/L after costs. This is not live account P/L.",
    }


from nse_research_agent.costs import COST_MODEL as _COST_MODEL  # noqa: E402


def report_payload(store: Store) -> dict[str, Any]:
    scorecard = store.latest_scorecard()
    run = store.latest_strategy_run()
    evaluations = (run or {}).get("evaluations") or []
    no_trade_reasons = Counter(
        row.get("reason")
        for row in evaluations
        if row.get("decision") == "NO_TRADE"
    )
    challenger_buys = [
        {
            "symbol": row.get("trading_symbol"),
            "strategy_id": row.get("strategy_id"),
            "strategy_version": row.get("strategy_version"),
            "reason": row.get("reason"),
        }
        for row in evaluations
        if row.get("strategy_id") == "C2" and row.get("decision") == "BUY"
    ]
    payload = dict((scorecard or {}).get("payload") or {})
    return {
        "as_of_session": payload.get("as_of_session") or (run or {}).get("as_of_session"),
        "session_status": payload.get("session_status"),
        "scorecard": payload or None,
        "funnel": payload.get("funnel") or _pipeline_counts(store),
        "outcomes_to_review": payload.get("resolutions") or {},
        "why_no_trade": [{"reason": reason, "count": count} for reason, count in no_trade_reasons.most_common()],
        "research_queue": challenger_buys,
        "auto_promote": False,
        "orders": "disabled",
        "paper_only": True,
        "note": "Daily research report. The research queue does not auto-promote a challenger.",
    }


def settings_payload(store: Store) -> dict[str, Any]:
    live = store.latest_live_session()
    pairing = pairing_state(store)
    return {
        "host_reachable": True,
        "host_name": host_name(),
        "feed_source": (live or {}).get("feed_mode") or "none",
        "last_tick_at": (live or {}).get("last_tick_at"),
        "stale_rule_seconds": FEED_CONFIG.stale_seconds,
        "feed_version": FEED_CONFIG.version,
        "pairing": pairing,
        "notification_toggles": {
            "phone_alerts_enabled": phone_alerts_enabled(store),
            "fcm_configured": fcm_configured(),
            "channel": "fcm" if fcm_configured() else "local_log",
        },
        "order_placement": "disabled",
        "order_credentials_stored": False,
        "token_configured": token_configured(),
        "versions": {
            "universe": versions_payload(),
            "strategies": strategy_versions(STRATEGY_CONFIG),
            "feed": feed_versions(),
            "costs": COST_MODEL.version,
            "c1": frozen_versions()["c1"],
            "c2": frozen_versions()["c2"],
            "freeze_note": frozen_versions()["freeze_note"],
        },
        "versions_read_only": True,
        "paper_clock_started": False,
        "orders": "disabled",
        "footer": FOOTER,
    }
