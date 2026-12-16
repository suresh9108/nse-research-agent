from __future__ import annotations

from nse_research_agent.costs import COST_MODEL, buy_fill, round_trip_pnl, sell_fill
from nse_research_agent.paper import (
    OUTCOME_EXPIRED,
    OUTCOME_HIT_SL,
    OUTCOME_HIT_T1,
    OUTCOME_INVALIDATED,
    advance_idea,
    new_idea_from_signal,
)
from nse_research_agent.strategies import (
    DECISION_BUY,
    DECISION_HOLD,
    DECISION_NO_TRADE,
    apply_alert_cap,
    baseline_for_primary,
    evaluate_c2,
    evaluate_s1,
    evaluate_s2,
)


def _bar(day: int, open_: float, high: float, low: float, close: float, volume: float) -> dict:
    return {
        "bar_start": f"2026-10-{day:02d}",
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "source": "fixture",
        "as_of": "2026-12-15T18:00:00+05:30",
        "freshness": "delayed_rest",
        "interval": "1d",
    }


def _rising_history(n: int = 55, start: float = 100.0, step: float = 0.4, volume: float = 100_000) -> list[dict]:
    bars = []
    price = start
    for index in range(n):
        close = price + step
        bars.append(_bar((index % 28) + 1, price, close + 0.3, price - 0.3, close, volume + index))
        price = close
        bars[-1]["bar_start"] = f"2026-{(index // 28) + 8:02d}-{(index % 28) + 1:02d}"
    return bars


def test_s1_fires_on_pullback_resume() -> None:
    bars = _rising_history(54)
    last_close = bars[-1]["close"]
    # Tag the 20-day with a shallow dip, then resume above it with volume.
    dip_close = last_close - 0.3
    bars.append(_bar(1, last_close, last_close + 0.1, last_close - 3.8, dip_close, 100_200))
    resume_close = last_close + 0.5
    bars.append(_bar(2, dip_close, resume_close + 0.2, dip_close - 0.1, resume_close, 180_000))
    # Relabel unique dates
    for index, bar in enumerate(bars):
        bar["bar_start"] = f"2026-09-{(index % 28) + 1:02d}" if index < 28 else f"2026-10-{(index % 28) + 1:02d}"
        if index >= 56:
            bar["bar_start"] = f"2026-11-{(index - 55):02d}"
    result = evaluate_s1(bars, symbol="TEST", instrument_key="NSE_EQ|TEST", session="2026-11-02")
    assert result["decision"] == DECISION_BUY, result["reason"]
    assert result["strategy_version"] == "S1@1.0.0"
    assert result["stop"] < result["planned_entry"]
    assert result["t1"] > result["planned_entry"]
    assert result["reward_to_risk"] >= 1.5
    assert result["alert_eligible"] is True
    assert result["orders"] == "disabled"
    assert "will not place an order" in result["footer"]


def test_s1_no_trade_without_pullback() -> None:
    bars = _rising_history(60)
    result = evaluate_s1(bars, symbol="TEST", instrument_key="NSE_EQ|TEST", session="2026-11-04")
    assert result["decision"] == DECISION_NO_TRADE
    assert result["reason"].startswith("failed:") or result["reason"] == "bearish_avoid"


def test_s1_hold_when_idea_open() -> None:
    bars = _rising_history(60)
    result = evaluate_s1(
        bars, symbol="TEST", instrument_key="NSE_EQ|TEST", session="2026-11-04", open_idea=True
    )
    assert result["decision"] == DECISION_HOLD


def test_s2_fires_on_close_above_prior_high_with_volume() -> None:
    bars = _rising_history(55, volume=100_000)
    prior_high = bars[-1]["high"]
    close = prior_high + 1.0
    bars.append(
        {
            **_bar(20, prior_high - 0.2, close + 0.2, prior_high - 0.4, close, 250_000),
            "bar_start": "2026-11-20",
        }
    )
    result = evaluate_s2(bars, symbol="BRK", instrument_key="NSE_EQ|BRK", session="2026-11-20")
    assert result["decision"] == DECISION_BUY, result
    assert result["strategy_version"] == "S2@1.0.0"
    assert result["yesterday_high"] == prior_high
    assert result["stop"] == bars[-1]["low"]
    assert result["alert_eligible"] is True


