"""Versioned daily strategy rules.

Same closed bars and the same config always produce the same decision.
These are research defaults, not claims of optimality. No orders.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from nse_research_agent.indicators import atr, rsi, sma, sma_at


S1_VERSION = "S1@1.0.0"
S2_VERSION = "S2@1.0.0"
C2_VERSION = "C2@1.0.0"
B0_VERSION = "B0@1.0.0"

DECISION_BUY = "BUY"
DECISION_HOLD = "HOLD"
DECISION_NO_TRADE = "NO_TRADE"

BAR_CLOSE_CLOCK = "15:30:00+05:30"
RR_FLOOR = 1.5
MAX_RISK_PCT = 0.04


@dataclass(frozen=True)
class StrategyConfig:
    s1_version: str = S1_VERSION
    s2_version: str = S2_VERSION
    c2_version: str = C2_VERSION
    b0_version: str = B0_VERSION
    sma_slow: int = 50
    sma_fast: int = 20
    atr_period: int = 14
    volume_avg_sessions: int = 20
    rsi_period: int = 14
    s1_pullback_sessions: int = 5
    s1_atr_mult: float = 1.5
    s1_max_risk_pct: float = MAX_RISK_PCT
    s1_horizon_days: int = 10
    s1_target_r: float = 2.0
    s2_volume_mult: float = 1.5
    s2_max_range_atr: float = 2.5
    s2_chase_atr: float = 0.5
    s2_horizon_days: int = 5
    s2_target_r: float = 2.0
    c2_enabled: bool = True
    c2_rsi_stretch: float = 30.0
    c2_horizon_days: int = 5
    c2_target_r: float = 1.5
    rr_floor: float = RR_FLOOR
    daily_alert_cap: int = 5
    long_only: bool = True


STRATEGY_CONFIG = StrategyConfig()


def strategy_versions(config: StrategyConfig = STRATEGY_CONFIG) -> dict[str, Any]:
    return asdict(config)


def bar_date(row: dict[str, Any]) -> str:
    return str(row["bar_start"])[:10]


def bar_close_stamp(session: str) -> str:
    return f"{session}T{BAR_CLOSE_CLOCK}"


def _ohlcv(bars: list[dict[str, Any]]) -> tuple[list[float], list[float], list[float], list[float], list[float]]:
    opens = [float(row["open"]) for row in bars]
    highs = [float(row["high"]) for row in bars]
    lows = [float(row["low"]) for row in bars]
    closes = [float(row["close"]) for row in bars]
    volumes = [float(row["volume"]) for row in bars]
    return opens, highs, lows, closes, volumes


def _base_payload(
    *,
    symbol: str,
    instrument_key: str,
    strategy_id: str,
    version: str,
    session: str,
    bars: list[dict[str, Any]],
    decision: str,
    reason: str,
    conditions: list[dict[str, Any]],
    levels: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    last = bars[-1] if bars else {}
    passed = sum(1 for item in conditions if item.get("passed"))
    freshness = last.get("freshness") or "delayed_rest"
    quality = passed + (1 if last else 0)
    payload = {
        "symbol": symbol,
        "exchange": "NSE",
        "instrument_key": instrument_key,
        "side": "BUY" if decision == DECISION_BUY else None,
        "decision": decision,
        "reason": reason,
        "strategy_id": strategy_id,
        "strategy_version": version,
        "timeframe": "1d",
        "session": session,
        "last_closed_price": float(last["close"]) if last else None,
        "bar_close": bar_close_stamp(session),
        "data_timestamp": last.get("as_of"),
        "freshness": freshness,
        "freshness_label": "closed_bar",
        "source": last.get("source"),
        "conditions": conditions,
        "quality_score": quality,
        "quality_note": "Checklist completeness plus data freshness. Not a win probability.",
        "footer": "Paper research record. The app will not place an order.",
        "orders": "disabled",
        "alert_eligible": False,
        "phone_alert": False,
        "challenger": strategy_id == "C2",
    }
    if levels:
        payload.update(levels)
    if extra:
        payload.update(extra)
    return payload


def _condition(name: str, passed: bool, detail: Any = None) -> dict[str, Any]:
    row = {"name": name, "passed": bool(passed)}
    if detail is not None:
        row["detail"] = detail
    return row


def _risk_levels(entry: float, stop: float, target_r: float) -> dict[str, Any] | None:
    if entry <= 0 or stop >= entry:
        return None
    risk = entry - stop
    t1 = entry + target_r * risk
    rr = (t1 - entry) / risk
    return {
        "planned_entry": entry,
        "stop": stop,
        "t1": t1,
        "risk": risk,
        "risk_pct": risk / entry,
        "reward_to_risk": rr,
        "entry_range": [entry, entry],
    }


def evaluate_s1(
    bars: list[dict[str, Any]],
    *,
    symbol: str,
    instrument_key: str,
    session: str,
    open_idea: bool = False,
    config: StrategyConfig = STRATEGY_CONFIG,
) -> dict[str, Any]:
    if open_idea:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S1",
            version=config.s1_version,
            session=session,
            bars=bars,
            decision=DECISION_HOLD,
            reason="open_paper_idea_still_valid",
            conditions=[_condition("one_open_idea", True)],
            extra={"horizon_days": config.s1_horizon_days, "primary": True},
        )

    conditions: list[dict[str, Any]] = []
    if len(bars) < config.sma_slow + 1:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S1",
            version=config.s1_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="insufficient_history",
            conditions=[_condition("enough_history", False, len(bars))],
            extra={"horizon_days": config.s1_horizon_days, "primary": True},
        )

    _, highs, lows, closes, volumes = _ohlcv(bars)
    sma50 = sma(closes, config.sma_slow)
    sma50_prev = sma_at(closes, config.sma_slow, len(closes) - 2)
    sma20 = sma(closes, config.sma_fast)
    atr14 = atr(highs, lows, closes, config.atr_period)
    avg_vol = sma(volumes, config.volume_avg_sessions)
    close = closes[-1]
    volume = volumes[-1]

    trend_on = (
        sma50 is not None
        and sma50_prev is not None
        and close > sma50
        and sma50 >= sma50_prev
    )
    conditions.append(
        _condition(
            "trend_on",
            trend_on,
            {"close": close, "sma_50": sma50, "sma_50_prev": sma50_prev},
        )
    )

    pullback = False
    no_close_below_50 = True
    pullback_low = None
    window_start = len(bars) - config.s1_pullback_sessions
    if window_start < config.sma_fast:
        no_close_below_50 = False
    else:
        for index in range(window_start, len(bars)):
            day_sma20 = sma_at(closes, config.sma_fast, index)
            day_sma50 = sma_at(closes, config.sma_slow, index)
            if day_sma20 is None or day_sma50 is None:
                no_close_below_50 = False
                break
            if lows[index] <= day_sma20:
                pullback = True
                pullback_low = lows[index] if pullback_low is None else min(pullback_low, lows[index])
            if closes[index] < day_sma50:
                no_close_below_50 = False
    pullback_ok = pullback and no_close_below_50 and pullback_low is not None
    conditions.append(
        _condition(
            "pullback_toward_sma20",
            pullback_ok,
            {"pullback_low": pullback_low, "no_close_below_sma50": no_close_below_50},
        )
    )

    resume = sma20 is not None and close > sma20
    conditions.append(_condition("close_back_above_sma20", resume, {"sma_20": sma20, "close": close}))
    volume_ok = avg_vol is not None and volume >= avg_vol
    conditions.append(
        _condition("volume_at_least_avg20", volume_ok, {"volume": volume, "avg_volume_20": avg_vol})
    )

    indicators = {
        "sma_50": sma50,
        "sma_50_prev": sma50_prev,
        "sma_20": sma20,
        "atr_14": atr14,
        "avg_volume_20": avg_vol,
        "pullback_low": pullback_low,
    }

    if not (trend_on and pullback_ok and resume and volume_ok):
        failed = next(item["name"] for item in conditions if not item["passed"])
        bearish = sma50 is not None and sma50_prev is not None and close < sma50 and sma50 < sma50_prev
        reason = "bearish_avoid" if bearish and config.long_only else f"failed:{failed}"
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S1",
            version=config.s1_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason=reason,
            conditions=conditions,
            extra={**indicators, "horizon_days": config.s1_horizon_days, "primary": True},
        )

    if atr14 is None or pullback_low is None:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S1",
            version=config.s1_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="insufficient_history",
            conditions=conditions,
            extra={**indicators, "horizon_days": config.s1_horizon_days, "primary": True},
        )

    planned_entry = close
    atr_stop = planned_entry - config.s1_atr_mult * atr14
    stop = min(float(pullback_low), atr_stop)
    levels = _risk_levels(planned_entry, stop, config.s1_target_r)
    risk_ok = levels is not None and levels["risk_pct"] <= config.s1_max_risk_pct
    conditions.append(
        _condition(
            "max_risk_4pct",
            risk_ok,
            None if levels is None else {"risk_pct": levels["risk_pct"], "stop": stop},
        )
    )
    rr_ok = levels is not None and levels["reward_to_risk"] >= config.rr_floor
    conditions.append(
        _condition(
            "rr_floor",
            rr_ok,
            None if levels is None else {"reward_to_risk": levels["reward_to_risk"]},
        )
    )
    if not risk_ok or not rr_ok or levels is None:
        reason = "max_risk_exceeded" if not risk_ok else "rr_below_floor"
        if levels is None:
            reason = "stop_not_below_entry"
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S1",
            version=config.s1_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason=reason,
            conditions=conditions,
            levels=levels,
            extra={**indicators, "horizon_days": config.s1_horizon_days, "primary": True},
        )

    payload = _base_payload(
        symbol=symbol,
        instrument_key=instrument_key,
        strategy_id="S1",
        version=config.s1_version,
        session=session,
        bars=bars,
        decision=DECISION_BUY,
        reason="s1_trend_continuation",
        conditions=conditions,
        levels=levels,
        extra={
            **indicators,
            "horizon_days": config.s1_horizon_days,
            "primary": True,
            "invalidation_before_fill": "next open gaps above T1 or through the stop",
            "invalidation_after_fill": "daily close below the 50-day average, stop, or day-10",
            "signal_expiry": "next session open",
            "paper_time_stop": f"day-{config.s1_horizon_days} close",
        },
    )
    payload["alert_eligible"] = True
    return payload


def evaluate_s2(
    bars: list[dict[str, Any]],
    *,
    symbol: str,
    instrument_key: str,
    session: str,
    open_idea: bool = False,
    config: StrategyConfig = STRATEGY_CONFIG,
) -> dict[str, Any]:
    if open_idea:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S2",
            version=config.s2_version,
            session=session,
            bars=bars,
            decision=DECISION_HOLD,
            reason="open_paper_idea_still_valid",
            conditions=[_condition("one_open_idea", True)],
            extra={"horizon_days": config.s2_horizon_days, "primary": True},
        )

    if len(bars) < config.sma_slow + 1:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S2",
            version=config.s2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="insufficient_history",
            conditions=[_condition("enough_history", False, len(bars))],
            extra={"horizon_days": config.s2_horizon_days, "primary": True},
        )

    _, highs, lows, closes, volumes = _ohlcv(bars)
    sma50 = sma(closes, config.sma_slow)
    atr14 = atr(highs, lows, closes, config.atr_period)
    avg_vol = sma(volumes, config.volume_avg_sessions)
    close = closes[-1]
    yesterday_high = highs[-2]
    volume = volumes[-1]
    day_range = highs[-1] - lows[-1]
    conditions = [
        _condition("close_above_sma50", sma50 is not None and close > sma50, {"sma_50": sma50, "close": close}),
        _condition("close_above_yesterday_high", close > yesterday_high, {"yesterday_high": yesterday_high}),
        _condition(
            "volume_1_5x_avg20",
            avg_vol is not None and volume >= config.s2_volume_mult * avg_vol,
            {"volume": volume, "avg_volume_20": avg_vol},
        ),
        _condition(
            "range_not_exhausted",
            atr14 is not None and day_range <= config.s2_max_range_atr * atr14,
            {"range": day_range, "atr_14": atr14},
        ),
    ]
    indicators = {
        "sma_50": sma50,
        "atr_14": atr14,
        "avg_volume_20": avg_vol,
        "yesterday_high": yesterday_high,
        "breakout_close": close,
        "breakout_low": lows[-1],
        "horizon_days": config.s2_horizon_days,
        "primary": True,
    }
    if not all(item["passed"] for item in conditions):
        failed = next(item["name"] for item in conditions if not item["passed"])
        bearish = sma50 is not None and close < sma50
        reason = "bearish_avoid" if bearish and config.long_only else f"failed:{failed}"
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S2",
            version=config.s2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason=reason,
            conditions=conditions,
            extra=indicators,
        )

    planned_entry = close
    stop = lows[-1]
    levels = _risk_levels(planned_entry, stop, config.s2_target_r)
    rr_ok = levels is not None and levels["reward_to_risk"] >= config.rr_floor
    conditions.append(
        _condition("rr_floor", rr_ok, None if levels is None else {"reward_to_risk": levels["reward_to_risk"]})
    )
    if levels is None or not rr_ok:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="S2",
            version=config.s2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="stop_not_below_entry" if levels is None else "rr_below_floor",
            conditions=conditions,
            levels=levels,
            extra=indicators,
        )

    payload = _base_payload(
        symbol=symbol,
        instrument_key=instrument_key,
        strategy_id="S2",
        version=config.s2_version,
        session=session,
        bars=bars,
        decision=DECISION_BUY,
        reason="s2_prior_day_high_break",
        conditions=conditions,
        levels=levels,
        extra={
            **indicators,
            "chase_skip": f"next open more than {config.s2_chase_atr} ATR above breakout close",
            "invalidation_before_fill": "next open back below yesterday's high, or chase skip",
            "invalidation_after_fill": "close back below yesterday's high, stop, or day-5",
            "signal_expiry": "next session open",
            "paper_time_stop": f"day-{config.s2_horizon_days} close",
        },
    )
    payload["alert_eligible"] = True
    return payload


def evaluate_c2(
    bars: list[dict[str, Any]],
    *,
    symbol: str,
    instrument_key: str,
    session: str,
    open_idea: bool = False,
    config: StrategyConfig = STRATEGY_CONFIG,
) -> dict[str, Any]:
    extra_base = {
        "horizon_days": config.c2_horizon_days,
        "primary": False,
        "challenger": True,
        "silent": True,
    }
    if not config.c2_enabled:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="C2",
            version=config.c2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="c2_logging_disabled",
            conditions=[_condition("c2_enabled", False)],
            extra=extra_base,
        )
    if open_idea:
        payload = _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="C2",
            version=config.c2_version,
            session=session,
            bars=bars,
            decision=DECISION_HOLD,
            reason="open_paper_idea_still_valid",
            conditions=[_condition("one_open_idea", True)],
            extra=extra_base,
        )
        payload["alert_eligible"] = False
        return payload

    if len(bars) < config.sma_slow + 2:
        return _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="C2",
            version=config.c2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="insufficient_history",
            conditions=[_condition("enough_history", False, len(bars))],
            extra=extra_base,
        )

    _, highs, lows, closes, _volumes = _ohlcv(bars)
    sma50 = sma(closes, config.sma_slow)
    sma50_prev = sma_at(closes, config.sma_slow, len(closes) - 2)
    rsi_today = rsi(closes, config.rsi_period)
    rsi_prev = rsi(closes[:-1], config.rsi_period)
    close = closes[-1]
    falling = sma50 is not None and sma50_prev is not None and sma50 < sma50_prev
    strong_down = bool(falling and sma50 is not None and close < sma50)
    stretch = rsi_prev is not None and rsi_prev < config.c2_rsi_stretch
    turned_up = rsi_today is not None and rsi_prev is not None and rsi_today > rsi_prev
    stretch_low = min(lows[-2], lows[-1])
    conditions = [
        _condition("regime_not_strong_downtrend", not strong_down, {"sma_50": sma50, "sma_50_prev": sma50_prev}),
        _condition("prior_rsi_stretched", stretch, {"rsi_prev": rsi_prev}),
        _condition("rsi_turned_up", turned_up, {"rsi_14": rsi_today, "rsi_prev": rsi_prev}),
    ]
    extra = {
        **extra_base,
        "sma_50": sma50,
        "rsi_14": rsi_today,
        "rsi_prev": rsi_prev,
        "stretch_low": stretch_low,
        "confirmation": "rsi_turned_up",
    }
    if not all(item["passed"] for item in conditions):
        failed = next(item["name"] for item in conditions if not item["passed"])
        reason = "bearish_avoid" if strong_down and config.long_only else f"failed:{failed}"
        payload = _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="C2",
            version=config.c2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason=reason,
            conditions=conditions,
            extra=extra,
        )
        payload["alert_eligible"] = False
        return payload

    planned_entry = close
    stop = stretch_low
    levels = _risk_levels(planned_entry, stop, config.c2_target_r)
    rr_ok = levels is not None and levels["reward_to_risk"] + 1e-12 >= config.rr_floor
    conditions.append(
        _condition("rr_floor", rr_ok, None if levels is None else {"reward_to_risk": levels["reward_to_risk"]})
    )
    if levels is None or not rr_ok:
        payload = _base_payload(
            symbol=symbol,
            instrument_key=instrument_key,
            strategy_id="C2",
            version=config.c2_version,
            session=session,
            bars=bars,
            decision=DECISION_NO_TRADE,
            reason="stop_not_below_entry" if levels is None else "rr_below_floor",
            conditions=conditions,
            levels=levels,
            extra=extra,
        )
        payload["alert_eligible"] = False
        return payload

    payload = _base_payload(
        symbol=symbol,
        instrument_key=instrument_key,
        strategy_id="C2",
        version=config.c2_version,
        session=session,
        bars=bars,
        decision=DECISION_BUY,
        reason="c2_rsi_mean_reversion",
        conditions=conditions,
        levels=levels,
        extra={
            **extra,
            "invalidation_after_fill": "close makes a new stretch low, stop, or day-5",
            "signal_expiry": "next session open",
            "paper_time_stop": f"day-{config.c2_horizon_days} close",
        },
    )
    payload["alert_eligible"] = False
    payload["phone_alert"] = False
    payload["silent"] = True
    return payload


def baseline_for_primary(
    primary: dict[str, Any],
    *,
    config: StrategyConfig = STRATEGY_CONFIG,
) -> dict[str, Any]:
    horizon = int(primary.get("horizon_days") or 0)
    payload = {
        "symbol": primary["symbol"],
        "exchange": "NSE",
        "instrument_key": primary["instrument_key"],
        "side": "BUY",
        "decision": DECISION_BUY,
        "reason": "b0_naive_same_horizon_hold",
        "strategy_id": "B0",
        "strategy_version": config.b0_version,
        "parent_strategy_id": primary["strategy_id"],
        "parent_strategy_version": primary["strategy_version"],
        "timeframe": "1d",
        "session": primary["session"],
        "last_closed_price": primary.get("last_closed_price"),
        "planned_entry": primary.get("last_closed_price"),
        "horizon_days": horizon,
        "bar_close": primary.get("bar_close"),
        "data_timestamp": primary.get("data_timestamp"),
        "freshness": primary.get("freshness"),
        "freshness_label": "closed_bar",
        "source": primary.get("source"),
        "quality_note": "Baseline hold. Not a primary alert source.",
        "footer": "Paper research record. The app will not place an order.",
        "orders": "disabled",
        "alert_eligible": False,
        "phone_alert": False,
        "primary": False,
        "baseline": True,
        "challenger": False,
    }
    return payload


def apply_alert_cap(
    evaluations: list[dict[str, Any]],
    *,
    cap: int = STRATEGY_CONFIG.daily_alert_cap,
) -> list[dict[str, Any]]:
    eligible = [
        row
        for row in evaluations
        if row.get("alert_eligible") and row.get("decision") == DECISION_BUY and row.get("strategy_id") in {"S1", "S2"}
    ]
    ranked = sorted(
        eligible,
        key=lambda row: (-int(row.get("quality_score") or 0), str(row.get("symbol") or "")),
    )
    selected = {id(row) for row in ranked[:cap]}
    overflow = {id(row) for row in ranked[cap:]}
    for row in evaluations:
        row["phone_alert"] = False
        if id(row) in selected:
            row["cap_selected"] = True
            row["cap_overflow"] = False
        elif id(row) in overflow:
            row["cap_selected"] = False
            row["cap_overflow"] = True
            row["alert_eligible"] = False
        else:
            row.setdefault("cap_selected", False)
            row.setdefault("cap_overflow", False)
        if row.get("strategy_id") == "C2":
            row["alert_eligible"] = False
            row["phone_alert"] = False
            row["silent"] = True
    return evaluations
