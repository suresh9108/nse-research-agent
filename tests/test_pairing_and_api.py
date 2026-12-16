from __future__ import annotations

from datetime import date
from pathlib import Path

import json

from fastapi.testclient import TestClient

from nse_research_agent.api import create_app
from nse_research_agent.bind import BindError, require_private_bind
from nse_research_agent.cli import main
from nse_research_agent.config import load_settings
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.pairing import start_pairing
from nse_research_agent.pipeline import run_pipeline
from nse_research_agent.session import replay_window
from nse_research_agent.store import Store


SESSION = date(2026, 12, 15)
REPLAY_START = date(2026, 11, 25)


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


def _pair(store: Store) -> str:
    settings = load_settings()
    started = start_pairing(store, settings)
    client = TestClient(create_app(store))
    response = client.post(
        "/pair",
        json={"code": started["pairing_code"], "device_name": "pixel-test"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paired"] is True
    assert body["device_secret"]
    assert "pairing_code" not in body
    return body["device_secret"]


def test_health_is_minimal_and_orders_disabled(store: Store, data_dir: Path) -> None:
    client = TestClient(create_app(store))
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["orders"] == "disabled"
    assert body["pairing_required"] is True
    assert body["agent"] == "reachable"
    assert "device_secret" not in str(body)
    paths = [route.path for route in client.app.routes]
    assert not any("order" in path for path in paths)
    assert "/v1/home" in paths
    assert "/v1/signals" in paths
    assert "/v1/history" in paths
    assert "/v1/paper" in paths
    assert "/v1/report/daily" in paths
    assert "/v1/settings" in paths


def test_phone_routes_require_pairing(store: Store, data_dir: Path) -> None:
    _bootstrap(store)
    client = TestClient(create_app(store))
    denied = client.get("/v1/home")
    assert denied.status_code == 401
    secret = _pair(store)
    home = client.get("/v1/home", headers={"Authorization": f"Bearer {secret}"})
    assert home.status_code == 200
    payload = home.json()
    assert payload["funnel"]["cash_loaded"] == 48
    assert payload["funnel"]["broken_dropped"] == 2
    assert payload["funnel"]["illiquid_dropped"] == 4
    assert payload["funnel"]["survivors"] == 42
    assert payload["funnel"]["screen_passers"] == 41
    assert payload["orders"] == "disabled"
    assert "never places orders" in payload["banner"].lower()
    assert secret not in home.text


def test_paired_phone_reads_screens_after_replay(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    replay_window(store, settings, start=REPLAY_START, through=SESSION)
    secret = _pair(store)
    client = TestClient(create_app(store))
    headers = {"Authorization": f"Bearer {secret}"}
    signals = client.get("/v1/signals", headers=headers).json()
    assert signals["orders"] == "disabled"
    assert signals["tabs"]["digest"] >= 1
    assert all(card.get("place_order") is not True for card in signals["cards"])
    research = client.get("/v1/signals", params={"tab": "research"}, headers=headers).json()
    assert all(card["strategy_id"] == "C2" for card in research["cards"])
    history = client.get("/v1/history", headers=headers).json()
    assert history["losers_visible"] is True
    assert any(
        row["symbol"] == "CIPLA" and row["strategy_id"] == "S1" and row["outcome"] == "HIT_SL"
        for row in history["ideas"]
    )
    filtered = client.get(
        "/v1/history",
        params={"strategy_version": "S1@1.0.0"},
        headers=headers,
    ).json()
    assert filtered["ideas"]
    assert all(row["strategy_version"] == "S1@1.0.0" for row in filtered["ideas"])
    paper = client.get("/v1/paper", headers=headers).json()
    assert paper["label"] == "paper-only"
    assert paper["trade_count"] >= 1
    stress = client.get("/v1/paper", params={"stress": True}, headers=headers).json()
    assert stress["stress_slippage"] == "2x"
    report = client.get("/v1/report/daily", headers=headers).json()
    assert report["auto_promote"] is False
    assert report["orders"] == "disabled"
    settings_body = client.get("/v1/settings", headers=headers).json()
    assert settings_body["order_placement"] == "disabled"
    assert settings_body["order_credentials_stored"] is False
    assert settings_body["versions_read_only"] is True
    assert settings_body["pairing"]["paired"] is True
    assert "device_secret" not in str(settings_body)
    detail_id = next(
        card["evaluation_id"]
        for card in signals["cards"]
        if card["strategy_id"] in {"S1", "S2"}
    )
    detail = client.get(f"/v1/signals/{detail_id}", headers=headers).json()
    assert detail["place_order"] is False
    assert detail["orders"] == "disabled"
    assert "will not place an order" in detail["footer"].lower()


def test_pair_status_hides_secrets(store: Store, data_dir: Path, capsys) -> None:
    assert main(["pair-start"]) == 0
    started = json.loads(capsys.readouterr().out)
    code = started["pairing_code"]
    assert code
    client = TestClient(create_app(store))
    paired = client.post("/pair", json={"code": code, "device_name": "cli-phone"})
    assert paired.status_code == 200
    secret = paired.json()["device_secret"]
    assert main(["pair-status"]) == 0
    status = capsys.readouterr().out
    assert secret not in status
    assert code not in status
    assert '"paired": true' in status


def test_public_bind_is_refused() -> None:
    assert require_private_bind("127.0.0.1") == "127.0.0.1"
    assert require_private_bind("192.168.1.20") == "192.168.1.20"
    try:
        require_private_bind("8.8.8.8")
        raise AssertionError("public bind should fail")
    except BindError as exc:
        assert "Public binds are refused" in str(exc)
