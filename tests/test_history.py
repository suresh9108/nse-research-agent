from datetime import date

from nse_research_agent.config import load_settings
from nse_research_agent.history import FixtureCandleClient, download_history, mark_gaps, parse_vendor_candles
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.store import Store


FROM_DATE = date(2026, 9, 1)
TO_DATE = date(2026, 12, 15)


def test_history_download_covers_full_fixture_universe(store: Store) -> None:
    settings = load_settings()
    ingest_instruments(store, settings, live=False)
    client = FixtureCandleClient(settings.fixture_dir / "daily_history.json")
    result = download_history(
        store,
        settings,
        client,
        live=False,
        from_date=FROM_DATE,
        to_date=TO_DATE,
    )
    assert result["symbols"] == 48
    assert result["symbols"] > 5
    assert result["freshness"] == "delayed_rest"
    assert result["source"] == "upstox"
    assert result["interval"] == "1d"
    assert result["stored_bars"] > 48 * 50
    summary = store.history_summary()
    assert summary["symbols_with_history"] == 48
    assert summary["freshness"] == "delayed_rest"
    reliance = store.snapshot_members()[0]
    bars = store.candles_for(reliance["instrument_key"], "1d")
    assert bars
    assert bars[0]["source"] == "upstox"
    assert bars[0]["as_of"]
    assert bars[0]["interval"] == "1d"
    assert bars[0]["freshness"] == "delayed_rest"


def test_missing_and_invalid_bars_are_marked_not_invented(store: Store) -> None:
    settings = load_settings()
    ingest_instruments(store, settings, live=False)
    client = FixtureCandleClient(settings.fixture_dir / "daily_history.json")
    download_history(
        store, settings, client, live=False, from_date=FROM_DATE, to_date=TO_DATE
    )
    members = {row["trading_symbol"]: row["instrument_key"] for row in store.snapshot_members()}
    hindalco = store.candles_for(members["HINDALCO"], "1d")
    dates = {row["bar_start"] for row in hindalco}
    assert "2026-12-14" not in dates
    summary = store.history_summary()
    hindalco_fresh = next(row for row in summary["rows"] if row["instrument_key"] == members["HINDALCO"])
    assert hindalco_fresh["gap_count"] >= 1
    assert hindalco_fresh["complete"] == 0

    tata = store.candles_for(members["TATACONSUM"], "1d")
    tata_dates = {row["bar_start"] for row in tata}
    assert "2026-11-20" not in tata_dates


def test_parser_rejects_impossible_ohlc_without_filling() -> None:
    candles, rejected = parse_vendor_candles(
        "NSE_EQ|TEST",
        [["2026-12-15T00:00:00+05:30", 10, 9, 11, 10, 100, 0]],
        "2026-12-15T18:00:00+05:30",
    )
    assert candles == []
    assert rejected[0]["reason"] == "high_below_low"
    gaps = mark_gaps(
        "NSE_EQ|TEST",
        candles,
        rejected,
        date(2026, 12, 15),
        date(2026, 12, 15),
        "2026-12-15T18:00:00+05:30",
    )
    assert gaps[0]["missing_date"] == "2026-12-15"
