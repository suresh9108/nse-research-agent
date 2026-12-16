from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from nse_research_agent.calendar import expected_sessions, last_session_on_or_before
from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import INTERVAL_DAILY, Settings
from nse_research_agent.costs import COST_MODEL, CostModel, cost_payload
from nse_research_agent.paper import (
    STATUS_CLOSED,
    STATUS_OPEN,
    STATUS_PENDING,
    advance_idea,
    new_idea_from_signal,
)
from nse_research_agent.pipeline import (
    STAGE_BROKEN,
    STAGE_ILLIQUID,
    STAGE_PASSER,
    STAGE_SCREEN_FAIL,
    resolve_as_of,
    run_pipeline,
)
from nse_research_agent.notify import SENT_STATUSES
from nse_research_agent.store import Store, json_detail
from nse_research_agent.versions import frozen_versions
from nse_research_agent.strategies import (
    DECISION_BUY,
    DECISION_HOLD,
    DECISION_NO_TRADE,
    STRATEGY_CONFIG,
    StrategyConfig,
    apply_alert_cap,
    baseline_for_primary,
    evaluate_c2,
    evaluate_s1,
    evaluate_s2,
    strategy_versions,
)


class SessionError(RuntimeError):
    pass


def _closed_bars(store: Store, instrument_key: str, as_of: date) -> list[dict[str, Any]]:
    cutoff = as_of.isoformat()
    return [row for row in store.candles_for(instrument_key, INTERVAL_DAILY) if str(row["bar_start"])[:10] <= cutoff]


def _has_gap_on(store: Store, instrument_key: str, session: date) -> bool:
    iso = session.isoformat()
    return any(str(item.get("missing_date")) == iso for item in store.gaps_for(instrument_key, INTERVAL_DAILY))


def open_idea_keys(store: Store) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for idea in store.open_paper_ideas():
        if idea["strategy_id"] == "B0":
            continue
        keys.add((idea["instrument_key"], idea["strategy_id"]))
    return keys


def open_paper_symbols(store: Store) -> list[str]:
    symbols = []
    for idea in store.open_paper_ideas():
        if idea["strategy_id"] == "B0":
            continue
        symbols.append(idea["trading_symbol"])
        symbols.append(idea["instrument_key"])
    return symbols


def resolve_open_ideas(
    store: Store,
    session: date,
    *,
    model: CostModel = COST_MODEL,
    persist: bool = True,
    ideas: list[dict[str, Any]] | None = None,
    session_incomplete: bool = False,
) -> list[dict[str, Any]]:
    working = ideas if ideas is not None else store.open_paper_ideas()
    updated: list[dict[str, Any]] = []
    for idea in working:
        if idea["status"] not in {STATUS_PENDING, STATUS_OPEN}:
            updated.append(idea)
            continue
        bars = store.candles_for(idea["instrument_key"], INTERVAL_DAILY)
        incomplete = session_incomplete or _has_gap_on(store, idea["instrument_key"], session)
        advanced = advance_idea(
            dict(idea),
            bars,
            session=session.isoformat(),
            model=model,
            incomplete=incomplete,
        )
        if persist and idea.get("idea_id") is not None:
            store.update_paper_idea(int(idea["idea_id"]), advanced)
            advanced["idea_id"] = idea["idea_id"]
        updated.append(advanced)
    return updated


def _pipeline_evaluation_rows(pipeline: dict[str, Any], session: str) -> list[dict[str, Any]]:
    rows = []
    outcomes = pipeline.get("outcomes")
    if outcomes is None:
        return rows
    for item in outcomes:
        stage = item["stage"]
        if stage == STAGE_PASSER:
            decision = "PASSER"
        elif stage == STAGE_SCREEN_FAIL:
            decision = "SCREEN_FAIL"
        elif stage == STAGE_BROKEN:
            decision = "BROKEN"
        else:
            decision = "ILLIQUID"
        rows.append(
            {
                "as_of_session": session,
                "instrument_key": item["instrument_key"],
                "trading_symbol": item["trading_symbol"],
                "stage": stage,
                "strategy_id": "PIPELINE",
                "strategy_version": None,
                "decision": decision,
                "reason": item["reason"],
                "alert_eligible": False,
                "phone_alert": False,
                "payload": {
                    "stage": stage,
                    "reason": item["reason"],
                    "reasons": item.get("reasons"),
                    "orders": "disabled",
                    "footer": "Paper research record. The app will not place an order.",
                },
            }
        )
    return rows


