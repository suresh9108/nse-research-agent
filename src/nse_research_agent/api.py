from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from nse_research_agent.bind import is_loopback_host
from nse_research_agent.config import load_settings
from nse_research_agent.fcm import fcm_configured
from nse_research_agent.pairing import (
    PairingError,
    authenticate_device,
    complete_pairing,
    extract_bearer,
    pairing_state,
)
from nse_research_agent.reads import (
    history_payload,
    home_payload,
    paper_payload,
    report_payload,
    settings_payload,
    signal_detail,
    signals_payload,
)
from nse_research_agent.store import Store
from nse_research_agent.token import token_configured


class PairRequest(BaseModel):
    code: str
    device_name: str = "phone"
    fcm_token: str | None = None


class NotificationToggle(BaseModel):
    phone_alerts_enabled: bool = Field(...)


def create_app(store: Store | None = None) -> FastAPI:
    settings = load_settings()
    db = store or Store(settings.db_path)
    app = FastAPI(
        title="NSE Research Agent",
        description="Private universe funnel, paper ledger, and paired phone API. Alert-only. No order placement.",
        version="0.5.0",
    )

    def require_device(
        request: Request,
        authorization: str | None,
        x_device_secret: str | None,
        *,
        phone_route: bool,
    ) -> dict[str, Any] | None:
        secret = extract_bearer(authorization, x_device_secret)
        device = authenticate_device(db, settings, secret)
        if device is not None:
            return device
        client_host = request.client.host if request.client else ""
        if not phone_route and is_loopback_host(client_host):
            return None
        raise HTTPException(
            status_code=401,
            detail={"error": "pairing_required", "orders": "disabled"},
        )

    @app.get("/health")
    def health() -> dict:
        pairing = pairing_state(db)
        return {
            "status": "ok",
            "service": "nse-research-agent",
            "orders": "disabled",
            "pairing_required": True,
            "paired": pairing["paired"],
            "fcm_configured": fcm_configured(),
            "agent": "reachable",
        }

    @app.post("/pair")
    def pair_phone(body: PairRequest) -> dict:
        try:
            return complete_pairing(
                db,
                settings,
                code=body.code,
                device_name=body.device_name,
                fcm_token=body.fcm_token,
            )
        except PairingError as exc:
            raise HTTPException(
                status_code=400,
                detail={"error": str(exc), "orders": "disabled"},
            ) from exc

    @app.get("/pair/status")
    def pair_status() -> dict:
        return pairing_state(db)

    @app.get("/status")
    def status(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
        payload = db.dump_status()
        payload["token_configured"] = token_configured()
        payload["freshness_note"] = (
            "REST and history are delayed. They are never labeled live."
        )
        payload["orders"] = "disabled"
        payload["pairing"] = pairing_state(db)
        payload["fcm_configured"] = fcm_configured()
        return payload

    @app.get("/universe/latest")
    def universe_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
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
    def history_freshness(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
        summary = db.history_summary()
        summary["freshness_note"] = "Historical candles are delayed REST data."
        return summary

    @app.get("/universe/pipeline/latest")
    def pipeline_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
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
    def ledger_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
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
                "phone_alert": row["phone_alert"],
            }
            for row in run["evaluations"]
        ]
        notes = db.notifications_for(run["as_of_session"])
        alerts_pushed = sum(1 for row in notes if row.get("status") in {"logged", "sent", "fcm_sent"})
        return {
            "strategy_run_id": run["strategy_run_id"],
            "as_of_session": run["as_of_session"],
            "through_session": run["through_session"],
            "versions": run["versions"],
            "counts": run["counts"],
            "evaluations": evaluations,
            "alerts_pushed": alerts_pushed,
            "orders": "disabled",
        }

    @app.get("/paper/latest")
    def paper_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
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
    def feed_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
        live = db.latest_live_session()
        if live is None:
            return {
                "live_session": None,
                "message": "No live monitor session stored yet.",
                "orders": "disabled",
            }
        health_rows = db.symbol_health(live["session_date"])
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
                for row in health_rows
            ],
            "freshness_note": "REST is never labeled live. Simulated ticks are not a broker feed.",
            "orders": "disabled",
            "phone_alerts": "local_log" if not fcm_configured() else "fcm",
        }

    @app.get("/scorecard/latest")
    def scorecard_latest(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        require_device(request, authorization, x_device_secret, phone_route=False)
        row = db.latest_scorecard()
        if row is None:
            return {"scorecard": None, "message": "No daily scorecard stored yet.", "orders": "disabled"}
        payload = dict(row["payload"])
        payload["orders"] = "disabled"
        return payload

    def _phone(
        request: Request,
        authorization: str | None,
        x_device_secret: str | None,
    ) -> None:
        require_device(request, authorization, x_device_secret, phone_route=True)

    @app.get("/v1/home")
    def v1_home(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return home_payload(db)

    @app.get("/v1/signals")
    def v1_signals(
        request: Request,
        tab: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return signals_payload(db, tab=tab)

    @app.get("/v1/signals/{evaluation_id}")
    def v1_signal_detail(
        evaluation_id: int,
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        detail = signal_detail(db, evaluation_id)
        if detail is None:
            raise HTTPException(status_code=404, detail={"error": "signal_not_found", "orders": "disabled"})
        return detail

    @app.get("/v1/history")
    def v1_history(
        request: Request,
        strategy_version: str | None = Query(default=None),
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return history_payload(db, strategy_version=strategy_version)

    @app.get("/v1/paper")
    def v1_paper(
        request: Request,
        stress: bool = Query(default=False),
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return paper_payload(db, stress=stress)

    @app.get("/v1/report/daily")
    def v1_report(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return report_payload(db)

    @app.get("/v1/settings")
    def v1_settings(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        return settings_payload(db)

    @app.patch("/v1/settings/notifications")
    def v1_notification_toggle(
        body: NotificationToggle,
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        db.set_host_setting(
            "phone_alerts_enabled",
            "true" if body.phone_alerts_enabled else "false",
        )
        return settings_payload(db)

    @app.get("/v1/notifications")
    def v1_notifications(
        request: Request,
        authorization: str | None = Header(default=None),
        x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    ) -> dict:
        _phone(request, authorization, x_device_secret)
        rows = db.notifications_for()
        return {
            "notifications": [
                {
                    "notification_id": row["notification_id"],
                    "as_of_session": row["as_of_session"],
                    "symbol": row["symbol"],
                    "strategy_id": row["strategy_id"],
                    "status": row["status"],
                    "reason": row["reason"],
                    "channel": row["channel"],
                    "payload": row["payload"],
                }
                for row in rows
            ],
            "orders": "disabled",
        }

    return app


app = create_app()
