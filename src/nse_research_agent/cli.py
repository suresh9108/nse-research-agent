from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import uvicorn

from nse_research_agent.api import create_app
from nse_research_agent.bind import BindError, require_private_bind
from nse_research_agent.config import load_settings
from nse_research_agent.fcm import fcm_configured
from nse_research_agent.notify import dispatch_primary_alerts
from nse_research_agent.pairing import pairing_state, start_pairing
from nse_research_agent.history import (
    FixtureCandleClient,
    download_history,
    live_history_client,
)
from nse_research_agent.instruments import ingest_instruments
from nse_research_agent.pipeline import PipelineError, run_pipeline
from nse_research_agent.redact import redact_text
from nse_research_agent.clock import IST
from nse_research_agent.feed import FeedError, SimulatedFeed, live_feed
from nse_research_agent.monitor import (
    MonitorError,
    last_closes,
    run_monitor,
    subscribe_universe,
    synthetic_session_events,
)
from nse_research_agent.scorecard import ScorecardError, run_after_close
from nse_research_agent.drill import DrillError, run_stale_feed_drill
from nse_research_agent.export import export_ledger
from nse_research_agent.session import SessionError, replay_window, run_session, walk_window
from nse_research_agent.versions import frozen_versions
from nse_research_agent.store import Store
from nse_research_agent.token import TokenError, require_live_token, token_configured


def _print(payload: dict) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True)
    sys.stdout.write(redact_text(text, _secrets()) + "\n")


def _secrets() -> list[str]:
    secrets: list[str] = []
    env_token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
    if env_token:
        secrets.append(env_token)
    try:
        loaded = require_live_token()
        if loaded not in secrets:
            secrets.append(loaded)
    except TokenError:
        pass
    return secrets


def _fail(message: str, code: int = 2) -> int:
    sys.stderr.write(redact_text(message, _secrets()).rstrip() + "\n")
    return code


