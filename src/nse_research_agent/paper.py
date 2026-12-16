"""Paper fill rules and outcome labels.

Decision on the closed bar. Entry is the next session open plus slippage.
If stop and target trade in the same bar, the stop is assumed first.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from nse_research_agent.calendar import expected_sessions, next_session
from nse_research_agent.costs import COST_MODEL, CostModel, buy_fill, round_trip_pnl, sell_fill
from nse_research_agent.indicators import sma
from nse_research_agent.strategies import bar_date


OUTCOME_HIT_T1 = "HIT_T1"
OUTCOME_HIT_SL = "HIT_SL"
OUTCOME_INVALIDATED = "INVALIDATED"
OUTCOME_EXPIRED = "EXPIRED"
OUTCOME_UNSCORED = "UNSCORED_DATA"

STATUS_PENDING = "PENDING_FILL"
STATUS_OPEN = "OPEN"
STATUS_CLOSED = "CLOSED"


def new_idea_from_signal(payload: dict[str, Any], evaluation_id: int | None = None) -> dict[str, Any]:
    session = str(payload["session"])
    fill_session = next_session(date.fromisoformat(session)).isoformat()
    return {
        "evaluation_id": evaluation_id,
        "strategy_id": payload["strategy_id"],
        "strategy_version": payload["strategy_version"],
        "parent_strategy_id": payload.get("parent_strategy_id"),
        "trading_symbol": payload["symbol"],
        "instrument_key": payload["instrument_key"],
        "signal_session": session,
        "status": STATUS_PENDING,
        "side": "BUY",
        "planned_entry": payload.get("planned_entry") or payload.get("last_closed_price"),
        "stop": payload.get("stop"),
        "t1": payload.get("t1"),
        "horizon_days": int(payload.get("horizon_days") or 0),
        "fill_session": fill_session,
        "fill_price": None,
        "exit_session": None,
        "exit_price": None,
        "outcome": None,
        "outcome_reason": None,
        "pnl_after_costs": None,
        "r_multiple": None,
        "holding_days": None,
        "quantity": None,
        "yesterday_high": payload.get("yesterday_high"),
        "breakout_close": payload.get("breakout_close"),
        "atr_14": payload.get("atr_14"),
        "pullback_low": payload.get("pullback_low"),
        "stretch_low": payload.get("stretch_low"),
        "baseline": bool(payload.get("baseline")),
        "payload": payload,
    }


def _bar_on(bars: list[dict[str, Any]], session: str) -> dict[str, Any] | None:
    for row in bars:
        if bar_date(row) == session:
            return row
    return None


def _closes_through(bars: list[dict[str, Any]], session: str) -> list[float]:
    return [float(row["close"]) for row in bars if bar_date(row) <= session]


def _holding_days(fill_session: str, current: str) -> int:
    start = date.fromisoformat(fill_session)
    end = date.fromisoformat(current)
    return len(expected_sessions(start, end))


def _close_idea(
    idea: dict[str, Any],
    *,
    session: str,
    raw_exit: float,
    outcome: str,
    reason: str,
    model: CostModel,
    stress: bool,
) -> dict[str, Any]:
    exit_fill = sell_fill(raw_exit, model, stress=stress)
    quantity = float(idea["quantity"])
    pnl = round_trip_pnl(quantity, float(idea["fill_price"]), exit_fill, model)
    risk = None
    if idea.get("stop") is not None and idea.get("fill_price") is not None:
        risk = float(idea["fill_price"]) - float(idea["stop"])
    r_multiple = None
    if risk and risk > 0:
        r_multiple = (exit_fill - float(idea["fill_price"])) / risk
    idea.update(
        {
            "status": STATUS_CLOSED,
            "exit_session": session,
            "exit_price": exit_fill,
            "outcome": outcome,
            "outcome_reason": reason,
            "pnl_after_costs": pnl["pnl_after_costs"],
            "r_multiple": r_multiple,
            "holding_days": _holding_days(str(idea["fill_session"]), session) if idea.get("fill_session") else None,
            "exit_costs": pnl,
        }
    )
    return idea


def _mark_unfilled(idea: dict[str, Any], session: str, outcome: str, reason: str) -> dict[str, Any]:
    idea.update(
        {
            "status": STATUS_CLOSED,
            "exit_session": session,
            "outcome": outcome,
            "outcome_reason": reason,
            "pnl_after_costs": 0.0,
            "r_multiple": None,
            "holding_days": 0,
        }
    )
    return idea


def _recompute_s1_levels(idea: dict[str, Any], entry: float) -> None:
    atr14 = idea.get("atr_14")
    pullback_low = idea.get("pullback_low")
    if atr14 is None or pullback_low is None:
        return
    atr_stop = entry - 1.5 * float(atr14)
    stop = min(float(pullback_low), atr_stop)
    idea["stop"] = stop
    if stop < entry:
        idea["t1"] = entry + 2.0 * (entry - stop)


def try_fill_idea(
    idea: dict[str, Any],
    bar: dict[str, Any] | None,
    *,
    session: str,
    model: CostModel = COST_MODEL,
    stress: bool = False,
    incomplete: bool = False,
) -> dict[str, Any]:
    if idea["status"] != STATUS_PENDING:
        return idea
    if session < str(idea["fill_session"]):
        return idea
    if incomplete or bar is None:
        if session >= str(idea["fill_session"]):
            return _mark_unfilled(idea, session, OUTCOME_UNSCORED, "incomplete_or_missing_fill_bar")
        return idea

    open_ = float(bar["open"])
    strategy_id = idea["strategy_id"]

    if strategy_id == "S2":
        breakout_close = float(idea.get("breakout_close") or idea["planned_entry"])
        atr14 = idea.get("atr_14")
        yesterday_high = idea.get("yesterday_high")
        if yesterday_high is not None and open_ < float(yesterday_high):
            return _mark_unfilled(idea, session, OUTCOME_INVALIDATED, "open_back_below_breakout_level")
        if atr14 is not None and open_ > breakout_close + 0.5 * float(atr14):
            return _mark_unfilled(idea, session, OUTCOME_EXPIRED, "unfilled_chase_skip")

    stop = idea.get("stop")
    t1 = idea.get("t1")
    if strategy_id in {"S1", "S2", "C2"}:
        if stop is not None and open_ <= float(stop):
            return _mark_unfilled(idea, session, OUTCOME_INVALIDATED, "gap_through_stop_before_fill")
        if t1 is not None and open_ >= float(t1):
            return _mark_unfilled(idea, session, OUTCOME_INVALIDATED, "gap_above_t1_before_fill")

    entry = buy_fill(open_, model, stress=stress)
    if strategy_id == "S1":
        _recompute_s1_levels(idea, entry)

    idea["fill_price"] = entry
    idea["quantity"] = model.notional / entry
    idea["status"] = STATUS_OPEN
    idea["fill_raw_open"] = open_
    return idea


def manage_open_idea(
    idea: dict[str, Any],
    bar: dict[str, Any] | None,
    bars: list[dict[str, Any]],
    *,
    session: str,
    model: CostModel = COST_MODEL,
    stress: bool = False,
    incomplete: bool = False,
) -> dict[str, Any]:
    if idea["status"] != STATUS_OPEN:
        return idea
    if session < str(idea["fill_session"]):
        return idea
    if incomplete or bar is None:
        return _close_or_unscored(idea, session)

    open_ = float(bar["open"])
    high = float(bar["high"])
    low = float(bar["low"])
    close = float(bar["close"])
    stop = idea.get("stop")
    t1 = idea.get("t1")
    baseline = bool(idea.get("baseline") or idea["strategy_id"] == "B0")

    if not baseline and stop is not None and t1 is not None:
        stop_hit = low <= float(stop) or open_ <= float(stop)
        target_hit = high >= float(t1) or open_ >= float(t1)
        if stop_hit and target_hit:
            raw = open_ if open_ <= float(stop) else float(stop)
            return _close_idea(
                idea,
                session=session,
                raw_exit=raw,
                outcome=OUTCOME_HIT_SL,
                reason="same_bar_stop_first",
                model=model,
                stress=stress,
            )
        if open_ <= float(stop):
            return _close_idea(
                idea,
                session=session,
                raw_exit=open_,
                outcome=OUTCOME_HIT_SL,
                reason="gap_through_stop",
                model=model,
                stress=stress,
            )
        if stop_hit:
            return _close_idea(
                idea,
                session=session,
                raw_exit=float(stop),
                outcome=OUTCOME_HIT_SL,
                reason="stop_traded",
                model=model,
                stress=stress,
            )
        if open_ >= float(t1):
            return _close_idea(
                idea,
                session=session,
                raw_exit=open_,
                outcome=OUTCOME_HIT_T1,
                reason="gap_through_target",
                model=model,
                stress=stress,
            )
        if target_hit:
            return _close_idea(
                idea,
                session=session,
                raw_exit=float(t1),
                outcome=OUTCOME_HIT_T1,
                reason="target_traded",
                model=model,
                stress=stress,
            )

        if idea["strategy_id"] == "S1":
            closes = _closes_through(bars, session)
            sma50 = sma(closes, 50)
            if sma50 is not None and close < sma50:
                return _close_idea(
                    idea,
                    session=session,
                    raw_exit=close,
                    outcome=OUTCOME_INVALIDATED,
                    reason="close_below_sma50",
                    model=model,
                    stress=stress,
                )
        if idea["strategy_id"] == "S2":
            level = idea.get("yesterday_high")
            if level is not None and close < float(level):
                return _close_idea(
                    idea,
                    session=session,
                    raw_exit=close,
                    outcome=OUTCOME_INVALIDATED,
                    reason="close_back_below_breakout_level",
                    model=model,
                    stress=stress,
                )
        if idea["strategy_id"] == "C2":
            stretch_low = idea.get("stretch_low")
            if stretch_low is not None and close < float(stretch_low):
                return _close_idea(
                    idea,
                    session=session,
                    raw_exit=close,
                    outcome=OUTCOME_INVALIDATED,
                    reason="close_below_stretch_low",
                    model=model,
                    stress=stress,
                )

    held = _holding_days(str(idea["fill_session"]), session)
    if held >= int(idea.get("horizon_days") or 0) > 0:
        return _close_idea(
            idea,
            session=session,
            raw_exit=close,
            outcome=OUTCOME_EXPIRED,
            reason="time_stop",
            model=model,
            stress=stress,
        )
    idea["holding_days"] = held
    return idea


def _close_or_unscored(idea: dict[str, Any], session: str) -> dict[str, Any]:
    idea.update(
        {
            "status": STATUS_CLOSED,
            "exit_session": session,
            "outcome": OUTCOME_UNSCORED,
            "outcome_reason": "incomplete_or_missing_bar",
            "pnl_after_costs": None,
            "holding_days": _holding_days(str(idea["fill_session"]), session) if idea.get("fill_session") else None,
        }
    )
    return idea


def advance_idea(
    idea: dict[str, Any],
    bars: list[dict[str, Any]],
    *,
    session: str,
    model: CostModel = COST_MODEL,
    stress: bool = False,
    incomplete: bool = False,
) -> dict[str, Any]:
    bar = _bar_on(bars, session)
    if idea["status"] == STATUS_PENDING:
        idea = try_fill_idea(
            idea, bar, session=session, model=model, stress=stress, incomplete=incomplete
        )
    if idea["status"] == STATUS_OPEN:
        idea = manage_open_idea(
            idea,
            bar,
            bars,
            session=session,
            model=model,
            stress=stress,
            incomplete=incomplete,
        )
    return idea
