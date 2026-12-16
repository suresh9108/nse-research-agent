from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures"
DEFAULT_DATA_DIR = REPO_ROOT / "data"
INSTRUMENT_MASTER_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
HISTORICAL_CANDLE_URL = (
    "https://api.upstox.com/v3/historical-candle/{instrument_key}/days/1/{to_date}/{from_date}"
)
SOURCE_NAME = "upstox"
SOURCE_LIVE = "upstox-live"
FRESHNESS_DELAYED_REST = "delayed_rest"
FRESHNESS_LIVE = "live"
FRESHNESS_CLOSED_BAR = "closed_bar"
FRESHNESS_STALE = "stale"
INTERVAL_DAILY = "1d"
INTERVAL_1M = "1m"
INTERVAL_5M = "5m"
INTERVAL_15M = "15m"
CASH_SEGMENT = "NSE_EQ"
CASH_SERIES = "EQ"
CASH_EXCHANGE = "NSE"
MARKET_FEED_AUTHORIZE_URL = (
    "https://api.upstox.com/v3/feed/market-data-feed/authorize"
)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    fixture_dir: Path
    bind_host: str
    bind_port: int
    history_lookback_days: int
    min_request_interval_seconds: float
    max_requests_per_second: int
    max_requests_per_minute: int
    max_requests_per_30_minutes: int
    http_timeout_seconds: float
    max_retries: int

    @property
    def instrument_archive_path(self) -> Path:
        return self.data_dir / "instruments" / "NSE.json.gz"


def load_settings() -> Settings:
    data_dir = Path(os.environ.get("NSE_AGENT_DATA_DIR", DEFAULT_DATA_DIR)).expanduser()
    db_path = Path(os.environ.get("NSE_AGENT_DB", data_dir / "nse_research.db")).expanduser()
    return Settings(
        data_dir=data_dir,
        db_path=db_path,
        fixture_dir=Path(os.environ.get("NSE_AGENT_FIXTURE_DIR", FIXTURE_DIR)),
        bind_host=os.environ.get("NSE_AGENT_HOST", "127.0.0.1"),
        bind_port=int(os.environ.get("NSE_AGENT_PORT", "8000")),
        history_lookback_days=int(os.environ.get("NSE_AGENT_HISTORY_LOOKBACK_DAYS", "400")),
        # Stay inside Upstox standard limits: 50/s, 500/min, 2000/30min.
        min_request_interval_seconds=float(
            os.environ.get("NSE_AGENT_MIN_REQUEST_INTERVAL", "0.15")
        ),
        max_requests_per_second=int(os.environ.get("NSE_AGENT_MAX_RPS", "8")),
        max_requests_per_minute=int(os.environ.get("NSE_AGENT_MAX_RPM", "400")),
        max_requests_per_30_minutes=int(os.environ.get("NSE_AGENT_MAX_RP30", "1800")),
        http_timeout_seconds=float(os.environ.get("NSE_AGENT_HTTP_TIMEOUT", "30")),
        max_retries=int(os.environ.get("NSE_AGENT_MAX_RETRIES", "4")),
    )
