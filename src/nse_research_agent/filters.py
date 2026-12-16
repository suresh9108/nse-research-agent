"""Versioned universe-filter and screen thresholds.

Change a number only with a new version id, between evaluation windows.
These are research defaults from the wide-scan spec, not claims of optimality.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


BROKEN_FILTER_VERSION = "BROKEN@1.0.0"
LIQUIDITY_FILTER_VERSION = "LIQUIDITY@1.0.0"
SCREEN_VERSION = "SCREEN@1.0.0"


@dataclass(frozen=True)
class BrokenFilter:
    version: str = BROKEN_FILTER_VERSION
    min_closed_bars: int = 51
    lookback_sessions: int = 51
    sma_slow: int = 50
    atr_period: int = 14


@dataclass(frozen=True)
class LiquidityFilter:
    version: str = LIQUIDITY_FILTER_VERSION
    min_last_close: float = 20.0
    median_turnover_sessions: int = 20
    min_median_turnover: float = 10_000_000.0  # ₹1 crore
    volume_lookback_sessions: int = 20
    min_sessions_with_volume: int = 18
    recent_sessions: int = 5
    max_zero_volume_days_recent: int = 0


@dataclass(frozen=True)
class ScreenConfig:
    version: str = SCREEN_VERSION
    sma_slow: int = 50
    sma_fast: int = 20
    atr_period: int = 14
    volume_avg_sessions: int = 20
    s2_proximity_pct: float = 1.0
    c2_enabled: bool = True
    c2_rsi_period: int = 14
    c2_rsi_stretch: float = 30.0


BROKEN_FILTER = BrokenFilter()
LIQUIDITY_FILTER = LiquidityFilter()
SCREEN_CONFIG = ScreenConfig()


def versions_payload(
    broken: BrokenFilter = BROKEN_FILTER,
    liquidity: LiquidityFilter = LIQUIDITY_FILTER,
    screen: ScreenConfig = SCREEN_CONFIG,
) -> dict:
    return {
        "broken": asdict(broken),
        "liquidity": asdict(liquidity),
        "screen": asdict(screen),
    }