def cmd_ingest(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        if args.live:
            require_live_token()
            result = ingest_instruments(store, settings, live=True)
        else:
            result = ingest_instruments(store, settings, live=False)
    except TokenError as exc:
        return _fail(str(exc))
    except Exception as exc:
        return _fail(f"Instrument ingest failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    client = None
    try:
        from_date = date.fromisoformat(args.from_date) if args.from_date else None
        to_date = date.fromisoformat(args.to_date) if args.to_date else None
        if args.live:
            require_live_token()
            client = live_history_client(settings)
            result = download_history(
                store, settings, client, live=True, from_date=from_date, to_date=to_date
            )
        else:
            fixture = settings.fixture_dir / "daily_history.json"
            client = FixtureCandleClient(fixture)
            result = download_history(
                store, settings, client, live=False, from_date=from_date, to_date=to_date
            )
    except TokenError as exc:
        return _fail(str(exc))
    except Exception as exc:
        return _fail(f"History download failed: {type(exc).__name__}: {exc}", 1)
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()
    _print(result)
    return 0


def cmd_offline_bootstrap(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    ingest = ingest_instruments(store, settings, live=False)
    to_date = date.fromisoformat(args.to_date) if args.to_date else None
    history = download_history(
        store,
        settings,
        FixtureCandleClient(settings.fixture_dir / "daily_history.json"),
        live=False,
        from_date=date.fromisoformat(args.from_date) if args.from_date else None,
        to_date=to_date,
    )
    pipeline = run_pipeline(store, settings, as_of=to_date)
    _print({"ingest": ingest, "history": history, "pipeline": pipeline, "mode": "offline"})
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        paper = [item.strip() for item in (args.open_paper or "").split(",") if item.strip()]
        untrusted = [
            item.strip() for item in (args.untrusted_ca or "").split(",") if item.strip()
        ]
        result = run_pipeline(
            store,
            settings,
            as_of=as_of,
            open_paper_symbols=paper,
            untrusted_corporate_actions=untrusted,
        )
    except PipelineError as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Universe pipeline failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0


def cmd_session(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        result = run_session(store, settings, as_of=as_of, resolve=not args.no_resolve)
    except (PipelineError, SessionError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Strategy session failed: {type(exc).__name__}: {exc}", 1)
    slim = {key: result[key] for key in result if key != "evaluations"}
    slim["evaluation_count"] = len(result.get("evaluations") or [])
    _print(slim)
    return 0


def cmd_record_window(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        start = date.fromisoformat(args.start)
        through = date.fromisoformat(args.through) if args.through else start
        result = walk_window(store, settings, start=start, through=through, persist=True)
    except (PipelineError, SessionError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Record window failed: {type(exc).__name__}: {exc}", 1)
    slim = {key: result[key] for key in result if key not in {"window_evaluations", "ideas", "last_session"}}
    slim["evaluation_count"] = len(result.get("window_evaluations") or [])
    slim["idea_count"] = len(result.get("ideas") or [])
    _print(slim)
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        start = date.fromisoformat(args.start)
        through = date.fromisoformat(args.through) if args.through else start
        result = replay_window(store, settings, start=start, through=through)
    except (PipelineError, SessionError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Replay failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0 if result.get("diff_empty") else 1


def cmd_export(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        out_dir = Path(args.out) if args.out else None
        result = export_ledger(store, settings, out_dir=out_dir)
    except Exception as exc:
        return _fail(f"Ledger export failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0


def cmd_stale_drill(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        if as_of is None:
            pipeline = store.latest_pipeline()
            if pipeline is None:
                return _fail("No session date is available for the stale-feed drill.", 1)
            as_of = date.fromisoformat(pipeline["as_of_session"])
        result = run_stale_feed_drill(store, settings, as_of=as_of)
    except (DrillError, PipelineError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Stale-feed drill failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0 if result.get("passed") else 1


def cmd_versions(_: argparse.Namespace) -> int:
    _print(frozen_versions())
    return 0


def cmd_monitor(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    feed = None
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        if args.live:
            require_live_token()
            if store.latest_pipeline() is None:
                raise MonitorError("No universe pipeline run is stored. Run the funnel before the live monitor.")
            members = subscribe_universe(store)
            feed = live_feed(settings, [row["instrument_key"] for row in members])
            result = run_monitor(store, settings, feed, as_of=as_of)
        else:
            if store.latest_pipeline() is None:
                from nse_research_agent.pipeline import run_pipeline

                run_pipeline(store, settings, as_of=as_of)
            members = subscribe_universe(store)
            session = as_of or date.fromisoformat(store.latest_pipeline()["as_of_session"])
            prices = last_closes(store, members, session)
            until = None
            if args.until:
                hour, minute = (int(part) for part in args.until.split(":")[:2])
                until = datetime(session.year, session.month, session.day, hour, minute, tzinfo=IST)
            events = synthetic_session_events(members, session, prices, until=until)
            feed = SimulatedFeed(events)
            result = run_monitor(store, settings, feed, as_of=session, until=until)
    except TokenError as exc:
        return _fail(str(exc))
    except (MonitorError, FeedError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"Live monitor failed: {type(exc).__name__}: {exc}", 1)
    finally:
        close = getattr(feed, "close", None)
        if callable(close):
            close()
    slim = {key: result[key] for key in result if key != "subscribed"}
    slim["subscribed_count"] = len(result.get("subscribed") or [])
    _print(slim)
    return 0


def cmd_after_close(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        if args.live:
            require_live_token()
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        if as_of is None:
            pipeline = store.latest_pipeline()
            live = store.latest_live_session()
            if live:
                as_of = date.fromisoformat(live["session_date"])
            elif pipeline:
                as_of = date.fromisoformat(pipeline["as_of_session"])
            else:
                return _fail("No session date is available for after-close evaluation.", 1)
        result = run_after_close(store, settings, as_of=as_of)
    except TokenError as exc:
        return _fail(str(exc))
    except (PipelineError, SessionError, ScorecardError, MonitorError) as exc:
        return _fail(str(exc), 1)
    except Exception as exc:
        return _fail(f"After-close evaluation failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    if args.as_of:
        row = store.scorecard_for(args.as_of)
    else:
        row = store.latest_scorecard()
    if row is None:
        return _fail("No daily scorecard stored yet.", 1)
    _print(row["payload"])
    return 0


def cmd_status(_: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    payload = store.dump_status()
    payload["token_configured"] = token_configured()
    payload["fcm_configured"] = fcm_configured()
    payload["pairing"] = pairing_state(store)
    payload["orders"] = "disabled"
    _print(payload)
    return 0


def cmd_serve(_: argparse.Namespace) -> int:
    settings = load_settings()
    try:
        host = require_private_bind(settings.bind_host)
    except BindError as exc:
        return _fail(str(exc), 2)
    uvicorn.run(
        create_app(Store(settings.db_path)),
        host=host,
        port=settings.bind_port,
        log_level="info",
    )
    return 0


def cmd_pair_start(_: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    _print(start_pairing(store, settings))
    return 0


def cmd_pair_status(_: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    _print(pairing_state(store))
    return 0


def cmd_dispatch_alerts(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(settings.db_path)
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else None
        if as_of is None:
            live = store.latest_live_session()
            run = store.latest_strategy_run()
            if live:
                as_of = date.fromisoformat(live["session_date"])
            elif run:
                as_of = date.fromisoformat(run["as_of_session"])
            else:
                return _fail("No session date is available for alert dispatch.", 1)
        result = dispatch_primary_alerts(store, settings, as_of=as_of)
    except Exception as exc:
        return _fail(f"Alert dispatch failed: {type(exc).__name__}: {exc}", 1)
    _print(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nse-agent",
        description="Private NSE research agent. Universe funnel, live monitor, paper ledger, and paired alerts. No order placement.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest-instruments", help="Load the NSE instrument master and write a dated cash snapshot.")
    mode = ingest.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Download the official Upstox NSE instrument file.")
    mode.add_argument("--offline", action="store_true", help="Use committed fixtures. No token required.")
    ingest.set_defaults(func=cmd_ingest)

    history = sub.add_parser("download-history", help="Download daily candles for the latest cash snapshot.")
    history_mode = history.add_mutually_exclusive_group(required=True)
    history_mode.add_argument("--live", action="store_true")
    history_mode.add_argument("--offline", action="store_true")
    history.add_argument("--from-date")
    history.add_argument("--to-date")
    history.set_defaults(func=cmd_history)

    bootstrap = sub.add_parser(
        "offline-bootstrap",
        help="Fixture ingest, fixture history, and universe pipeline dry-run. No token required.",
    )
    bootstrap.add_argument("--from-date", default="2026-09-01")
    bootstrap.add_argument("--to-date", default="2026-12-15")
    bootstrap.set_defaults(func=cmd_offline_bootstrap)

    pipeline = sub.add_parser(
        "run-pipeline",
        help="Drop broken and illiquid names, then screen survivors from stored history.",
    )
    pipeline.add_argument("--as-of", help="Closed session date YYYY-MM-DD. Defaults from stored history.")
    pipeline.add_argument("--open-paper", default="", help="Comma-separated symbols with an open paper idea.")
    pipeline.add_argument(
        "--untrusted-ca",
        default="",
        help="Comma-separated symbols with an untrusted corporate action.",
    )
    pipeline.set_defaults(func=cmd_pipeline)

    session = sub.add_parser(
        "run-session",
        help="Evaluate S1, S2, silent C2, and B0 on passers. Log every decision. No phone alerts.",
    )
    session.add_argument("--as-of", help="Closed session date YYYY-MM-DD. Defaults from stored history.")
    session.add_argument(
        "--no-resolve",
        action="store_true",
        help="Skip paper fill and outcome updates for this session.",
    )
    session.set_defaults(func=cmd_session)

    record = sub.add_parser(
        "record-window",
        help="Walk stored history and persist evaluations for each session. No token required.",
    )
    record.add_argument("--from", dest="start", required=True, help="First session YYYY-MM-DD.")
    record.add_argument("--through", help="Last session YYYY-MM-DD. Defaults to --from.")
    record.set_defaults(func=cmd_record_window)

    replay = sub.add_parser(
        "replay-session",
        help="Recompute stored candles and diff against the stored log and alerts. Does not rewrite the ledger.",
    )
    replay.add_argument("--from", dest="start", required=True, help="First session YYYY-MM-DD.")
    replay.add_argument("--through", help="Last session YYYY-MM-DD. Defaults to --from.")
    replay.set_defaults(func=cmd_replay)

    export = sub.add_parser(
        "export-ledger",
        help="Write JSON and CSV of evaluations, paper ideas, alerts, and scorecards. No secrets.",
    )
    export.add_argument("--out", help="Optional output directory. Defaults under the data dir.")
    export.set_defaults(func=cmd_export)

    drill = sub.add_parser(
        "stale-feed-drill",
        help="Simulated stale-feed drill. Confirms live-looking alerts stay muted. No token required.",
    )
    drill.add_argument("--as-of", help="Session date YYYY-MM-DD.")
    drill.set_defaults(func=cmd_stale_drill)

    versions = sub.add_parser("versions", help="Print frozen universe, strategy, feed, and cost versions.")
    versions.set_defaults(func=cmd_versions)

    monitor = sub.add_parser(
        "monitor",
        help="Watch the passer set. Simulated feed needs no token. Live mode needs a host token.",
    )
    monitor_mode = monitor.add_mutually_exclusive_group(required=True)
    monitor_mode.add_argument("--live", action="store_true")
    monitor_mode.add_argument("--offline", action="store_true", help="Simulated LTPC ticks. No token required.")
    monitor.add_argument("--as-of", help="Session date YYYY-MM-DD.")
    monitor.add_argument("--until", help="Optional HH:MM IST end for a simulated run.")
    monitor.set_defaults(func=cmd_monitor)

    after_close = sub.add_parser(
        "after-close",
        help="Mark the session, evaluate closed daily bars, and write the daily scorecard.",
    )
    after_mode = after_close.add_mutually_exclusive_group(required=True)
    after_mode.add_argument("--offline", action="store_true")
    after_mode.add_argument("--live", action="store_true", help="Requires a host token. Does not place orders.")
    after_close.add_argument("--as-of", help="Closed session date YYYY-MM-DD.")
    after_close.set_defaults(func=cmd_after_close)

    scorecard = sub.add_parser("scorecard", help="Print the latest daily scorecard.")
    scorecard.add_argument("--as-of", help="Session date YYYY-MM-DD.")
    scorecard.set_defaults(func=cmd_scorecard)

    status = sub.add_parser("status", help="Show stored snapshot, history freshness, funnel counts, and ledger.")
    status.set_defaults(func=cmd_status)

    serve = sub.add_parser("serve", help="Run the private FastAPI on localhost or a private LAN address.")
    serve.set_defaults(func=cmd_serve)

    pair_start = sub.add_parser("pair-start", help="Print a one-time phone pairing code. Shown once.")
    pair_start.set_defaults(func=cmd_pair_start)

    pair_status = sub.add_parser("pair-status", help="Show pairing state without device secrets.")
    pair_status.set_defaults(func=cmd_pair_status)

    dispatch = sub.add_parser(
        "dispatch-alerts",
        help="Send or log deduped primary paper alerts for a closed session. No orders.",
    )
    dispatch.add_argument("--as-of", help="Closed session date YYYY-MM-DD.")
    dispatch.set_defaults(func=cmd_dispatch_alerts)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
