from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from nse_research_agent.cli import main
from nse_research_agent.config import load_settings
from nse_research_agent.drill import run_stale_feed_drill
from nse_research_agent.export import export_ledger
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.notify import dispatch_primary_alerts
from nse_research_agent.session import replay_window, run_session, walk_window
from nse_research_agent.store import Store
from nse_research_agent.versions import frozen_versions


SESSION = date(2026, 12, 15)
SIGNAL_DAY = date(2026, 11, 25)
FROM_DATE = date(2026, 9, 1)


def _bootstrap(store: Store) -> None:
    settings = load_settings()
    ingest_instruments(store, settings, live=False)
    download_history(
        store,
        settings,
        FixtureCandleClient(settings.fixture_dir / "daily_history.json"),
        live=False,
        from_date=FROM_DATE,
        to_date=SESSION,
    )


def _complete_live(store: Store, session: date) -> None:
    store.upsert_live_session(
        {
            "session_date": session.isoformat(),
            "status": "complete",
            "feed_mode": "simulated",
            "subscribe_mode": "ltpc",
            "subscribed_count": 41,
            "reconnects": 0,
            "stale_symbol_count": 0,
            "host_sleep": False,
            "started_at": f"{session.isoformat()}T09:15:00+05:30",
            "finished_at": f"{session.isoformat()}T15:30:00+05:30",
            "last_tick_at": f"{session.isoformat()}T15:29:00+05:30",
            "last_heartbeat_at": f"{session.isoformat()}T15:29:00+05:30",
            "incomplete_reasons": [],
            "detail": {},
        }
    )


def test_replay_flags_tampered_card_price(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    walk_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    run = store.strategy_run_for_session(SIGNAL_DAY.isoformat())
    assert run is not None
    target = next(
        row
        for row in run["evaluations"]
        if row["strategy_id"] == "S1" and (row.get("payload") or {}).get("last_closed_price") is not None
    )
    payload = dict(target["payload"])
    payload["last_closed_price"] = float(payload["last_closed_price"]) + 12.5
    with store.session() as conn:
        conn.execute(
            "UPDATE evaluations SET payload = ? WHERE evaluation_id = ?",
            (json.dumps(payload, sort_keys=True), target["evaluation_id"]),
        )
    result = replay_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    assert result["diff_empty"] is False
    assert result["price_mismatches"]
    assert result["ledger_rewritten"] is False


def test_replay_flags_unexplained_alert(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    walk_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    store.insert_notification(
        {
            "as_of_session": SIGNAL_DAY.isoformat(),
            "evaluation_id": None,
            "symbol": "NOTASTOCK",
            "strategy_id": "S1",
            "dedupe_key": "fake",
            "channel": "local_log",
            "status": "logged",
            "reason": "local_notification_log",
            "payload": {"symbol": "NOTASTOCK"},
            "created_at": "2026-11-25T16:00:00+05:30",
        }
    )
    result = replay_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    assert result["diff_empty"] is False
    assert any(item.get("reason") == "alert_without_primary_buy" for item in result["alert_diffs"])


def test_replay_keeps_losers_and_matches_alerts(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    walk_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    _complete_live(store, SIGNAL_DAY)
    dispatch_primary_alerts(store, settings, as_of=SIGNAL_DAY)
    result = replay_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    assert result["diff_empty"] is True, result
    assert result["losers"]["loser_count"] >= 1
    assert any(item["symbol"] == "CIPLA" and item["outcome"] == "HIT_SL" for item in result["losers"]["losers"])
    assert result["alert_diffs"] == []


def test_export_includes_losers_and_hides_secrets(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    walk_window(store, settings, start=SIGNAL_DAY, through=SESSION)
    result = export_ledger(store, settings)
    ledger = json.loads(Path(result["ledger_json"]).read_text(encoding="utf-8"))
    ideas_csv = Path(result["paper_ideas_csv"]).read_text(encoding="utf-8")
    assert result["orders"] == "disabled"
    assert result["loser_count"] >= 1
    assert "HIT_SL" in ideas_csv
    assert "EXPIRED" in ideas_csv
    blob = json.dumps(ledger)
    assert "secret_hash" not in blob
    assert "pairing_code" not in blob
    assert "UPSTOX_ACCESS_TOKEN" not in blob
    assert "private_key" not in blob
    assert ledger["paper_clock_started"] is False
    assert Path(result["evaluations_csv"]).is_file()


def test_stale_feed_drill_mutes_alerts(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_session(store, settings, as_of=SIGNAL_DAY)
    result = run_stale_feed_drill(store, settings, as_of=SIGNAL_DAY)
    assert result["passed"] is True, result["checks"]
    assert result["live_upstox_tested"] is False
    assert result["dispatch"]["alerts_sent"] == 0
    assert result["orders"] == "disabled"
    assert Path(result["drill_path"]).is_file()


def test_frozen_versions_and_cli(data_dir: Path, capsys) -> None:
    versions = frozen_versions()
    assert versions["strategies"]["s1_version"] == "S1@1.0.0"
    assert versions["c1"]["status"] == "deferred"
    assert versions["c2"]["phone_alert"] is False
    assert versions["paper_clock_started"] is False
    assert versions["costs"]["version"] == "COST@1.0.0"
    assert main(["versions"]) == 0
    out = capsys.readouterr()
    assert "C1" in out.out or "deferred" in out.out
    assert "UPSTOX_ACCESS_TOKEN" not in out.out


def test_hardening_cli_needs_no_token(data_dir: Path, capsys) -> None:
    assert main(["offline-bootstrap"]) == 0
    capsys.readouterr()
    assert main(["record-window", "--from", "2026-11-25", "--through", "2026-12-15"]) == 0
    capsys.readouterr()
    assert main(["replay-session", "--from", "2026-11-25", "--through", "2026-12-15"]) == 0
    replay_out = capsys.readouterr()
    assert '"diff_empty": true' in replay_out.out
    export_code = main(["export-ledger"])
    export_out = capsys.readouterr()
    assert export_code == 0
    assert '"orders": "disabled"' in export_out.out
    assert "HIT_SL" in Path(json.loads(export_out.out)["paper_ideas_csv"]).read_text(encoding="utf-8")
    drill_code = main(["stale-feed-drill", "--as-of", "2026-11-25"])
    drill_out = capsys.readouterr()
    assert drill_code == 0
    assert '"passed": true' in drill_out.out
    assert '"live_upstox_tested": false' in drill_out.out
    assert "UPSTOX_ACCESS_TOKEN" not in drill_out.out
