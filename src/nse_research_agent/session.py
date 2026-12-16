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
from nse_research_agent.store import Store, json_detail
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
    ideas: list[dict[str, Any]] = []
    evaluations: list[dict[str, Any]] = []
    for session in sessions:
        ideas = resolve_open_ideas(store, session, model=model, persist=False, ideas=ideas)
        run_pipeline(
            store,
            settings,
            as_of=session,
            open_paper_symbols=_open_symbols_from_ideas(ideas),
        )
        pipeline = store.latest_pipeline()
        if pipeline is None:
            raise SessionError("Replay pipeline did not persist.")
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


def replay_window(
    store: Store,
    settings: Settings,
    *,
    start: date,
    through: date,
    config: StrategyConfig = STRATEGY_CONFIG,
    model: CostModel = COST_MODEL,
) -> dict[str, Any]:
    stored_before = store.latest_strategy_run()
    window = walk_window(store, settings, start=start, through=through, config=config, model=model, persist=True)
    stored_evals: list[dict[str, Any]] = []
    after_id = stored_before["strategy_run_id"] if stored_before else 0
    with store.session() as conn:
        run_rows = conn.execute(
            "SELECT strategy_run_id FROM strategy_runs WHERE strategy_run_id > ? ORDER BY strategy_run_id",
            (after_id,),
        ).fetchall()
    for row in run_rows:
        stored_evals.extend(store.evaluations_for_run(int(row["strategy_run_id"])))

    replay_evals = simulate_window(
        store, settings, start=start, through=through, config=config, model=model
    )
    stored_strategy = [row for row in stored_evals if row["strategy_id"] in {"S1", "S2", "C2", "B0"}]
    diffs = diff_evaluations(stored_strategy, replay_evals)
    result = {
        "start_session": window["start_session"],
        "through_session": window["through_session"],
        "sessions": window["sessions"],
        "stored_evaluations": len(stored_strategy),
        "replay_evaluations": len(replay_evals),
        "diff": diffs,
        "diff_empty": not diffs,
        "counts": (window.get("last_session") or {}).get("counts"),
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
        "note": "Replay recomputes stored candles. Challengers stay silent. No orders.",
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