def test_s2_requires_close_not_wick() -> None:
    bars = _rising_history(55, volume=100_000)
    prior_high = bars[-1]["high"]
    bars.append(
        {
            **_bar(20, prior_high - 0.2, prior_high + 1.5, prior_high - 0.5, prior_high - 0.1, 250_000),
            "bar_start": "2026-11-20",
        }
    )
    result = evaluate_s2(bars, symbol="BRK", instrument_key="NSE_EQ|BRK", session="2026-11-20")
    assert result["decision"] == DECISION_NO_TRADE
    assert result["reason"] == "failed:close_above_yesterday_high"


def test_c2_is_silent_challenger() -> None:
    bars = _rising_history(70, start=80.0, step=0.5, volume=120_000)
    price = bars[-1]["close"]
    # Stretch RSI below 30 while the close stays above a still-rising 50-day.
    for drop in range(10):
        nxt = price - 1.15
        bars.append(
            {
                **_bar(1, price, price + 0.1, nxt - 0.15, nxt, 120_000),
                "bar_start": f"2026-11-{drop + 1:02d}",
            }
        )
        price = nxt
    bounce = price + 0.8
    bars.append(
        {
            **_bar(12, price, bounce + 0.15, price - 0.1, bounce, 120_000),
            "bar_start": "2026-11-12",
        }
    )
    result = evaluate_c2(bars, symbol="C2N", instrument_key="NSE_EQ|C2N", session="2026-11-12")
    assert result["strategy_id"] == "C2"
    assert result["decision"] == DECISION_BUY, result["reason"]
    assert result["reason"] == "c2_rsi_mean_reversion"
    assert result["alert_eligible"] is False
    assert result["phone_alert"] is False
    assert result["silent"] is True


def test_b0_records_naive_hold_for_primary() -> None:
    bars = _rising_history(55, volume=100_000)
    prior_high = bars[-1]["high"]
    close = prior_high + 1.0
    bars.append({**_bar(20, prior_high - 0.2, close + 0.2, prior_high - 0.4, close, 250_000), "bar_start": "2026-11-20"})
    primary = evaluate_s2(bars, symbol="BRK", instrument_key="NSE_EQ|BRK", session="2026-11-20")
    assert primary["decision"] == DECISION_BUY
    baseline = baseline_for_primary(primary)
    assert baseline["strategy_id"] == "B0"
    assert baseline["parent_strategy_id"] == "S2"
    assert baseline["horizon_days"] == 5
    assert baseline["alert_eligible"] is False


def test_alert_cap_keeps_challengers_silent() -> None:
    rows = []
    for index in range(7):
        rows.append(
            {
                "symbol": f"N{index}",
                "strategy_id": "S1",
                "decision": DECISION_BUY,
                "alert_eligible": True,
                "quality_score": 10 - index,
            }
        )
    rows.append(
        {
            "symbol": "C2N",
            "strategy_id": "C2",
            "decision": DECISION_BUY,
            "alert_eligible": False,
            "quality_score": 99,
        }
    )
    capped = apply_alert_cap(rows, cap=5)
    selected = [row for row in capped if row.get("cap_selected")]
    overflow = [row for row in capped if row.get("cap_overflow")]
    assert len(selected) == 5
    assert len(overflow) == 2
    c2 = next(row for row in capped if row["strategy_id"] == "C2")
    assert c2["alert_eligible"] is False
    assert c2["phone_alert"] is False


def test_paper_same_bar_stop_and_target_assumes_stop() -> None:
    payload = {
        "symbol": "BRK",
        "instrument_key": "NSE_EQ|BRK",
        "strategy_id": "S2",
        "strategy_version": "S2@1.0.0",
        "session": "2026-11-20",
        "planned_entry": 100.0,
        "last_closed_price": 100.0,
        "stop": 97.0,
        "t1": 106.0,
        "horizon_days": 5,
        "yesterday_high": 99.0,
        "breakout_close": 100.0,
        "atr_14": 2.0,
    }
    idea = new_idea_from_signal(payload)
    fill_bar = {
        "bar_start": idea["fill_session"],
        "open": 100.2,
        "high": 107.0,
        "low": 96.5,
        "close": 101.0,
        "volume": 1,
    }
    idea = advance_idea(idea, [fill_bar], session=idea["fill_session"])
    assert idea["status"] == "CLOSED"
    assert idea["outcome"] == OUTCOME_HIT_SL
    assert idea["outcome_reason"] == "same_bar_stop_first"
    assert idea["fill_price"] == buy_fill(100.2)
    assert idea["pnl_after_costs"] < 0


