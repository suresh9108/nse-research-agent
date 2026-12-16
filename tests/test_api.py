from fastapi.testclient import TestClient

from nse_research_agent.api import create_app
from nse_research_agent.cli import main
from nse_research_agent.store import Store


def test_health_and_status_without_token(store: Store, data_dir) -> None:
    client = TestClient(create_app(store))
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["orders"] == "disabled"
    status = client.get("/status")
    assert status.status_code == 200
    body = status.json()
    assert body["token_configured"] is False
    assert body["orders"] == "disabled"
    assert "access_token" not in str(body).lower()


def test_status_after_offline_bootstrap(store: Store, data_dir) -> None:
    assert main(["offline-bootstrap"]) == 0
    client = TestClient(create_app(store))
    universe = client.get("/universe/latest").json()
    assert universe["kept_count"] == 48
    freshness = client.get("/history/freshness").json()
    assert freshness["symbols_with_history"] == 48
    assert freshness["freshness"] == "delayed_rest"
    pipeline = client.get("/universe/pipeline/latest").json()
    assert pipeline["counts"]["cash_loaded"] == 48
    assert pipeline["counts"]["broken_dropped"] == 2
    assert pipeline["counts"]["illiquid_dropped"] == 4
    assert pipeline["counts"]["survivors"] == 42
    assert pipeline["counts"]["screen_passers"] == 41
    assert pipeline["versions"]["liquidity"] == "LIQUIDITY@1.0.0"
    assert pipeline["orders"] == "disabled"
    paths = [route.path for route in client.app.routes]
    assert not any("order" in path for path in paths)
    assert "/feed/latest" in paths
    assert "/scorecard/latest" in paths
    feed = client.get("/feed/latest").json()
    assert feed["live_session"] is None
    scorecard = client.get("/scorecard/latest").json()
    assert scorecard["scorecard"] is None
    ledger = client.get("/ledger/latest").json()
    assert ledger["strategy_run"] is None
    paper = client.get("/paper/latest").json()
    assert paper["ideas"] == []
    assert paper["label"] == "paper-only"


def test_ledger_after_session(store: Store, data_dir) -> None:
    assert main(["offline-bootstrap"]) == 0
    assert main(["run-session", "--as-of", "2026-12-15"]) == 0
    client = TestClient(create_app(store))
    ledger = client.get("/ledger/latest").json()
    assert ledger["counts"]["alerts_pushed"] == 0
    assert ledger["counts"]["full_evaluations"] == 41 * 3
    assert ledger["orders"] == "disabled"
    assert any(row["decision"] == "NO_TRADE" for row in ledger["evaluations"])
    paper = client.get("/paper/latest").json()
    assert paper["label"] == "paper-only"
    paths = [route.path for route in client.app.routes]
    assert not any("order" in path for path in paths)
