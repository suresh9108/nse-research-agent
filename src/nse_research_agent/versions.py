"""Frozen v1 research versions.

Change a number only with a new version id, between evaluation windows.
The 20-day paper clock is not started by this freeze.
"""

from __future__ import annotations

from typing import Any

from nse_research_agent.costs import COST_MODEL, cost_payload
from nse_research_agent.feed_config import FEED_CONFIG, feed_versions
from nse_research_agent.filters import versions_payload
from nse_research_agent.strategies import STRATEGY_CONFIG, strategy_versions


C1_STATUS = "deferred"
C1_NOTE = (
    "C1 intraday VWAP reclaim is deferred for v1. It is not a silent logger and "
    "it is not a phone alert source. Track B stays off until daily logging is clean."
)
FREEZE_NOTE = (
    "Versions below are frozen at 1.0.0 for the first paper window. "
    "Change a number only with a new version id, between windows. "
    "COST@1.0.0 remains the illustrative research band until a tariff-sheet number is frozen."
)


def frozen_versions() -> dict[str, Any]:
    return {
        "universe": versions_payload(),
        "strategies": strategy_versions(STRATEGY_CONFIG),
        "feed": feed_versions(FEED_CONFIG),
        "costs": cost_payload(COST_MODEL),
        "c1": {
            "status": C1_STATUS,
            "version": None,
            "note": C1_NOTE,
        },
        "c2": {
            "status": "silent_logger",
            "version": STRATEGY_CONFIG.c2_version,
            "phone_alert": False,
        },
        "freeze_note": FREEZE_NOTE,
        "paper_clock_started": False,
        "orders": "disabled",
    }
