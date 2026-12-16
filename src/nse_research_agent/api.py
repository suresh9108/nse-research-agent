from __future__ import annotations

from fastapi import FastAPI

from nse_research_agent.config import load_settings
from nse_research_agent.store import Store
from nse_research_agent.token import token_configured


def create_app(store: Store | None = None) -> FastAPI:
    settings = load_settings()
    db = store or Store(settings.db_path)
    app = FastAPI(
        title="NSE Research Agent",
        description="Private universe funnel and paper ledger. Alert-only. No order placement.",
        version="0.4.0",
    )

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "service": "nse-research-agent",
            "orders": "disabled",
        }

    @app.get("/status")
    def status() -> dict:
        payload = db.dump_status()
        payload["token_configured"] = token_configured()
        payload["freshness_note"] = (
            "REST and history are delayed. They are never labeled live."
        )
        payload["orders"] = "disabled"
        return payload

    @app.get("/universe/latest")
    def universe_latest() -> dict:
        snapshot = db.latest_snapshot()
        if snapshot is None:
            return {"snapshot": None, "message": "No dated NSE cash snapshot stored yet."}
        return {
            "snapshot_id": snapshot["snapshot_id"],
            "snapshot_date": snapshot["snapshot_date"],
            "source": snapshot["source"],
            "source_file_time": snapshot["source_file_time"],
            "raw_count": snapshot["raw_count"],
            "kept_count": snapshot["kept_count"],
            "dropped_count": snapshot["dropped_count"],
            "drop_counts": snapshot["drop_counts"],
            "symbols": snapshot["symbols"],
        }

    @app.get("/history/freshness")
    def history_freshness() -> dict:
        summary = db.history_summary()
        summary["freshness_note"] = "Historical candles are delayed REST data."
        return summary

    @app.get("/universe/pipeline/latest")
    def pipeline_latest() -> dict:
        pipeline = db.latest_pipeline()
        if pipeline is None:
            return {"pipeline": None, "message": "No universe pipeline run stored yet."}
        return {
            "pipeline_id": pipeline["pipeline_id"],
            "snapshot_id": pipeline["snapshot_id"],
            "snapshot_date": pipeline["snapshot_date"],
            "as_of_session": pipeline["as_of_session"],
            "versions": {
                "broken": pipeline["broken_filter_version"],
                "liquidity": pipeline["liquidity_filter_version"],
                "screen": pipeline["screen_version"],
            },
            "counts": pipeline["counts"],
            "drop_counts": pipeline["drop_counts"],
            "passers": pipeline["passers"],
            "survivors": pipeline["survivors"],
            "point_in_time_path": pipeline["point_in_time_path"],
            "orders": "disabled",
        }

    @app.get("/ledger/latest")
    def ledger_latest() -> dict:
        run = db.latest_strategy_run()
        if run is None:
            return {"strategy_run": None, "message": "No strategy session stored yet.", "orders": "disabled"}
        evaluations = [
            {
                "symbol": row["trading_symbol"],
                "strategy_id": row["strategy_id"],
                "decision": row["decision"],
                "reason": row["reason"],
                "alert_eligible": row["alert_eligible"],
                "phone_alert": False,
            }
            for row in run["evaluations"]
        ]
        return {
            "strategy_run_id": run["strategy_run_id"],
            "as_of_session": run["as_of_session"],
            "through_session": run["through_session"],
            "versions": run["versions"],
            "counts": run["counts"],
            "evaluations": evaluations,
            "alerts_pushed": 0,
            "orders": "disabled",
        }

    @app.get("/paper/latest")
    def paper_latest() -> dict:
        ideas = db.paper_ideas()
        return {
            "ideas": [
                {
                    "idea_id": idea["idea_id"],
                    "symbol": idea["trading_symbol"],
                    "strategy_id": idea["strategy_id"],
                    "status": idea["status"],
                    "outcome": idea["outcome"],
                    "pnl_after_costs": idea["pnl_after_costs"],
                    "paper_only": True,
                }
                for idea in ideas
            ],
            "label": "paper-only",
            "orders": "disabled",
        }

    @app.get("/feed/latest")
    def feed_latest() -> dict:
        live = db.latest_live_session()
        if live is None:
            return {
                "live_session": None,
                "message": "No live monitor session stored yet.",
                "orders": "disabled",
            }
        health = db.symbol_health(live["session_date"])
        return {
            "session_date": live["session_date"],
            "status": live["status"],
            "feed_mode": live["feed_mode"],
            "subscribe_mode": live["subscribe_mode"],
            "subscribed_count": live["subscribed_count"],
            "reconnects": live["reconnects"],
            "stale_symbol_count": live["stale_symbol_count"],
            "host_sleep": live["host_sleep"],
            "incomplete_reasons": live["incomplete_reasons"],
            "last_tick_at": live["last_tick_at"],
            "symbols": [
                {
                    "symbol": row["trading_symbol"],
                    "stale": row["stale"],
                    "unhealthy": row["unhealthy"],
                    "last_tick_at": row["last_tick_at"],
                    "freshness": "stale" if row["stale"] else ("live" if live["feed_mode"] == "live" else "simulated"),
                }
                for row in health
            ],
            "freshness_note": "REST is never labeled live. Simulated ticks are not a broker feed.",
            "orders": "disabled",
            "phone_alerts": "deferred",
        }

    @app.get("/scorecard/latest")
    def scorecard_latest() -> dict:
        row = db.latest_scorecard()
        if row is None:
            return {"scorecard": None, "message": "No daily scorecard stored yet.", "orders": "disabled"}
        payload = dict(row["payload"])
        payload["orders"] = "disabled"
        return payload

    return app


app = create_app()
