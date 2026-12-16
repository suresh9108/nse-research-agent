"""Export the paper ledger without asking a model what happened.

Writes JSON and CSV the operator can open. Secrets, pairing codes, device
secrets, FCM tokens, and market-data tokens are never included. No orders.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import Settings
from nse_research_agent.store import Store
from nse_research_agent.versions import frozen_versions


SECRET_KEYS = {
    "secret_hash",
    "device_secret",
    "pairing_code",
    "fcm_token",
    "access_token",
    "refresh_token",
    "private_key",
    "authorization",
}


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if str(key).lower() in SECRET_KEYS:
                continue
            cleaned[key] = _scrub(item)
        return cleaned
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _all_evaluations(store: Store) -> list[dict[str, Any]]:
    with store.session() as conn:
        rows = conn.execute(
            """
            SELECT evaluation_id, strategy_run_id, as_of_session, instrument_key, trading_symbol,
                   stage, strategy_id, strategy_version, decision, reason, alert_eligible,
                   phone_alert, payload, created_at
            FROM evaluations
            ORDER BY evaluation_id
            """
        ).fetchall()
    parsed = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.get("payload") or "{}")
        item["alert_eligible"] = bool(item["alert_eligible"])
        item["phone_alert"] = bool(item["phone_alert"])
        parsed.append(item)
    return parsed


def _all_scorecards(store: Store) -> list[dict[str, Any]]:
    with store.session() as conn:
        rows = conn.execute(
            "SELECT scorecard_id, as_of_session, session_status, payload, path, created_at FROM daily_scorecards ORDER BY scorecard_id"
        ).fetchall()
    parsed = []
    for row in rows:
        item = dict(row)
        item["payload"] = json.loads(item.get("payload") or "{}")
        parsed.append(item)
    return parsed


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in fieldnames})


def export_ledger(store: Store, settings: Settings, *, out_dir: Path | None = None) -> dict[str, Any]:
    stamp = to_ist_iso(now_ist()).replace(":", "").replace("+", "_")
    directory = Path(out_dir) if out_dir is not None else settings.data_dir / "exports" / f"ledger-{stamp}"
    directory.mkdir(parents=True, exist_ok=True)

    snapshot = store.latest_snapshot()
    pipeline = store.latest_pipeline()
    evaluations = _scrub(_all_evaluations(store))
    ideas = _scrub(store.paper_ideas())
    notifications = _scrub(store.notifications_for())
    scorecards = _scrub(_all_scorecards(store))
    live = store.latest_live_session()
    closed = [idea for idea in ideas if idea.get("status") == "CLOSED" and idea.get("strategy_id") != "B0"]
    losers = [idea for idea in closed if idea.get("outcome") == "HIT_SL"]
    expired = [idea for idea in closed if idea.get("outcome") == "EXPIRED"]

    payload = {
        "exported_at": to_ist_iso(now_ist()),
        "orders": "disabled",
        "paper_only": True,
        "paper_clock_started": False,
        "versions": frozen_versions(),
        "snapshot": _scrub(
            {
                key: snapshot[key]
                for key in (
                    "snapshot_id",
                    "snapshot_date",
                    "source",
                    "source_file_time",
                    "raw_count",
                    "kept_count",
                    "dropped_count",
                    "created_at",
                )
            }
            if snapshot
            else None
        ),
        "pipeline": _scrub(
            {
                "pipeline_id": pipeline["pipeline_id"],
                "as_of_session": pipeline["as_of_session"],
                "counts": pipeline["counts"],
                "versions": {
                    "broken": pipeline["broken_filter_version"],
                    "liquidity": pipeline["liquidity_filter_version"],
                    "screen": pipeline["screen_version"],
                },
            }
            if pipeline
            else None
        ),
        "live_session": _scrub(live),
        "evaluations": evaluations,
        "paper_ideas": ideas,
        "notifications": notifications,
        "scorecards": scorecards,
        "honesty": {
            "evaluation_count": len(evaluations),
            "paper_idea_count": len(ideas),
            "loser_count": len(losers),
            "expired_count": len(expired),
            "losers_remain_visible": True,
            "notification_count": len(notifications),
        },
        "note": (
            "Paper ledger export. Losers and expiries stay in the file. "
            "This is not live account P/L. The app will not place an order."
        ),
    }
    json_path = directory / "ledger.json"
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")

    eval_csv = directory / "evaluations.csv"
    _write_csv(
        eval_csv,
        [
            {
                "evaluation_id": row.get("evaluation_id"),
                "as_of_session": row.get("as_of_session"),
                "symbol": row.get("trading_symbol"),
                "strategy_id": row.get("strategy_id"),
                "strategy_version": row.get("strategy_version"),
                "decision": row.get("decision"),
                "reason": row.get("reason"),
                "alert_eligible": row.get("alert_eligible"),
                "phone_alert": row.get("phone_alert"),
                "last_closed_price": (row.get("payload") or {}).get("last_closed_price"),
                "freshness_label": (row.get("payload") or {}).get("freshness_label"),
            }
            for row in evaluations
        ],
        [
            "evaluation_id",
            "as_of_session",
            "symbol",
            "strategy_id",
            "strategy_version",
            "decision",
            "reason",
            "alert_eligible",
            "phone_alert",
            "last_closed_price",
            "freshness_label",
        ],
    )
    ideas_csv = directory / "paper-ideas.csv"
    _write_csv(
        ideas_csv,
        [
            {
                "idea_id": idea.get("idea_id"),
                "symbol": idea.get("trading_symbol"),
                "strategy_id": idea.get("strategy_id"),
                "strategy_version": idea.get("strategy_version"),
                "signal_session": idea.get("signal_session"),
                "status": idea.get("status"),
                "outcome": idea.get("outcome"),
                "fill_session": idea.get("fill_session"),
                "exit_session": idea.get("exit_session"),
                "pnl_after_costs": idea.get("pnl_after_costs"),
                "r_multiple": idea.get("r_multiple"),
            }
            for idea in ideas
        ],
        [
            "idea_id",
            "symbol",
            "strategy_id",
            "strategy_version",
            "signal_session",
            "status",
            "outcome",
            "fill_session",
            "exit_session",
            "pnl_after_costs",
            "r_multiple",
        ],
    )
    notes_csv = directory / "notifications.csv"
    _write_csv(
        notes_csv,
        [
            {
                "as_of_session": row.get("as_of_session"),
                "symbol": row.get("symbol"),
                "strategy_id": row.get("strategy_id"),
                "status": row.get("status"),
                "reason": row.get("reason"),
                "channel": row.get("channel"),
            }
            for row in notifications
        ],
        ["as_of_session", "symbol", "strategy_id", "status", "reason", "channel"],
    )
    latest = settings.data_dir / "exports" / "ledger-latest.json"
    latest.parent.mkdir(parents=True, exist_ok=True)
    latest.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
    return {
        "export_dir": str(directory),
        "ledger_json": str(json_path),
        "evaluations_csv": str(eval_csv),
        "paper_ideas_csv": str(ideas_csv),
        "notifications_csv": str(notes_csv),
        "evaluation_count": len(evaluations),
        "paper_idea_count": len(ideas),
        "loser_count": len(losers),
        "expired_count": len(expired),
        "orders": "disabled",
        "paper_clock_started": False,
        "note": "Open ledger.json or the CSV files. Do not ask a model what the ledger contains.",
    }
