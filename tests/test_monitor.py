from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from nse_research_agent.candles import CandleBuilder
from nse_research_agent.cli import main
from nse_research_agent.clock import IST
from nse_research_agent.config import INTERVAL_1M, INTERVAL_5M, load_settings
from nse_research_agent.feed import LiveFeed, SimulatedFeed, Tick, ticks_from_feed_bytes
from nse_research_agent.feed_config import FEED_CONFIG
from nse_research_agent.history import FixtureCandleClient, download_history
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.monitor import (
    last_closes,
    live_alert_allowed,
    mute_live_alerts,
    run_monitor,
    subscribe_universe,
    synthetic_session_events,
)
from nse_research_agent.pipeline import run_pipeline
from nse_research_agent.proto_feed import decode_feed_response, encode_feed_response
from nse_research_agent.scorecard import run_after_close
from nse_research_agent.store import Store
from nse_research_agent.feed import FeedEvent


SESSION = date(2026, 12, 15)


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


def _tick(key: str, at: datetime, price: float = 100.0) -> FeedEvent:
    return FeedEvent(
        kind="tick",
        at=at,
        tick=Tick(
            instrument_key=key,
            ltp=price,
            ltq=5,
            ltt_ms=int(at.timestamp() * 1000),
            received_at=at,
            cp=price,
            source="simulated",
        ),
    )


def test_protobuf_ltpc_roundtrip() -> None:
    raw = encode_feed_response(
        {"NSE_EQ|INE002A01018": {"ltp": 1234.5, "ltt": 1734234300000, "ltq": 10, "cp": 1200.0}},
        current_ts=1734234301000,
    )
    decoded = decode_feed_response(raw)
    tick = decoded["feeds"]["NSE_EQ|INE002A01018"]
    assert tick["ltp"] == pytest.approx(1234.5)
    assert tick["ltq"] == 10
    ticks = ticks_from_feed_bytes(raw, datetime(2026, 12, 15, 9, 15, tzinfo=IST))
    assert ticks[0].instrument_key == "NSE_EQ|INE002A01018"
    assert ticks[0].freshness == "live"


def test_forming_bar_is_not_closed_or_stored(store: Store, data_dir: Path) -> None:
    builder = CandleBuilder()
    start = datetime(2026, 12, 15, 9, 15, 10, tzinfo=IST)
    builder.on_tick("NSE_EQ|INE002A01018", price=100.0, quantity=5, trade_ms=1, received_at=start)
    forming = builder.forming_bar("NSE_EQ|INE002A01018", INTERVAL_1M)
    assert forming is not None
    assert forming.close == 100.0
    closed = builder.close_through(datetime(2026, 12, 15, 9, 15, 30, tzinfo=IST))
    assert closed == []
    later = datetime(2026, 12, 15, 9, 16, 1, tzinfo=IST)
    finished = builder.on_tick(
        "NSE_EQ|INE002A01018", price=101.0, quantity=7, trade_ms=2, received_at=later
    )
    one_minute = [row for row in finished if row["interval"] == INTERVAL_1M]
    assert one_minute
    assert one_minute[0]["close"] == 100.0
    five = builder.forming_bar("NSE_EQ|INE002A01018", INTERVAL_5M)
    assert five is not None
    assert five.high == 101.0


def test_subscribe_list_is_passers_not_full_cash(store: Store, data_dir: Path) -> None:
    _bootstrap(store)
    members = subscribe_universe(store)
    snapshot = store.latest_snapshot()
    pipeline = store.latest_pipeline()
    assert snapshot is not None and pipeline is not None
    assert len(members) == pipeline["passer_count"]
    assert len(members) < snapshot["kept_count"]
    symbols = {row["trading_symbol"] for row in members}
    assert "BRITANNIA" not in symbols
    assert "HINDALCO" not in symbols
    assert FEED_CONFIG.subscribe_mode == "ltpc"


