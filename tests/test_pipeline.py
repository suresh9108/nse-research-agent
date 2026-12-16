from __future__ import annotations

from datetime import date
from pathlib import Path

from nse_research_agent.config import load_settings
from nse_research_agent.filters import (
    BROKEN_FILTER_VERSION,
    LIQUIDITY_FILTER_VERSION,
    SCREEN_VERSION,
)
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.indicators import rsi, sma
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.pipeline import (
    STAGE_BROKEN,
    STAGE_ILLIQUID,
    STAGE_PASSER,
    STAGE_SCREEN_FAIL,
    run_pipeline,
)
from nse_research_agent.store import Store


FROM_DATE = date(2026, 9, 1)
TO_DATE = date(2026, 12, 15)


def _bootstrap(store: Store) -> None:
    settings = load_settings()
    ingest_instruments(store, settings, live=False)
    download_history(
        store,
        settings,
        FixtureCandleClient(settings.fixture_dir / "daily_history.json"),
        live=False,
        from_date=FROM_DATE,
        to_date=TO_DATE,
    )


def _by_symbol(result_store: Store) -> dict[str, dict]:
    pipeline = result_store.latest_pipeline()
    assert pipeline is not None
    return {row["trading_symbol"]: row for row in pipeline["outcomes"]}


def test_offline_funnel_counts_and_drop_reasons(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    result = run_pipeline(store, settings, as_of=TO_DATE)

    counts = result["counts"]
    assert counts["cash_loaded"] == 48
    assert counts["cash_loaded"] != 50
    assert counts["broken_dropped"] == 2
    assert counts["illiquid_dropped"] == 4
    assert counts["survivors"] == 42
    assert counts["screen_fail"] == 1
    assert counts["screen_passers"] == 41
    assert counts["survivors"] == counts["cash_loaded"] - counts["broken_dropped"] - counts["illiquid_dropped"]
    assert counts["full_evaluations"] == 0
    assert counts["alerts_pushed"] == 0
    assert result["versions"]["broken"] == BROKEN_FILTER_VERSION
    assert result["versions"]["liquidity"] == LIQUIDITY_FILTER_VERSION
    assert result["versions"]["screen"] == SCREEN_VERSION
    assert result["orders"] == "disabled"

    outcomes = _by_symbol(store)
    assert outcomes["HINDALCO"]["stage"] == STAGE_BROKEN
    assert outcomes["HINDALCO"]["reason"] == "feed_gap"
    assert outcomes["TATACONSUM"]["stage"] == STAGE_BROKEN
    assert outcomes["TATACONSUM"]["reason"] == "feed_gap"
    assert outcomes["BAJAJ-AUTO"]["stage"] == STAGE_ILLIQUID
    assert outcomes["BAJAJ-AUTO"]["reason"] == "close_below_min"
    assert outcomes["M&M"]["stage"] == STAGE_ILLIQUID
    assert outcomes["M&M"]["reason"] == "median_turnover_below_min"
    assert outcomes["INDUSINDBK"]["stage"] == STAGE_ILLIQUID
    assert outcomes["INDUSINDBK"]["reason"] == "too_few_volume_sessions"
    assert outcomes["SBILIFE"]["stage"] == STAGE_ILLIQUID
    assert outcomes["SBILIFE"]["reason"] == "recent_zero_volume"
    assert outcomes["BRITANNIA"]["stage"] == STAGE_SCREEN_FAIL
    assert outcomes["BRITANNIA"]["reason"] == "SCREEN_FAIL:no_setup_shape"
    assert outcomes["RELIANCE"]["stage"] == STAGE_PASSER
    assert "s1_shaped" in outcomes["RELIANCE"]["reason"]
    assert outcomes["DIVISLAB"]["stage"] == STAGE_PASSER
    assert "s2_shaped" in outcomes["DIVISLAB"]["reason"]
    assert "s1_shaped" not in outcomes["DIVISLAB"]["reason"]
    assert outcomes["CIPLA"]["stage"] == STAGE_PASSER
    assert "c2_shaped" in outcomes["CIPLA"]["reason"]
    assert outcomes["HDFCLIFE"]["stage"] == STAGE_PASSER
    assert "c2_shaped" in outcomes["HDFCLIFE"]["reason"]

    sample = result["reject_sample"]
    assert sample["broken"]
    assert sample["illiquid"]
    assert sample["screen_fail"][0]["trading_symbol"] == "BRITANNIA"

    path = Path(result["point_in_time_path"])
    assert path.is_file()
    payload = path.read_text(encoding="utf-8")
    assert "LIQUIDITY@1.0.0" in payload
    assert "SCREEN@1.0.0" in payload
    latest = store.latest_pipeline()
    assert latest is not None
    assert latest["as_of_session"] == "2026-12-15"
    assert latest["passer_count"] == 41
    assert "RELIANCE" in latest["passers"]
    assert "BRITANNIA" not in latest["passers"]
    assert "BRITANNIA" in latest["survivors"]


def test_screen_stays_looser_than_full_s1(store: Store) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_pipeline(store, settings, as_of=TO_DATE)
    members = {row["trading_symbol"]: row["instrument_key"] for row in store.snapshot_members()}
    bars = store.candles_for(members["RELIANCE"], "1d")
    volumes = [row["volume"] for row in bars]
    avg_volume = sma(volumes, 20)
    # Rising fixture volume is only slightly above its own 20-day average, and the
    # screen does not require the S1 pullback or volume confirmation.
    assert bars[-1]["close"] > sma([row["close"] for row in bars], 50)
    assert avg_volume is not None
    outcomes = _by_symbol(store)
    assert outcomes["RELIANCE"]["stage"] == STAGE_PASSER


def test_open_paper_idea_forces_a_screen_fail_to_pass(store: Store) -> None:
    settings = load_settings()
    _bootstrap(store)
    result = run_pipeline(store, settings, as_of=TO_DATE, open_paper_symbols=["BRITANNIA"])
    outcomes = _by_symbol(store)
    assert outcomes["BRITANNIA"]["stage"] == STAGE_PASSER
    assert "open_paper_idea" in outcomes["BRITANNIA"]["reason"]
    assert result["counts"]["screen_passers"] == 42
    assert result["counts"]["screen_fail"] == 0


def test_untrusted_corporate_action_is_broken(store: Store) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_pipeline(store, settings, as_of=TO_DATE, untrusted_corporate_actions=["RELIANCE"])
    outcomes = _by_symbol(store)
    assert outcomes["RELIANCE"]["stage"] == STAGE_BROKEN
    assert "untrusted_corporate_action" in outcomes["RELIANCE"]["reasons"]


def test_c2_screen_can_be_disabled(store: Store) -> None:
    from dataclasses import replace

    from nse_research_agent.filters import SCREEN_CONFIG

    settings = load_settings()
    _bootstrap(store)
    run_pipeline(
        store,
        settings,
        as_of=TO_DATE,
        screen_rules=replace(SCREEN_CONFIG, c2_enabled=False),
    )
    outcomes = _by_symbol(store)
    assert outcomes["CIPLA"]["stage"] == STAGE_SCREEN_FAIL
    assert outcomes["HDFCLIFE"]["stage"] == STAGE_SCREEN_FAIL


def test_rsi_and_sma_helpers() -> None:
    closes = [float(i) for i in range(1, 40)]
    assert sma(closes, 20) == sum(closes[-20:]) / 20
    value = rsi(closes, 14)
    assert value is not None
    assert value > 70
