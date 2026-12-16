from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from nse_research_agent.cli import main
from nse_research_agent.config import load_settings
from nse_research_agent.fcm import FcmError, load_fcm_credentials
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.monitor import last_closes, run_monitor, subscribe_universe, synthetic_session_events
from nse_research_agent.feed import SimulatedFeed
from nse_research_agent.notify import dispatch_primary_alerts, payload_complete
from nse_research_agent.pairing import complete_pairing, start_pairing
from nse_research_agent.pipeline import run_pipeline
from nse_research_agent.scorecard import run_after_close
from nse_research_agent.session import run_session
from nse_research_agent.store import Store


SESSION = date(2026, 12, 15)
SIGNAL_DAY = date(2026, 11, 25)


def _bootstrap(store: Store) -> None:
    settings = load_settings()
    ingest_instruments(store, settings, live=False)
    download_history(
        store,
        settings,
        FixtureCandleClient(settings.fixture_dir / "daily_history.json"),
        live=False,
        from_date=date(2026, 9, 1),
        to_date=SESSION,
    )
    run_pipeline(store, settings, as_of=SESSION)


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


def test_primary_alerts_log_locally_without_fcm(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_session(store, settings, as_of=SIGNAL_DAY)
    _complete_live(store, SIGNAL_DAY)
    result = dispatch_primary_alerts(store, settings, as_of=SIGNAL_DAY)
    assert result["fcm_configured"] is False
    assert result["channel"] == "local_log"
    assert result["orders"] == "disabled"
    notes = store.notifications_for(SIGNAL_DAY.isoformat())
    sent = [row for row in notes if row["status"] == "logged"]
    assert result["alerts_sent"] >= 1
    assert result["alerts_sent"] == len(sent)
    assert all(row["strategy_id"] in {"S1", "S2"} for row in sent)
    assert all(row["channel"] == "local_log" for row in sent)
    card = sent[0]["payload"]
    assert payload_complete(card)
    assert card["side"] == "BUY"
    assert "will not place an order" in card["footer"].lower()
    log_path = settings.data_dir / "notifications" / f"notifications-{SIGNAL_DAY.isoformat()}.jsonl"
    assert log_path.is_file()
    text = log_path.read_text(encoding="utf-8")
    assert "No order" in text or "will not place an order" in text
    c2 = [
        row
        for row in store.strategy_run_for_session(SIGNAL_DAY.isoformat())["evaluations"]
        if row["strategy_id"] == "C2"
    ]
    assert all(row["phone_alert"] is False for row in c2)


def test_duplicate_dispatch_is_suppressed(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_session(store, settings, as_of=SIGNAL_DAY)
    _complete_live(store, SIGNAL_DAY)
    first = dispatch_primary_alerts(store, settings, as_of=SIGNAL_DAY)
    second = dispatch_primary_alerts(store, settings, as_of=SIGNAL_DAY)
    assert first["alerts_sent"] >= 1
    assert second["alerts_sent"] == 0
    assert second["duplicates_blocked"] == first["alerts_sent"]


def test_stale_or_incomplete_feed_mutes_alerts(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    run_session(store, settings, as_of=SIGNAL_DAY)
    store.upsert_live_session(
        {
            "session_date": SIGNAL_DAY.isoformat(),
            "status": "incomplete",
            "feed_mode": "simulated",
            "subscribe_mode": "ltpc",
            "subscribed_count": 41,
            "reconnects": 1,
            "stale_symbol_count": 3,
            "host_sleep": False,
            "started_at": f"{SIGNAL_DAY.isoformat()}T09:15:00+05:30",
            "finished_at": f"{SIGNAL_DAY.isoformat()}T10:00:00+05:30",
            "last_tick_at": f"{SIGNAL_DAY.isoformat()}T09:20:00+05:30",
            "last_heartbeat_at": f"{SIGNAL_DAY.isoformat()}T09:20:00+05:30",
            "incomplete_reasons": ["socket_down"],
            "detail": {},
        }
    )
    result = dispatch_primary_alerts(store, settings, as_of=SIGNAL_DAY)
    assert result["muted"] is True
    assert result["alerts_sent"] == 0
    notes = store.notifications_for(SIGNAL_DAY.isoformat())
    buy_notes = [row for row in notes if row["strategy_id"] in {"S1", "S2"}]
    assert buy_notes
    assert all(row["status"] in {"muted", "overflow"} for row in buy_notes)
    assert all(row["status"] != "logged" for row in buy_notes)


def test_after_close_dispatches_and_keeps_quiet_day_quiet(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    prices = last_closes(store, members, SESSION)
    events = synthetic_session_events(members, SESSION, prices)
    monitor = run_monitor(store, settings, SimulatedFeed(events), as_of=SESSION)
    assert monitor["status"] == "complete"
    scorecard = run_after_close(store, settings, as_of=SESSION)
    assert scorecard["session_status"] == "complete"
    assert scorecard["evaluations"]["alerts_sent"] == 0
    assert scorecard["checks"]["phone_push"] == "local_log"
    assert scorecard["orders"] == "disabled"


def test_fcm_used_only_when_credentials_and_device_token_exist(
    store: Store, data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings()
    creds = tmp_path / "fcm-service-account.json"
    creds.write_text(
        json.dumps(
            {
                "type": "service_account",
                "project_id": "nse-research-test",
                "private_key": "not-a-real-key",
                "client_email": "alerts@example.invalid",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(creds))
    monkeypatch.setenv("FCM_PROJECT_ID", "nse-research-test")
    started = start_pairing(store, settings)
    complete_pairing(
        store,
        settings,
        code=started["pairing_code"],
        device_name="pixel-fcm",
        fcm_token="device-fcm-token",
    )
    sent: list[dict] = []

    def fake_transport(_credentials, message):
        sent.append(message)
        return {"ok": True}

    _bootstrap(store)
    run_session(store, settings, as_of=SIGNAL_DAY)
    _complete_live(store, SIGNAL_DAY)
    result = dispatch_primary_alerts(
        store, settings, as_of=SIGNAL_DAY, fcm_transport=fake_transport
    )
    assert result["fcm_configured"] is True
    assert result["alerts_sent"] >= 1
    assert sent
    body = sent[0]["message"]["notification"]["body"]
    assert "No order will be placed." in body
    notes = [row for row in store.notifications_for(SIGNAL_DAY.isoformat()) if row["status"] == "fcm_sent"]
    assert notes
    assert all("not-a-real-key" not in json.dumps(row) for row in notes)


def test_fcm_file_inside_repo_is_rejected(repo_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inside = repo_root / "should-not-exist-fcm.json"
    monkeypatch.setenv("FCM_SERVICE_ACCOUNT_FILE", str(inside))
    monkeypatch.setenv("FCM_PROJECT_ID", "nse-research-test")
    with pytest.raises(FcmError) as exc:
        load_fcm_credentials()
    assert "outside this repository" in str(exc.value)
    assert "private_key" not in str(exc.value)


def test_dispatch_cli_needs_no_token(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["offline-bootstrap"]) == 0
    capsys.readouterr()
    assert main(["run-session", "--as-of", "2026-11-25"]) == 0
    capsys.readouterr()
    code = main(["dispatch-alerts", "--as-of", "2026-11-25"])
    captured = capsys.readouterr()
    assert code == 0
    assert '"orders": "disabled"' in captured.out
    assert "UPSTOX_ACCESS_TOKEN" not in captured.out
    assert "private_key" not in captured.out
