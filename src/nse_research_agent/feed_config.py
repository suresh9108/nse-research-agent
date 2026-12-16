"""Versioned live-feed rules.

Change a number only with a new version id. These are research defaults.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


FEED_VERSION = "FEED@1.0.0"
SUBSCRIBE_MODE = "ltpc"
LTPC_KEY_CAP = 5000
MAX_CONNECTIONS = 1
SESSION_OPEN = "09:15:00"
SESSION_CLOSE = "15:30:00"
STALE_SECONDS = 30
HOST_SLEEP_SECONDS = 90
RECONNECT_BACKOFF_SECONDS = 2.0
RECONNECT_BACKOFF_MAX_SECONDS = 30.0
SUBSCRIBE_CHUNK = 100


@dataclass(frozen=True)
class FeedConfig:
    version: str = FEED_VERSION
    subscribe_mode: str = SUBSCRIBE_MODE
    ltpc_key_cap: int = LTPC_KEY_CAP
    max_connections: int = MAX_CONNECTIONS
    session_open: str = SESSION_OPEN
    session_close: str = SESSION_CLOSE
    stale_seconds: int = STALE_SECONDS
    host_sleep_seconds: int = HOST_SLEEP_SECONDS
    reconnect_backoff_seconds: float = RECONNECT_BACKOFF_SECONDS
    reconnect_backoff_max_seconds: float = RECONNECT_BACKOFF_MAX_SECONDS
    subscribe_chunk: int = SUBSCRIBE_CHUNK


FEED_CONFIG = FeedConfig()


def feed_versions(config: FeedConfig = FEED_CONFIG) -> dict[str, Any]:
    return asdict(config)
