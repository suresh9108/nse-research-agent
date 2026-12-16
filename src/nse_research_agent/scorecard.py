"""After-close evaluation and the daily scorecard.

Incomplete sessions are operations failures. They are not scored as skill.
Primary alerts dispatch after a complete evaluation. Stale or incomplete feeds mute them. No orders.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import Settings
from nse_research_agent.feed_config import FEED_CONFIG, feed_versions
from nse_research_agent.fcm import fcm_configured
from nse_research_agent.notify import dispatch_primary_alerts
from nse_research_agent.pipeline import PipelineError, run_pipeline
from nse_research_agent.session import (
    SessionError,
    open_paper_symbols,
    resolve_open_ideas,
    run_session,
)
from nse_research_agent.store import Store, json_detail
from nse_research_agent.strategies import STRATEGY_CONFIG


class ScorecardError(RuntimeError):
    pass


def run_after_close(
    store: Store,
    settings: Settings,
    *,
    as_of: date,
    persist: bool = True,
) -> dict[str, Any]:
    started = to_ist_iso(now_ist())
    run_id = store.start_run("after_close", "offline", started) if persist else None
    try:
        session_iso = as_of.isoformat()
        live = store.live_session(session_iso)
        reasons = list((live or {}).get("incomplete_reasons") or [])
        if live is None:
            reasons = ["monitor_not_run"]
            status = "incomplete"
        else:
            status = live.get("status") or "incomplete"
            if status != "complete" and not reasons:
                reasons = ["feed_unhealthy"]
        incomplete = status != "complete"
        if incomplete:
            resolve_open_ideas(store, as_of, persist=persist, session_incomplete=True)
            pipeline = run_pipeline(
                store,
                settings,
                as_of=as_of,
                open_paper_symbols=open_paper_symbols(store),
            )
            session_result = {
                "as_of_session": session_iso,
                "counts": {
                    **pipeline["counts"],
                    "full_evaluations": 0,
                    "no_trade": 0,
                    "alerts_pushed": 0,
                    "phone_alerts": 0,
                    "evaluations_logged": pipeline["counts"].get("evaluations_logged", 0),
                    "skipped": "incomplete_session",
                },
                "alerts_pushed": 0,
                "orders": "disabled",
                "evaluations": [],
            }
        else:
            session_result = run_session(store, settings, as_of=as_of, resolve=True)
        dispatch = dispatch_primary_alerts(store, settings, as_of=as_of, persist=persist)
        scorecard = build_scorecard(
            store,
            as_of=as_of,
            session_status=status,
            incomplete_reasons=reasons,
            session_result=session_result,
            dispatch=dispatch,
        )
        if persist:
            path = write_scorecard_file(settings, scorecard)
            scorecard["path"] = str(path)
            store.insert_scorecard(
                {
                    "as_of_session": session_iso,
                    "session_status": status,
                    "payload": scorecard,
                    "path": str(path),
                    "created_at": to_ist_iso(now_ist()),
                }
            )
            store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail({"status": status}))
        return scorecard
    except (PipelineError, SessionError, ScorecardError):
        if persist and run_id is not None:
            store.finish_run(run_id, "error", to_ist_iso(now_ist()), "after_close_failed")
        raise
    except Exception as exc:
        if persist and run_id is not None:
            store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise


def build_scorecard(
    store: Store,
    *,
    as_of: date,
    session_status: str,
    incomplete_reasons: list[str],
    session_result: dict[str, Any],
    dispatch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    session_iso = as_of.isoformat()
    live = store.live_session(session_iso) or {}
    health = store.symbol_health(session_iso)
    incidents = store.incidents_for(session_iso)
    pipeline = store.latest_pipeline()
    ideas = store.paper_ideas()
    counts = session_result.get("counts") or {}
    closed_today = [
        idea
        for idea in ideas
        if idea.get("exit_session") == session_iso and idea.get("strategy_id") != "B0"
    ]
    open_ideas = [
        {
            "symbol": idea["trading_symbol"],
            "strategy_id": idea["strategy_id"],
            "status": idea["status"],
            "stop": idea.get("stop"),
            "t1": idea.get("t1"),
            "invalidation": (idea.get("payload") or {}).get("invalidation_after_fill")
            or (idea.get("payload") or {}).get("invalidation_before_fill"),
        }
        for idea in ideas
        if idea.get("status") in {"PENDING_FILL", "OPEN"} and idea.get("strategy_id") != "B0"
    ]
    outcomes: dict[str, int] = {}
    for idea in closed_today:
        label = idea.get("outcome") or "UNKNOWN"
        outcomes[label] = outcomes.get(label, 0) + 1
    paper_today = sum(float(idea["pnl_after_costs"]) for idea in closed_today if idea.get("pnl_after_costs") is not None)
    paper_running = sum(
        float(idea["pnl_after_costs"])
        for idea in ideas
        if idea.get("pnl_after_costs") is not None and idea.get("strategy_id") != "B0"
    )
    funnel = (pipeline or {}).get("counts") or {}
    dispatch = dispatch or {}
    dispatch_counts = dispatch.get("counts") or {}
    alerts_sent = int(dispatch.get("alerts_sent") or dispatch_counts.get("alerts_sent") or 0)
    duplicates_blocked = int(
        dispatch.get("duplicates_blocked") or dispatch_counts.get("duplicates_blocked") or 0
    )
    muted = bool(dispatch.get("muted")) or session_status != "complete"
    channel = "fcm" if fcm_configured() else "local_log"
    return {
        "as_of_session": session_iso,
        "session_status": session_status,
        "incomplete_reasons": incomplete_reasons,
        "operations_failure": session_status != "complete",
        "feed": {
            "mode": live.get("feed_mode"),
            "subscribe_mode": live.get("subscribe_mode") or FEED_CONFIG.subscribe_mode,
            "subscribed_count": live.get("subscribed_count") or 0,
            "reconnects": live.get("reconnects") or 0,
            "stale_symbols": live.get("stale_symbol_count") or 0,
            "host_sleep": bool(live.get("host_sleep")),
            "last_tick_at": live.get("last_tick_at"),
            "healthy_symbols": sum(1 for row in health if not row.get("unhealthy")),
            "unhealthy_symbols": [
                row["trading_symbol"] for row in health if row.get("unhealthy")
            ],
        },
        "funnel": {
            "cash_loaded": funnel.get("cash_loaded", counts.get("cash_loaded", 0)),
            "broken_dropped": funnel.get("broken_dropped", counts.get("broken_dropped", 0)),
            "illiquid_dropped": funnel.get("illiquid_dropped", counts.get("illiquid_dropped", 0)),
            "survivors": funnel.get("survivors", counts.get("survivors", 0)),
            "screen_fail": funnel.get("screen_fail", counts.get("screen_fail", 0)),
            "screen_passers": funnel.get("screen_passers", counts.get("screen_passers", 0)),
            "full_evaluations": counts.get("full_evaluations", 0),
            "alerts_pushed": alerts_sent,
            "evaluations_logged": counts.get("evaluations_logged", 0),
        },
        "evaluations": {
            "no_trade": counts.get("no_trade", 0),
            "buy": counts.get("buy", 0),
            "hold": counts.get("hold", 0),
            "alert_eligible": counts.get("alert_eligible", 0),
            "cap_overflow": counts.get("cap_overflow", 0),
            "challenger_signals": counts.get("challenger_signals", 0),
            "duplicates_blocked": duplicates_blocked,
            "alerts_sent": alerts_sent,
            "live_looking_alerts_muted": muted,
        },
        "resolutions": outcomes,
        "paper": {
            "label": "paper-only",
            "pnl_today_after_costs": paper_today,
            "pnl_running_after_costs": paper_running,
            "open_ideas": open_ideas,
            "closed_today": len(closed_today),
        },
        "incidents": [
            {"kind": row["kind"], "instrument_key": row.get("instrument_key"), "detail": row.get("detail")}
            for row in incidents
        ],
        "versions": {
            "feed": feed_versions(),
            "strategies": {
                "s1": STRATEGY_CONFIG.s1_version,
                "s2": STRATEGY_CONFIG.s2_version,
            },
        },
        "checks": {
            "host_stayed_up": not bool(live.get("host_sleep")) and session_status == "complete",
            "losers_remain_visible": _losers_remain_visible(ideas),
            "no_live_alert_while_stale": _no_live_alert_while_stale(
                store, session_iso, session_status, live, alerts_sent
            ),
            "phone_push": channel,
            "alerts_muted": muted,
        },
        "orders": "disabled",
        "note": "Daily scorecard. Incomplete sessions are operations failures, not strategy results.",
    }


def _losers_remain_visible(ideas: list[dict[str, Any]]) -> bool:
    closed = [
        idea
        for idea in ideas
        if idea.get("status") == "CLOSED" and idea.get("strategy_id") != "B0"
    ]
    for idea in closed:
        if idea.get("outcome") not in {
            "HIT_T1",
            "HIT_SL",
            "INVALIDATED",
            "EXPIRED",
            "UNSCORED_DATA",
        }:
            return False
    return True


def _no_live_alert_while_stale(
    store: Store,
    session_iso: str,
    session_status: str,
    live: dict[str, Any],
    alerts_sent: int,
) -> bool:
    stale = (
        session_status != "complete"
        or bool(live.get("host_sleep"))
        or int(live.get("stale_symbol_count") or 0) > 0
    )
    if not stale:
        return True
    if alerts_sent:
        return False
    sent = {"logged", "sent", "fcm_sent"}
    return not any(row.get("status") in sent for row in store.notifications_for(session_iso))


def write_scorecard_file(settings: Settings, scorecard: dict[str, Any]) -> Path:
    directory = settings.data_dir / "reports"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"scorecard-{scorecard['as_of_session']}.json"
    path.write_text(json.dumps(scorecard, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    latest = directory / "scorecard-latest.json"
    latest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path