def test_simulated_complete_session_builds_closed_bars(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    prices = last_closes(store, members, SESSION)
    events = synthetic_session_events(members, SESSION, prices)
    result = run_monitor(store, settings, SimulatedFeed(events), as_of=SESSION)
    assert result["status"] == "complete"
    assert result["incomplete_reasons"] == []
    assert result["counts"]["subscribed"] == 41
    assert result["live_alerts_allowed"] is True
    assert result["orders"] == "disabled"
    key = members[0]["instrument_key"]
    bars_1m = store.candles_for_session(key, INTERVAL_1M, SESSION.isoformat())
    assert bars_1m
    assert all(row["freshness"] == "closed_bar" for row in bars_1m)
    forming_still_open = [row for row in bars_1m if row["bar_start"].endswith("15:30:00+05:30")]
    assert forming_still_open == []
    live = store.live_session(SESSION.isoformat())
    assert live is not None
    assert live["status"] == "complete"
    assert live["subscribe_mode"] == "ltpc"


def test_stale_feed_mutes_live_looking_alerts(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    key = members[0]["instrument_key"]
    start = datetime(2026, 12, 15, 9, 15, tzinfo=IST)
    events = [FeedEvent(kind="heartbeat", at=start)]
    for member in members:
        events.append(_tick(member["instrument_key"], start, 100.0))
    later = start + timedelta(seconds=45)
    events.append(FeedEvent(kind="heartbeat", at=later))
    for member in members[1:]:
        events.append(_tick(member["instrument_key"], later, 101.0))
    until = later
    result = run_monitor(store, settings, SimulatedFeed(events), as_of=SESSION, until=until)
    assert result["status"] == "incomplete"
    assert "stale_symbols_at_close" in result["incomplete_reasons"] or result["counts"]["stale_symbols"] >= 1
    health = {row["instrument_key"]: row for row in store.symbol_health(SESSION.isoformat())}
    assert health[key]["stale"] is True
    assert live_alert_allowed(True, symbol_healthy=False) is False
    muted = mute_live_alerts(
        [{"alert_eligible": True, "phone_alert": True, "freshness_label": "live"}],
        feed_healthy=False,
    )
    assert muted[0]["alert_eligible"] is False
    assert muted[0]["phone_alert"] is False
    assert muted[0]["live_alert_muted"] is True
    assert muted[0]["freshness_label"] == "stale"


def test_socket_down_marks_incomplete_session(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    start = datetime(2026, 12, 15, 9, 15, tzinfo=IST)
    events = [FeedEvent(kind="heartbeat", at=start)]
    for member in members:
        events.append(_tick(member["instrument_key"], start))
    events.append(FeedEvent(kind="disconnect", at=start + timedelta(seconds=5), detail="socket_down"))
    result = run_monitor(
        store,
        settings,
        SimulatedFeed(events),
        as_of=SESSION,
        until=start + timedelta(seconds=5),
    )
    assert result["status"] == "incomplete"
    assert "socket_down" in result["incomplete_reasons"]
    assert result["feed_healthy"] is False
    assert result["live_alerts_allowed"] is False


def test_reconnect_resubscribes_and_counts(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    prices = last_closes(store, members, SESSION)
    events = synthetic_session_events(
        members,
        SESSION,
        prices,
        until=datetime(2026, 12, 15, 9, 20, tzinfo=IST),
    )
    drop_at = datetime(2026, 12, 15, 9, 17, tzinfo=IST)
    events.append(FeedEvent(kind="disconnect", at=drop_at, detail="test_drop"))
    events.append(FeedEvent(kind="reconnect", at=drop_at + timedelta(seconds=2), detail="resubscribe_ltpc"))
    events.sort(key=lambda item: item.at)
    result = run_monitor(
        store,
        settings,
        SimulatedFeed(events),
        as_of=SESSION,
        until=datetime(2026, 12, 15, 9, 20, tzinfo=IST),
    )
    assert result["counts"]["reconnects"] >= 1
    kinds = {row["kind"] for row in store.incidents_for(SESSION.isoformat())}
    assert "socket_down" in kinds
    assert "reconnect" in kinds


def test_host_sleep_marks_session_incomplete(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    start = datetime(2026, 12, 15, 9, 15, tzinfo=IST)
    events = [FeedEvent(kind="heartbeat", at=start)]
    for member in members:
        events.append(_tick(member["instrument_key"], start))
    woke = start + timedelta(seconds=120)
    events.append(FeedEvent(kind="heartbeat", at=woke, detail="after_sleep"))
    for member in members:
        events.append(_tick(member["instrument_key"], woke))
    result = run_monitor(store, settings, SimulatedFeed(events), as_of=SESSION, until=woke)
    assert result["status"] == "incomplete"
    assert result["host_sleep"] is True
    assert "host_sleep" in result["incomplete_reasons"]


def test_after_close_writes_scorecard_and_evaluates(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    prices = last_closes(store, members, SESSION)
    events = synthetic_session_events(members, SESSION, prices)
    monitor = run_monitor(store, settings, SimulatedFeed(events), as_of=SESSION)
    assert monitor["status"] == "complete"
    scorecard = run_after_close(store, settings, as_of=SESSION)
    assert scorecard["session_status"] == "complete"
    assert scorecard["funnel"]["screen_passers"] == 41
    assert scorecard["funnel"]["full_evaluations"] == 41 * 3
    assert scorecard["evaluations"]["alerts_sent"] == 0
    assert scorecard["orders"] == "disabled"
    assert scorecard["paper"]["label"] == "paper-only"
    assert Path(scorecard["path"]).is_file()
    stored = store.latest_scorecard()
    assert stored is not None
    assert stored["payload"]["as_of_session"] == "2026-12-15"


def test_incomplete_session_is_not_scored_as_skill(store: Store, data_dir: Path) -> None:
    settings = load_settings()
    _bootstrap(store)
    members = subscribe_universe(store)
    start = datetime(2026, 12, 15, 9, 15, tzinfo=IST)
    events = [FeedEvent(kind="heartbeat", at=start)]
    for member in members:
        events.append(_tick(member["instrument_key"], start))
    events.append(FeedEvent(kind="disconnect", at=start + timedelta(minutes=1)))
    run_monitor(
        store,
        settings,
        SimulatedFeed(events),
        as_of=SESSION,
        until=start + timedelta(minutes=1),
    )
    scorecard = run_after_close(store, settings, as_of=SESSION)
    assert scorecard["session_status"] == "incomplete"
    assert scorecard["operations_failure"] is True
    assert scorecard["funnel"]["full_evaluations"] == 0
    assert scorecard["evaluations"]["live_looking_alerts_muted"] is True
    latest = store.latest_strategy_run()
    assert latest is None


def test_live_monitor_cli_fails_without_token(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["monitor", "--live"])
    captured = capsys.readouterr()
    assert code == 2
    assert "UPSTOX_ACCESS_TOKEN" in captured.err
    assert "UPSTOX_TOKEN_FILE" in captured.err
    after = main(["after-close", "--live"])
    after_captured = capsys.readouterr()
    assert after == 2
    assert "UPSTOX_ACCESS_TOKEN" in after_captured.err


def test_live_authorize_hides_token(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    client = LiveFeed(settings, "secret-token", ["NSE_EQ|INE002A01018"])

    def fake_get(url, headers):
        assert "secret-token" in headers["Authorization"]
        request = httpx.Request("GET", url)
        return httpx.Response(401, json={"status": "error"}, request=request)

    monkeypatch.setattr(client._client, "get", fake_get)
    with pytest.raises(Exception) as exc:
        client.authorize()
    assert "secret-token" not in str(exc.value)
    client.close()


def test_offline_monitor_cli_needs_no_token(data_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["offline-bootstrap"]) == 0
    capsys.readouterr()
    code = main(["monitor", "--offline", "--as-of", "2026-12-15", "--until", "09:16"])
    captured = capsys.readouterr()
    assert code == 0
    assert '"feed_mode": "simulated"' in captured.out
    assert '"orders": "disabled"' in captured.out
    assert "UPSTOX_ACCESS_TOKEN" not in captured.out
