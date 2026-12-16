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
        description="Private universe funnel. Alert-only. No order placement.",
        version="0.2.0",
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

    return app


app = create_app()
