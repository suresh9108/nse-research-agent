from nse_research_agent.config import load_settings
from nse_research_agent.instruments import classify_records, ingest_instruments, load_instrument_records
from nse_research_agent.store import Store


def test_fixture_keeps_eq_cash_and_records_drops(store: Store) -> None:
    settings = load_settings()
    result = ingest_instruments(store, settings, live=False)
    assert result["kept_count"] == 48
    assert result["raw_count"] == 57
    assert result["dropped_count"] == 9
    assert result["drop_counts"]["not_eq_series"] == 2
    assert result["drop_counts"]["not_nse_cash_equity"] == 2
    assert result["drop_counts"]["not_nse_exchange"] == 1
    assert result["drop_counts"]["missing_instrument_key"] == 1
    assert result["drop_counts"]["missing_trading_symbol"] == 1
    assert result["drop_counts"]["duplicate_instrument_key"] == 2
    snapshot = store.latest_snapshot()
    assert snapshot is not None
    assert snapshot["snapshot_date"]
    assert snapshot["source"] == "upstox"
    assert snapshot["kept_count"] == 48
    assert "RELIANCE" in snapshot["symbols"]
    assert "Nifty 50" not in snapshot["symbols"]
    assert snapshot["source_file_time"] == "2026-12-15T06:00:00+05:30"


def test_classifier_does_not_silently_clip_to_fifty() -> None:
    settings = load_settings()
    records = load_instrument_records(settings.fixture_dir / "nse_instruments.json")
    kept, drops = classify_records(records)
    assert len(kept) == 48
    assert len(kept) > 5
    assert drops
