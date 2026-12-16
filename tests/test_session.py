from __future__ import annotations

from datetime import date
from pathlib import Path

from nse_research_agent.cli import main
from nse_research_agent.config import load_settings
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.session import replay_window, run_session, walk_window
from nse_research_agent.store import Store


FROM_DATE = date(2026, 9, 1)
TO_DATE = date(2026, 12, 15)
REPLAY_START = date(2026, 11, 25)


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


def test_session_logs_every_passer_including_no_trade(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    result = run_session(store, settings, as_of=TO_DATE)
    counts = result["counts"]
    assert counts["screen_passers"] == 41
    assert counts["full_evaluations"] == 41 * 3
    assert counts["no_trade"] >= 1
    assert counts["alerts_pushed"] == 0
    assert counts["phone_alerts"] == 0
    assert result["orders"] == "disabled"
    assert result["phone_alerts"] == "deferred"

    run = store.latest_strategy_run()
    assert run is not None
    evaluations = run["evaluations"]
    symbols_logged = {row["trading_symbol"] for row in evaluations}
    assert "BRITANNIA" in symbols_logged
    assert "HINDALCO" in symbols_logged
    britannia = [row for row in evaluations if row["trading_symbol"] == "BRITANNIA"]
    assert any(row["decision"] == "SCREEN_FAIL" for row in britannia)
    reliance = [row for row in evaluations if row["trading_symbol"] == "RELIANCE"]
    strategies = {row["strategy_id"] for row in reliance}
    assert {"S1", "S2", "C2"} <= strategies
    assert any(row["decision"] == "NO_TRADE" for row in reliance)
    c2_rows = [row for row in evaluations if row["strategy_id"] == "C2"]
    assert c2_rows
    assert all(row["phone_alert"] is False for row in c2_rows)
    assert all(row["alert_eligible"] is False for row in c2_rows)
    assert all(row["phone_alert"] is False for row in evaluations)
    path = Path(result["ledger_path"])
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "NO_TRADE" in text
    assert "S1@1.0.0" in text
    assert "COST@1.0.0" in text


def test_replay_fixture_window_diff_is_empty(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    walk_window(store, settings, start=REPLAY_START, through=TO_DATE)
    runs_before = store.strategy_run_count()
    result = replay_window(store, settings, start=REPLAY_START, through=TO_DATE)
    assert store.strategy_run_count() == runs_before
    assert result["ledger_rewritten"] is False
    assert result["price_mismatches"] == []
    assert result["alert_diffs"] == []
    assert result["losers"]["losers_remain_visible"] is True
    assert result["diff_empty"] is True, result["diff"][:10]
    assert result["stored_evaluations"] == result["replay_evaluations"]
    assert result["alerts_pushed"] == 0
    assert result["orders"] == "disabled"
    ideas = store.paper_ideas()
    # Losers or expiries, if present, stay in the ledger.
    closed = [idea for idea in ideas if idea["status"] == "CLOSED"]
    for idea in closed:
        assert idea["outcome"] in {"HIT_T1", "HIT_SL", "INVALIDATED", "EXPIRED", "UNSCORED_DATA"}
    assert any(
        idea["trading_symbol"] == "CIPLA" and idea["strategy_id"] == "S1" and idea["outcome"] == "HIT_SL"
        for idea in ideas
    )
    assert any(idea["strategy_id"] == "B0" for idea in ideas)
    c2_buys = [
        row
        for row in store.latest_strategy_run()["evaluations"]
        if row["strategy_id"] == "C2" and row["decision"] == "BUY"
    ]
    assert all(row["phone_alert"] is False for row in c2_buys)


def test_cli_session_and_replay_need_no_token(data_dir: Path, capsys) -> None:
    assert main(["offline-bootstrap"]) == 0
    capsys.readouterr()
    session_code = main(["run-session", "--as-of", "2026-12-15"])
    session_out = capsys.readouterr()
    assert session_code == 0
    assert '"alerts_pushed": 0' in session_out.out
    assert '"orders": "disabled"' in session_out.out
    missing = main(["replay-session", "--from", "2026-12-14", "--through", "2026-12-15"])
    missing_out = capsys.readouterr()
    assert missing == 1
    assert "Missing:" in missing_out.err
    assert main(["record-window", "--from", "2026-12-14", "--through", "2026-12-15"]) == 0
    capsys.readouterr()
    replay_code = main(["replay-session", "--from", "2026-12-14", "--through", "2026-12-15"])
    replay_out = capsys.readouterr()
    assert replay_code == 0
    assert '"diff_empty": true' in replay_out.out
    assert '"ledger_rewritten": false' in replay_out.out
    assert "UPSTOX_ACCESS_TOKEN" not in replay_out.out