def test_paper_gap_through_stop_fills_at_open() -> None:
    payload = {
        "symbol": "BRK",
        "instrument_key": "NSE_EQ|BRK",
        "strategy_id": "S2",
        "strategy_version": "S2@1.0.0",
        "session": "2026-11-20",
        "planned_entry": 100.0,
        "last_closed_price": 100.0,
        "stop": 97.0,
        "t1": 106.0,
        "horizon_days": 5,
        "yesterday_high": 99.0,
        "breakout_close": 100.0,
        "atr_14": 2.0,
    }
    idea = new_idea_from_signal(payload)
    fill_session = idea["fill_session"]
    fill_bar = {"bar_start": fill_session, "open": 100.1, "high": 101.0, "low": 99.5, "close": 100.4, "volume": 1}
    idea = advance_idea(idea, [fill_bar], session=fill_session)
    assert idea["status"] == "OPEN"
    from nse_research_agent.calendar import next_session
    from datetime import date

    nxt = next_session(date.fromisoformat(fill_session)).isoformat()
    gap_bar = {"bar_start": nxt, "open": 95.0, "high": 96.0, "low": 94.0, "close": 95.5, "volume": 1}
    idea = advance_idea(idea, [fill_bar, gap_bar], session=nxt)
    assert idea["outcome"] == OUTCOME_HIT_SL
    assert idea["outcome_reason"] == "gap_through_stop"
    assert idea["exit_price"] == sell_fill(95.0)


def test_s2_chase_skip_is_expired_unfilled() -> None:
    payload = {
        "symbol": "BRK",
        "instrument_key": "NSE_EQ|BRK",
        "strategy_id": "S2",
        "strategy_version": "S2@1.0.0",
        "session": "2026-11-20",
        "planned_entry": 100.0,
        "last_closed_price": 100.0,
        "stop": 97.0,
        "t1": 106.0,
        "horizon_days": 5,
        "yesterday_high": 99.0,
        "breakout_close": 100.0,
        "atr_14": 2.0,
    }
    idea = new_idea_from_signal(payload)
    fill_bar = {
        "bar_start": idea["fill_session"],
        "open": 101.2,  # more than 0.5 * ATR(2) = 1.0 above 100
        "high": 102.0,
        "low": 100.8,
        "close": 101.5,
        "volume": 1,
    }
    idea = advance_idea(idea, [fill_bar], session=idea["fill_session"])
    assert idea["outcome"] == OUTCOME_EXPIRED
    assert idea["outcome_reason"] == "unfilled_chase_skip"
    assert idea["fill_price"] is None


def test_costs_and_target_hit() -> None:
    payload = {
        "symbol": "BRK",
        "instrument_key": "NSE_EQ|BRK",
        "strategy_id": "S2",
        "strategy_version": "S2@1.0.0",
        "session": "2026-11-20",
        "planned_entry": 100.0,
        "last_closed_price": 100.0,
        "stop": 97.0,
        "t1": 106.0,
        "horizon_days": 5,
        "yesterday_high": 99.0,
        "breakout_close": 100.0,
        "atr_14": 2.0,
    }
    idea = new_idea_from_signal(payload)
    fill_bar = {
        "bar_start": idea["fill_session"],
        "open": 100.0,
        "high": 106.5,
        "low": 99.8,
        "close": 106.2,
        "volume": 1,
    }
    idea = advance_idea(idea, [fill_bar], session=idea["fill_session"])
    assert idea["outcome"] == OUTCOME_HIT_T1
    entry = buy_fill(100.0)
    exit_fill = sell_fill(106.0)
    qty = COST_MODEL.notional / entry
    expected = round_trip_pnl(qty, entry, exit_fill)["pnl_after_costs"]
    assert abs(idea["pnl_after_costs"] - expected) < 1e-9
    assert idea["r_multiple"] is not None


def test_s1_gap_above_t1_invalid_before_fill() -> None:
    payload = {
        "symbol": "TRD",
        "instrument_key": "NSE_EQ|TRD",
        "strategy_id": "S1",
        "strategy_version": "S1@1.0.0",
        "session": "2026-11-20",
        "planned_entry": 100.0,
        "last_closed_price": 100.0,
        "stop": 96.0,
        "t1": 108.0,
        "horizon_days": 10,
        "atr_14": 2.0,
        "pullback_low": 96.0,
    }
    idea = new_idea_from_signal(payload)
    fill_bar = {
        "bar_start": idea["fill_session"],
        "open": 109.0,
        "high": 110.0,
        "low": 108.5,
        "close": 109.5,
        "volume": 1,
    }
    idea = advance_idea(idea, [fill_bar], session=idea["fill_session"])
    assert idea["outcome"] == OUTCOME_INVALIDATED
    assert idea["outcome_reason"] == "gap_above_t1_before_fill"
