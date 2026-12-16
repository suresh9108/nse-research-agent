"""Deduped primary alerts.

Primary S1/S2 BUY paper ideas only. Challengers, NO TRADE, stale feeds, and
duplicates stay off the lock screen. FCM is used only when host credentials
and a paired device token exist. Otherwise the host writes a local log.
No orders.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Callable

from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import Settings
from nse_research_agent.fcm import FcmError, fcm_configured, send_fcm_message
from nse_research_agent.store import Store
from nse_research_agent.strategies import DECISION_BUY, STRATEGY_CONFIG


PRIMARY_STRATEGIES = {"S1", "S2"}
SENT_STATUSES = {"logged", "sent", "fcm_sent"}
FOOTER = "Paper research record. The app will not place an order."
LOCK_FOOTER = "No order will be placed."
REQUIRED_FIELDS = (
    "symbol",
    "exchange",
    "side",
    "last_closed_price",
    "entry_range",
    "stop",
    "t1",
    "reward_to_risk",
    "strategy_id",
    "strategy_version",
    "timeframe",
    "reason",
    "quality_checklist",
    "signal_expiry",
    "paper_time_stop",
    "data_timestamp",
    "freshness_label",
)


class NotifyError(RuntimeError):
    pass


def phone_alerts_enabled(store: Store) -> bool:
    value = store.host_setting("phone_alerts_enabled", "true")
    return str(value).strip().lower() not in {"0", "false", "off", "no"}


def dedupe_key(payload: dict[str, Any], session: str) -> str:
    return "|".join(
        [
            session,
            str(payload.get("symbol") or ""),
            str(payload.get("strategy_id") or ""),
            str(payload.get("side") or payload.get("decision") or ""),
            _num(payload.get("planned_entry")),
            _num(payload.get("stop")),
            _num(payload.get("t1")),
        ]
    )


def _num(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.6f}"
    except (TypeError, ValueError):
        return str(value)


def payload_complete(payload: dict[str, Any]) -> bool:
    if any(payload.get(field) in (None, "", []) for field in REQUIRED_FIELDS):
        return False
    if not (payload.get("invalidation_before_fill") or payload.get("invalidation_after_fill")):
        return False
    footer = str(payload.get("footer") or "")
    return "will not place an order" in footer.lower()


def alert_card(payload: dict[str, Any], *, freshness_label: str | None = None) -> dict[str, Any]:
    card = {
        "symbol": payload.get("symbol"),
        "exchange": payload.get("exchange") or "NSE",
        "side": payload.get("side") or "BUY",
        "decision": payload.get("decision"),
        "last_closed_price": payload.get("last_closed_price"),
        "current_or_last_closed_price": payload.get("last_closed_price"),
        "entry_range": payload.get("entry_range"),
        "planned_entry": payload.get("planned_entry"),
        "stop": payload.get("stop"),
        "t1": payload.get("t1"),
        "reward_to_risk": payload.get("reward_to_risk"),
        "strategy_id": payload.get("strategy_id"),
        "strategy_version": payload.get("strategy_version"),
        "timeframe": payload.get("timeframe") or "1d",
        "reason": payload.get("reason"),
        "quality_checklist": payload.get("conditions") or [],
        "quality_score": payload.get("quality_score"),
        "quality_note": payload.get("quality_note"),
        "invalidation": payload.get("invalidation_before_fill") or payload.get("invalidation_after_fill"),
        "invalidation_before_fill": payload.get("invalidation_before_fill"),
        "invalidation_after_fill": payload.get("invalidation_after_fill"),
        "signal_expiry": payload.get("signal_expiry"),
        "paper_time_stop": payload.get("paper_time_stop"),
        "data_timestamp": payload.get("data_timestamp") or payload.get("bar_close"),
        "freshness_label": freshness_label or payload.get("freshness_label") or "closed_bar",
        "source": payload.get("source"),
        "session": payload.get("session"),
        "footer": FOOTER,
        "lock_screen_footer": LOCK_FOOTER,
        "orders": "disabled",
        "paper_only": True,
    }
    return card


def lock_screen_text(card: dict[str, Any]) -> dict[str, str]:
    title = f"{card.get('symbol')} {card.get('side')} paper"
    body = (
        f"entry {card.get('planned_entry')}  stop {card.get('stop')}  "
        f"T1 {card.get('t1')}  expiry {card.get('signal_expiry')}. {LOCK_FOOTER}"
    )
    return {"title": title, "body": body}


def feed_mutes_alerts(store: Store, session: str) -> tuple[bool, str]:
    live = store.live_session(session)
    if live is None:
        return True, "monitor_not_run"
    if live.get("status") != "complete":
        return True, "session_incomplete"
    if live.get("host_sleep"):
        return True, "host_sleep"
    if int(live.get("stale_symbol_count") or 0) > 0:
        return True, "stale_feed"
    reasons = live.get("incomplete_reasons") or []
    if any(item in {"socket_down", "feed_unhealthy", "stale_feed", "stale_symbols_at_close"} for item in reasons):
        return True, "stale_feed"
    return False, ""


def symbol_muted(store: Store, session: str, instrument_key: str | None, symbol: str | None) -> bool:
    for row in store.symbol_health(session):
        if instrument_key and row.get("instrument_key") == instrument_key:
            return bool(row.get("stale") or row.get("unhealthy"))
        if symbol and row.get("trading_symbol") == symbol:
            return bool(row.get("stale") or row.get("unhealthy"))
    return False


def dispatch_primary_alerts(
    store: Store,
    settings: Settings,
    *,
    as_of: date,
    persist: bool = True,
    fcm_transport: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    session = as_of.isoformat()
    created = to_ist_iso(now_ist())
    muted, mute_reason = feed_mutes_alerts(store, session)
    enabled = phone_alerts_enabled(store)
    run = store.strategy_run_for_session(session)
    evaluations = (run or {}).get("evaluations") or []
    already = store.sent_dedupe_keys()
    counts = {
        "candidates": 0,
        "alerts_sent": 0,
        "duplicates_blocked": 0,
        "muted": 0,
        "overflow": 0,
        "incomplete_payload": 0,
        "challengers_silenced": 0,
        "skipped": 0,
    }
    logged: list[dict[str, Any]] = []
    channel = "fcm" if fcm_configured() else "local_log"

    def record(row: dict[str, Any]) -> None:
        logged.append(row)
        if persist:
            store.insert_notification(row)
            _append_log_file(settings, row)

    if not enabled:
        result = _result(session, counts, channel, muted=True, mute_reason="notifications_disabled")
        return result

    for evaluation in evaluations:
        payload = dict(evaluation.get("payload") or {})
        strategy_id = evaluation.get("strategy_id") or payload.get("strategy_id")
        decision = evaluation.get("decision") or payload.get("decision")
        if strategy_id == "C2" and decision == DECISION_BUY:
            counts["challengers_silenced"] += 1
            continue
        if strategy_id not in PRIMARY_STRATEGIES or decision != DECISION_BUY:
            continue
        counts["candidates"] += 1
        key = dedupe_key(payload, session)
        card = alert_card(payload)
        base = {
            "as_of_session": session,
            "evaluation_id": evaluation.get("evaluation_id"),
            "symbol": evaluation.get("trading_symbol") or payload.get("symbol"),
            "strategy_id": strategy_id,
            "dedupe_key": key,
            "channel": channel,
            "payload": card,
            "created_at": created,
        }
        if payload.get("cap_overflow") or not evaluation.get("alert_eligible"):
            counts["overflow"] += 1
            record({**base, "status": "overflow", "reason": "daily_cap"})
            continue
        if key in already:
            counts["duplicates_blocked"] += 1
            record({**base, "status": "duplicate", "reason": "duplicate_suppressed"})
            continue
        if muted or symbol_muted(
            store,
            session,
            evaluation.get("instrument_key") or payload.get("instrument_key"),
            evaluation.get("trading_symbol") or payload.get("symbol"),
        ):
            counts["muted"] += 1
            record({**base, "status": "muted", "reason": mute_reason or "stale_feed"})
            continue
        if payload.get("freshness_label") == "stale" or payload.get("live_alert_muted"):
            counts["muted"] += 1
            record({**base, "status": "muted", "reason": "stale_feed"})
            continue
        if not payload_complete(card):
            counts["incomplete_payload"] += 1
            record({**base, "status": "skipped", "reason": "incomplete_payload"})
            continue
        send_status, send_reason, used_channel = _deliver(
            store,
            card,
            channel=channel,
            fcm_transport=fcm_transport,
        )
        already.add(key)
        if send_status in {"logged", "sent", "fcm_sent"}:
            counts["alerts_sent"] += 1
            if persist and evaluation.get("evaluation_id") is not None:
                store.mark_evaluation_phone_alert(int(evaluation["evaluation_id"]))
        else:
            counts["skipped"] += 1
        record({**base, "channel": used_channel, "status": send_status, "reason": send_reason})

    if persist and run is not None:
        _update_run_alert_counts(store, run, counts)
    return _result(session, counts, channel, muted=muted, mute_reason=mute_reason if muted else "")


def _deliver(
    store: Store,
    card: dict[str, Any],
    *,
    channel: str,
    fcm_transport: Callable[..., dict[str, Any]] | None,
) -> tuple[str, str, str]:
    if channel != "fcm":
        return "logged", "local_notification_log", "local_log"
    devices = [row for row in store.paired_devices() if row.get("fcm_token")]
    if not devices:
        return "logged", "no_device_fcm_token", "local_log"
    text = lock_screen_text(card)
    sent_any = False
    last_error = ""
    for device in devices:
        try:
            send_fcm_message(
                device_token=str(device["fcm_token"]),
                title=text["title"],
                body=text["body"],
                data={
                    "symbol": card.get("symbol"),
                    "side": card.get("side"),
                    "entry": card.get("planned_entry"),
                    "stop": card.get("stop"),
                    "t1": card.get("t1"),
                    "expiry": card.get("signal_expiry"),
                    "footer": LOCK_FOOTER,
                },
                transport=fcm_transport,
            )
            sent_any = True
        except FcmError as exc:
            last_error = str(exc)
        except Exception:
            last_error = "fcm_send_failed"
    if sent_any:
        return "fcm_sent", "fcm", "fcm"
    return "logged", last_error or "fcm_unavailable", "local_log"


def _append_log_file(settings: Settings, row: dict[str, Any]) -> Path:
    directory = settings.data_dir / "notifications"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"notifications-{row['as_of_session']}.jsonl"
    slim = {
        "as_of_session": row["as_of_session"],
        "symbol": row.get("symbol"),
        "strategy_id": row.get("strategy_id"),
        "status": row.get("status"),
        "reason": row.get("reason"),
        "channel": row.get("channel"),
        "dedupe_key": row.get("dedupe_key"),
        "created_at": row.get("created_at"),
        "payload": row.get("payload"),
        "orders": "disabled",
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(slim, sort_keys=True, default=str) + "\n")
    latest = directory / "notifications-latest.jsonl"
    latest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _update_run_alert_counts(store: Store, run: dict[str, Any], counts: dict[str, Any]) -> None:
    updated = dict(run.get("counts") or {})
    updated["alerts_pushed"] = counts["alerts_sent"]
    updated["phone_alerts"] = counts["alerts_sent"]
    updated["duplicates_blocked"] = counts["duplicates_blocked"]
    with store.session() as conn:
        conn.execute(
            "UPDATE strategy_runs SET counts = ? WHERE strategy_run_id = ?",
            (json.dumps(updated, sort_keys=True), run["strategy_run_id"]),
        )


def _result(
    session: str,
    counts: dict[str, Any],
    channel: str,
    *,
    muted: bool,
    mute_reason: str,
) -> dict[str, Any]:
    return {
        "as_of_session": session,
        "channel": channel if fcm_configured() else "local_log",
        "fcm_configured": fcm_configured(),
        "muted": muted,
        "mute_reason": mute_reason or None,
        "daily_alert_cap": STRATEGY_CONFIG.daily_alert_cap,
        "counts": counts,
        "alerts_sent": counts["alerts_sent"],
        "duplicates_blocked": counts["duplicates_blocked"],
        "orders": "disabled",
        "note": "Primary paper alerts only. Challengers stay silent. The app will not place an order.",
    }