def evaluate_passers(
    store: Store,
    pipeline: dict[str, Any],
    session: date,
    *,
    config: StrategyConfig = STRATEGY_CONFIG,
    open_keys: set[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    keys = open_keys if open_keys is not None else open_idea_keys(store)
    payloads: list[dict[str, Any]] = []
    session_iso = session.isoformat()
    outcomes = pipeline.get("outcomes")
    if outcomes is None:
        latest = store.latest_pipeline()
        outcomes = latest["outcomes"] if latest else []
    seen: set[str] = set()
    candidates = [item for item in outcomes if item["stage"] == STAGE_PASSER]
    outcome_by_key = {item["instrument_key"]: item for item in outcomes}
    for key, _strategy in keys:
        item = outcome_by_key.get(key)
        if item and item["stage"] != STAGE_BROKEN and item not in candidates:
            candidates.append(item)
    for item in candidates:
        key = item["instrument_key"]
        if key in seen:
            continue
        seen.add(key)
        symbol = item["trading_symbol"]
        bars = _closed_bars(store, key, session)
        s1 = evaluate_s1(
            bars,
            symbol=symbol,
            instrument_key=key,
            session=session_iso,
            open_idea=(key, "S1") in keys,
            config=config,
        )
        s2 = evaluate_s2(
            bars,
            symbol=symbol,
            instrument_key=key,
            session=session_iso,
            open_idea=(key, "S2") in keys,
            config=config,
        )
        payloads.extend([s1, s2])
        if config.c2_enabled:
            payloads.append(
                evaluate_c2(
                    bars,
                    symbol=symbol,
                    instrument_key=key,
                    session=session_iso,
                    open_idea=(key, "C2") in keys,
                    config=config,
                )
            )
    apply_alert_cap(payloads, cap=config.daily_alert_cap)
    for payload in payloads:
        if payload["decision"] == DECISION_BUY and payload["strategy_id"] in {"S1", "S2"}:
            payloads.append(baseline_for_primary(payload, config=config))
    return payloads


def _strategy_rows(payloads: list[dict[str, Any]], session: str) -> list[dict[str, Any]]:
    rows = []
    for payload in payloads:
        rows.append(
            {
                "as_of_session": session,
                "instrument_key": payload.get("instrument_key"),
                "trading_symbol": payload.get("symbol"),
                "stage": "strategy",
                "strategy_id": payload["strategy_id"],
                "strategy_version": payload.get("strategy_version"),
                "decision": payload["decision"],
                "reason": payload["reason"],
                "alert_eligible": bool(payload.get("alert_eligible")),
                "phone_alert": False,
                "payload": payload,
            }
        )
    return rows


def _counts(
    pipeline_counts: dict[str, Any],
    strategy_payloads: list[dict[str, Any]],
    evaluation_rows: list[dict[str, Any]],
    ideas: list[dict[str, Any]],
) -> dict[str, Any]:
    decisions = Counter(row["decision"] for row in strategy_payloads)
    outcomes = Counter(idea.get("outcome") for idea in ideas if idea.get("outcome"))
    return {
        "cash_loaded": pipeline_counts.get("cash_loaded", 0),
        "broken_dropped": pipeline_counts.get("broken_dropped", 0),
        "illiquid_dropped": pipeline_counts.get("illiquid_dropped", 0),
        "survivors": pipeline_counts.get("survivors", 0),
        "screen_fail": pipeline_counts.get("screen_fail", 0),
        "screen_passers": pipeline_counts.get("screen_passers", 0),
        "full_evaluations": sum(1 for row in strategy_payloads if row["strategy_id"] in {"S1", "S2", "C2"}),
        "s1_buy": sum(1 for row in strategy_payloads if row["strategy_id"] == "S1" and row["decision"] == DECISION_BUY),
        "s2_buy": sum(1 for row in strategy_payloads if row["strategy_id"] == "S2" and row["decision"] == DECISION_BUY),
        "c2_buy": sum(1 for row in strategy_payloads if row["strategy_id"] == "C2" and row["decision"] == DECISION_BUY),
        "b0_records": sum(1 for row in strategy_payloads if row["strategy_id"] == "B0"),
        "no_trade": decisions.get(DECISION_NO_TRADE, 0),
        "hold": decisions.get(DECISION_HOLD, 0),
        "buy": decisions.get(DECISION_BUY, 0),
        "alert_eligible": sum(1 for row in strategy_payloads if row.get("cap_selected")),
        "cap_overflow": sum(1 for row in strategy_payloads if row.get("cap_overflow")),
        "challenger_signals": sum(
            1 for row in strategy_payloads if row["strategy_id"] == "C2" and row["decision"] == DECISION_BUY
        ),
        "alerts_pushed": 0,
        "phone_alerts": 0,
        "evaluations_logged": len(evaluation_rows),
        "open_ideas": sum(1 for idea in ideas if idea.get("status") in {STATUS_PENDING, STATUS_OPEN}),
        "closed_ideas": sum(1 for idea in ideas if idea.get("status") == STATUS_CLOSED),
        "outcomes": dict(outcomes),
        "paper_pnl_after_costs": sum(
            float(idea["pnl_after_costs"])
            for idea in ideas
            if idea.get("pnl_after_costs") is not None and idea.get("strategy_id") != "B0"
        ),
    }


def _versions(config: StrategyConfig, model: CostModel) -> dict[str, Any]:
    return {
        "strategies": strategy_versions(config),
        "costs": cost_payload(model),
    }


def run_session(
    store: Store,
    settings: Settings,
    *,
    as_of: date | None = None,
    resolve: bool = True,
    config: StrategyConfig = STRATEGY_CONFIG,
    model: CostModel = COST_MODEL,
    untrusted_corporate_actions: Iterable[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    started = to_ist_iso(now_ist())
    run_id = store.start_run("strategy", "offline", started) if persist else None
    try:
        session = resolve_as_of(store, as_of)
        if resolve:
            resolve_open_ideas(store, session, model=model, persist=persist)
        pipeline_result = run_pipeline(
            store,
            settings,
            as_of=session,
            open_paper_symbols=open_paper_symbols(store) if persist else [],
            untrusted_corporate_actions=untrusted_corporate_actions,
        )
        pipeline = store.latest_pipeline()
        if pipeline is None:
            raise SessionError("Universe pipeline did not persist.")
        payloads = evaluate_passers(store, pipeline, session, config=config)
        session_iso = session.isoformat()
        evaluation_rows = _pipeline_evaluation_rows(pipeline, session_iso) + _strategy_rows(payloads, session_iso)
        created_at = to_ist_iso(now_ist())
        ideas_created: list[dict[str, Any]] = []
        strategy_run_id = None
        if persist:
            counts_placeholder = {"pending": True}
            strategy_run_id = store.insert_strategy_run(
                {
                    "pipeline_id": pipeline["pipeline_id"],
                    "as_of_session": session_iso,
                    "through_session": session_iso,
                    "mode": "session",
                    "versions": json.dumps(_versions(config, model), sort_keys=True),
                    "counts": json.dumps(counts_placeholder, sort_keys=True),
                    "created_at": created_at,
                }
            )
            evaluation_ids = store.insert_evaluations(strategy_run_id, evaluation_rows, created_at)
            payload_by_key = []
            # Map strategy payloads to inserted evaluation ids. Pipeline rows come first.
            offset = len(evaluation_rows) - len(payloads)
            for index, payload in enumerate(payloads):
                evaluation_id = evaluation_ids[offset + index]
                payload_by_key.append((payload, evaluation_id))
                if payload["decision"] == DECISION_BUY and payload["strategy_id"] in {"S1", "S2", "C2", "B0"}:
                    idea = new_idea_from_signal(payload, evaluation_id)
                    idea["strategy_run_id"] = strategy_run_id
                    idea["evaluation_id"] = evaluation_id
                    idea_id = store.insert_paper_idea(idea)
                    idea["idea_id"] = idea_id
                    ideas_created.append(idea)
            ideas = store.paper_ideas()
            counts = _counts(pipeline_result["counts"], payloads, evaluation_rows, ideas)
            _update_run_counts(store, strategy_run_id, counts)
        else:
            ideas = ideas_created
            counts = _counts(pipeline_result["counts"], payloads, evaluation_rows, ideas)

        result = {
            "strategy_run_id": strategy_run_id,
            "pipeline_id": pipeline_result["pipeline_id"],
            "as_of_session": session_iso,
            "versions": _versions(config, model),
            "counts": counts,
            "pipeline_counts": pipeline_result["counts"],
            "evaluations": evaluation_rows,
            "ideas_opened": [
                {
                    "strategy_id": idea["strategy_id"],
                    "symbol": idea["trading_symbol"],
                    "signal_session": idea["signal_session"],
                    "status": idea["status"],
                }
                for idea in ideas_created
            ],
            "alerts_pushed": 0,
            "orders": "disabled",
            "phone_alerts": "deferred",
        }
        if persist:
            path = write_ledger_file(settings, result)
            result["ledger_path"] = str(path)
            store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail(counts))
        return result
    except Exception as exc:
        if persist and run_id is not None:
            store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise


def _update_run_counts(store: Store, strategy_run_id: int, counts: dict[str, Any]) -> None:
    with store.session() as conn:
        conn.execute(
            "UPDATE strategy_runs SET counts = ? WHERE strategy_run_id = ?",
            (json.dumps(counts, sort_keys=True), strategy_run_id),
        )


def walk_window(
    store: Store,
    settings: Settings,
    *,
    start: date,
    through: date,
    config: StrategyConfig = STRATEGY_CONFIG,
    model: CostModel = COST_MODEL,
    persist: bool = True,
) -> dict[str, Any]:
    start_session = last_session_on_or_before(start)
    end_session = last_session_on_or_before(through)
    sessions = expected_sessions(start_session, end_session)
    if not sessions:
        raise SessionError("No NSE cash sessions in the requested window.")
    last_result: dict[str, Any] | None = None
    window_evals: list[dict[str, Any]] = []
    first_run_id = None
    for session in sessions:
        last_result = run_session(
            store,
            settings,
            as_of=session,
            resolve=True,
            config=config,
            model=model,
            persist=persist,
        )
        if first_run_id is None:
            first_run_id = last_result.get("strategy_run_id")
        window_evals.extend(
            [
                row
                for row in last_result["evaluations"]
                if row["strategy_id"] in {"S1", "S2", "C2", "B0", "PIPELINE"}
            ]
        )
    # Resolve one extra step is already included because each session resolves first.
    ideas = store.paper_ideas() if persist else []
    if persist and last_result and last_result.get("strategy_run_id"):
        with store.session() as conn:
            conn.execute(
                "UPDATE strategy_runs SET through_session = ?, mode = ? WHERE strategy_run_id = ?",
                (end_session.isoformat(), "replay_window", last_result["strategy_run_id"]),
            )
    return {
        "start_session": start_session.isoformat(),
        "through_session": end_session.isoformat(),
        "sessions": [item.isoformat() for item in sessions],
        "last_session": last_result,
        "window_evaluations": window_evals,
        "ideas": ideas,
        "alerts_pushed": 0,
        "orders": "disabled",
    }


def evaluation_fingerprint(row: dict[str, Any]) -> tuple:
    payload = row.get("payload") or {}
    return (
        row.get("as_of_session") or payload.get("session"),
        row.get("trading_symbol") or payload.get("symbol"),
        row.get("strategy_id"),
        row.get("decision"),
        row.get("reason"),
        _round(payload.get("stop")),
        _round(payload.get("t1")),
        _round(payload.get("planned_entry")),
    )


def _round(value: Any) -> float | None:
    if value is None:
        return None
    return round(float(value), 6)


def diff_evaluations(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> list[dict[str, Any]]:
    left_keys = [evaluation_fingerprint(row) for row in left if row.get("strategy_id") != "PIPELINE"]
    right_keys = [evaluation_fingerprint(row) for row in right if row.get("strategy_id") != "PIPELINE"]
    diffs = []
    if left_keys != right_keys:
        left_set = set(left_keys)
        right_set = set(right_keys)
        for item in sorted(left_set - right_set):
            diffs.append({"side": "stored_only", "fingerprint": list(item)})
        for item in sorted(right_set - left_set):
            diffs.append({"side": "replay_only", "fingerprint": list(item)})
        if not diffs and left_keys != right_keys:
            diffs.append({"side": "order_or_duplicate", "stored": len(left_keys), "replay": len(right_keys)})
    return diffs


def _open_keys_from_ideas(ideas: list[dict[str, Any]]) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for idea in ideas:
        if idea.get("strategy_id") == "B0":
            continue
        if idea.get("status") in {STATUS_PENDING, STATUS_OPEN}:
            keys.add((idea["instrument_key"], idea["strategy_id"]))
    return keys


def _open_symbols_from_ideas(ideas: list[dict[str, Any]]) -> list[str]:
    symbols: list[str] = []
    for idea in ideas:
        if idea.get("strategy_id") == "B0":
            continue
        if idea.get("status") in {STATUS_PENDING, STATUS_OPEN}:
            symbols.append(idea["trading_symbol"])
            symbols.append(idea["instrument_key"])
    return symbols


def _seed_ideas_before(
    store: Store,
    start_session: date,
    *,
    model: CostModel = COST_MODEL,
) -> list[dict[str, Any]]:
    """Rebuild paper ideas opened before the replay window, then advance them to the day before start."""
    seeded: list[dict[str, Any]] = []
    for idea in store.paper_ideas():
        signal = str(idea.get("signal_session") or "")
        if not signal or signal >= start_session.isoformat():
            continue
        payload = dict(idea.get("payload") or {})
        if not payload.get("session"):
            payload["session"] = signal
        if not payload.get("strategy_id"):
            payload["strategy_id"] = idea.get("strategy_id")
        if not payload.get("strategy_version"):
            payload["strategy_version"] = idea.get("strategy_version")
        if not payload.get("symbol"):
            payload["symbol"] = idea.get("trading_symbol")
        if not payload.get("instrument_key"):
            payload["instrument_key"] = idea.get("instrument_key")
        seeded.append(new_idea_from_signal(payload, idea.get("evaluation_id")))
    if not seeded:
        return []
    first = min(date.fromisoformat(str(idea["signal_session"])) for idea in seeded)
    prior = [session for session in expected_sessions(first, start_session) if session < start_session]
    ideas = seeded
    for session in prior:
        ideas = resolve_open_ideas(store, session, model=model, persist=False, ideas=ideas)
    return ideas


def simulate_window(
    store: Store,
    settings: Settings,
    *,
    start: date,
    through: date,
    config: StrategyConfig = STRATEGY_CONFIG,
    model: CostModel = COST_MODEL,
) -> list[dict[str, Any]]:
    """Recompute evaluations from stored candles without writing strategy runs."""
    start_session = last_session_on_or_before(start)
    end_session = last_session_on_or_before(through)
    sessions = expected_sessions(start_session, end_session)
    ideas: list[dict[str, Any]] = _seed_ideas_before(store, start_session, model=model)
    evaluations: list[dict[str, Any]] = []
    for session in sessions:
        ideas = resolve_open_ideas(store, session, model=model, persist=False, ideas=ideas)
        pipeline = run_pipeline(
            store,
            settings,
            as_of=session,
            open_paper_symbols=_open_symbols_from_ideas(ideas),
            persist=False,
        )
        if not pipeline.get("outcomes"):
            raise SessionError("Replay pipeline produced no outcomes.")
        payloads = evaluate_passers(
            store,
            pipeline,
            session,
            config=config,
            open_keys=_open_keys_from_ideas(ideas),
        )
        evaluations.extend(_strategy_rows(payloads, session.isoformat()))
        for payload in payloads:
            if payload["decision"] == DECISION_BUY and payload["strategy_id"] in {"S1", "S2", "C2", "B0"}:
                ideas.append(new_idea_from_signal(payload))
    return evaluations


def stored_window_evaluations(store: Store, sessions: list[date]) -> tuple[list[dict[str, Any]], list[str]]:
    stored: list[dict[str, Any]] = []
    missing: list[str] = []
    for session in sessions:
        run = store.strategy_run_for_session(session.isoformat())
        if run is None:
            missing.append(session.isoformat())
            continue
        stored.extend(run.get("evaluations") or [])
    return stored, missing


def candle_price_mismatches(store: Store, evaluations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mismatches: list[dict[str, Any]] = []
    for row in evaluations:
        if row.get("strategy_id") not in {"S1", "S2", "C2", "B0"}:
            continue
        payload = row.get("payload") or {}
        price = payload.get("last_closed_price")
        if price is None:
            continue
        session = str(row.get("as_of_session") or payload.get("session") or "")
        key = row.get("instrument_key") or payload.get("instrument_key")
        if not session or not key:
            mismatches.append(
                {
                    "kind": "missing_identity",
                    "symbol": row.get("trading_symbol"),
                    "strategy_id": row.get("strategy_id"),
                    "session": session,
                }
            )
            continue
        bars = [
            item
            for item in store.candles_for(str(key), INTERVAL_DAILY)
            if str(item.get("bar_start"))[:10] == session
        ]
        if not bars:
            mismatches.append(
                {
                    "kind": "missing_candle",
                    "symbol": row.get("trading_symbol"),
                    "strategy_id": row.get("strategy_id"),
                    "session": session,
                    "card_price": price,
                }
            )
            continue
        close = float(bars[-1]["close"])
        if abs(close - float(price)) > 1e-6:
            mismatches.append(
                {
                    "kind": "price_mismatch",
                    "symbol": row.get("trading_symbol"),
                    "strategy_id": row.get("strategy_id"),
                    "session": session,
                    "card_price": float(price),
                    "candle_close": close,
                    "source": bars[-1].get("source"),
                    "freshness": bars[-1].get("freshness"),
                }
            )
        if str(payload.get("freshness_label") or "") == "live" and str(bars[-1].get("freshness")) != "live":
            mismatches.append(
                {
                    "kind": "rest_labeled_live",
                    "symbol": row.get("trading_symbol"),
                    "session": session,
                    "freshness_label": payload.get("freshness_label"),
                    "candle_freshness": bars[-1].get("freshness"),
                }
            )
    return mismatches


def alert_honesty_diffs(store: Store, sessions: list[date], evaluations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    by_session: dict[str, list[dict[str, Any]]] = {}
    for row in evaluations:
        by_session.setdefault(str(row.get("as_of_session")), []).append(row)
    for session in sessions:
        session_iso = session.isoformat()
        notes = store.notifications_for(session_iso)
        sent = [row for row in notes if row.get("status") in SENT_STATUSES]
        evals = by_session.get(session_iso) or []
        eval_keys = {
            (
                str(row.get("trading_symbol") or (row.get("payload") or {}).get("symbol") or ""),
                str(row.get("strategy_id") or ""),
            )
            for row in evals
            if row.get("decision") == DECISION_BUY and row.get("strategy_id") in {"S1", "S2"}
        }
        live = store.live_session(session_iso) or {}
        stale = (
            live.get("status") != "complete"
            or bool(live.get("host_sleep"))
            or int(live.get("stale_symbol_count") or 0) > 0
        ) if live else False
        for note in sent:
            strategy_id = str(note.get("strategy_id") or "")
            symbol = str(note.get("symbol") or "")
            if strategy_id not in {"S1", "S2"}:
                diffs.append(
                    {
                        "side": "unexplained_alert",
                        "reason": "non_primary_alert",
                        "session": session_iso,
                        "symbol": symbol,
                        "strategy_id": strategy_id,
                    }
                )
                continue
            if (symbol, strategy_id) not in eval_keys:
                diffs.append(
                    {
                        "side": "unexplained_alert",
                        "reason": "alert_without_primary_buy",
                        "session": session_iso,
                        "symbol": symbol,
                        "strategy_id": strategy_id,
                    }
                )
            if stale:
                diffs.append(
                    {
                        "side": "unexplained_alert",
                        "reason": "alert_while_feed_unhealthy",
                        "session": session_iso,
                        "symbol": symbol,
                        "strategy_id": strategy_id,
                    }
                )
        for row in evals:
            if row.get("strategy_id") == "C2" and row.get("phone_alert"):
                diffs.append(
                    {
                        "side": "unexplained_alert",
                        "reason": "challenger_phone_alert",
                        "session": session_iso,
                        "symbol": row.get("trading_symbol"),
                        "strategy_id": "C2",
                    }
                )
    return diffs


def loser_honesty(store: Store) -> dict[str, Any]:
    ideas = [idea for idea in store.paper_ideas() if idea.get("strategy_id") != "B0"]
    closed = [idea for idea in ideas if idea.get("status") == STATUS_CLOSED]
    missing_outcome = [idea.get("idea_id") for idea in closed if not idea.get("outcome")]
    losers = [idea for idea in closed if idea.get("outcome") == "HIT_SL"]
    expired = [idea for idea in closed if idea.get("outcome") == "EXPIRED"]
    return {
        "closed_ideas": len(closed),
        "loser_count": len(losers),
        "expired_count": len(expired),
        "missing_outcome_ids": missing_outcome,
        "losers_remain_visible": not missing_outcome,
        "losers": [
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "outcome": idea.get("outcome"),
                "pnl_after_costs": idea.get("pnl_after_costs"),
            }
            for idea in losers
        ],
        "expired": [
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "outcome": idea.get("outcome"),
                "pnl_after_costs": idea.get("pnl_after_costs"),
            }
            for idea in expired
        ],
    }


def replay_window(
    store: Store,
    settings: Settings,
    *,
    start: date,
    through: date,
    config: StrategyConfig = STRATEGY_CONFIG,
    model: CostModel = COST_MODEL,
) -> dict[str, Any]:
    start_session = last_session_on_or_before(start)
    end_session = last_session_on_or_before(through)
    sessions = expected_sessions(start_session, end_session)
    if not sessions:
        raise SessionError("No NSE cash sessions in the requested window.")
    stored_evals, missing = stored_window_evaluations(store, sessions)
    if missing:
        raise SessionError(
            "Replay needs stored evaluations for every session in the window. Missing: "
            + ", ".join(missing)
            + ". Run record-window or run-session first."
        )
    runs_before = store.strategy_run_count()
    ideas_before = len(store.paper_ideas())
    replay_evals = simulate_window(
        store, settings, start=start, through=through, config=config, model=model
    )
    stored_strategy = [row for row in stored_evals if row["strategy_id"] in {"S1", "S2", "C2", "B0"}]
    diffs = diff_evaluations(stored_strategy, replay_evals)
    price_mismatches = candle_price_mismatches(store, stored_strategy)
    alert_diffs = alert_honesty_diffs(store, sessions, stored_evals)
    losers = loser_honesty(store)
    runs_after = store.strategy_run_count()
    ideas_after = len(store.paper_ideas())
    ledger_rewritten = runs_after != runs_before or ideas_after != ideas_before
    honesty_ok = (
        not diffs
        and not price_mismatches
        and not alert_diffs
        and losers["losers_remain_visible"]
        and not ledger_rewritten
    )
    last_run = store.strategy_run_for_session(end_session.isoformat())
    result = {
        "start_session": start_session.isoformat(),
        "through_session": end_session.isoformat(),
        "sessions": [item.isoformat() for item in sessions],
        "stored_evaluations": len(stored_strategy),
        "replay_evaluations": len(replay_evals),
        "diff": diffs,
        "price_mismatches": price_mismatches,
        "alert_diffs": alert_diffs,
        "losers": losers,
        "ledger_rewritten": ledger_rewritten,
        "diff_empty": honesty_ok,
        "counts": (last_run or {}).get("counts"),
        "versions": frozen_versions(),
        "ideas": [
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "status": idea.get("status"),
                "outcome": idea.get("outcome"),
                "pnl_after_costs": idea.get("pnl_after_costs"),
            }
            for idea in store.paper_ideas()
        ],
        "alerts_pushed": 0,
        "orders": "disabled",
        "note": (
            "Replay recomputes stored candles and diffs the stored log, alerts, "
            "and card prices. It does not rewrite the ledger. Challengers stay silent. No orders."
        ),
    }
    path = write_replay_file(settings, result)
    result["replay_path"] = str(path)
    return result


def write_ledger_file(settings: Settings, result: dict[str, Any]) -> Path:
    directory = settings.data_dir / "ledger"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"session-{result['as_of_session']}-{result.get('strategy_run_id')}.json"
    slim = {
        "strategy_run_id": result.get("strategy_run_id"),
        "as_of_session": result["as_of_session"],
        "counts": result["counts"],
        "versions": result["versions"],
        "ideas_opened": result.get("ideas_opened"),
        "alerts_pushed": 0,
        "orders": "disabled",
        "evaluations": [
            {
                "symbol": row.get("trading_symbol"),
                "strategy_id": row.get("strategy_id"),
                "decision": row.get("decision"),
                "reason": row.get("reason"),
                "alert_eligible": row.get("alert_eligible"),
                "phone_alert": False,
            }
            for row in result.get("evaluations") or []
        ],
        "note": "Every evaluation is stored, including NO TRADE. Research record only.",
    }
    path.write_text(json.dumps(slim, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    latest = directory / "session-latest.json"
    latest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def write_replay_file(settings: Settings, result: dict[str, Any]) -> Path:
    directory = settings.data_dir / "ledger"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"replay-{result['start_session']}-{result['through_session']}.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    return path
