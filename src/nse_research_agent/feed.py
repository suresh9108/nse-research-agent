"""Market-data feed clients.

Live mode talks only to the authorized Upstox WebSocket. Simulated mode
replays local ticks. REST snapshots are never labeled live. No orders.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Protocol

import httpx

from nse_research_agent.clock import IST, parse_bar_timestamp
from nse_research_agent.config import MARKET_FEED_AUTHORIZE_URL, Settings
from nse_research_agent.feed_config import FEED_CONFIG, FeedConfig
from nse_research_agent.proto_feed import ProtoError, decode_feed_response
from nse_research_agent.redact import redact_text
from nse_research_agent.token import require_live_token


class FeedError(RuntimeError):
    pass


@dataclass
class Tick:
    instrument_key: str
    ltp: float
    ltq: float
    ltt_ms: int | None
    received_at: datetime
    cp: float | None = None
    source: str = "upstox-live"
    freshness: str = "live"


@dataclass
class FeedEvent:
    kind: str
    at: datetime
    tick: Tick | None = None
    detail: str | None = None


class MarketFeed(Protocol):
    mode: str

    def events(self) -> Iterable[FeedEvent]:
        ...


def subscribe_payload(instrument_keys: list[str], *, mode: str = FEED_CONFIG.subscribe_mode) -> dict[str, Any]:
    return {
        "guid": uuid.uuid4().hex[:20],
        "method": "sub",
        "data": {"mode": mode, "instrumentKeys": list(instrument_keys)},
    }


def subscribe_bytes(instrument_keys: list[str], *, mode: str = FEED_CONFIG.subscribe_mode) -> bytes:
    return json.dumps(subscribe_payload(instrument_keys, mode=mode), separators=(",", ":")).encode(
        "utf-8"
    )


def ticks_from_feed_bytes(raw: bytes, received_at: datetime) -> list[Tick]:
    try:
        decoded = decode_feed_response(raw)
    except ProtoError as exc:
        raise FeedError(f"Market feed protobuf could not be decoded: {exc}") from exc
    ticks: list[Tick] = []
    for key, ltpc in (decoded.get("feeds") or {}).items():
        price = ltpc.get("ltp")
        if price is None:
            continue
        ticks.append(
            Tick(
                instrument_key=key,
                ltp=float(price),
                ltq=float(ltpc.get("ltq") or 0),
                ltt_ms=int(ltpc["ltt"]) if ltpc.get("ltt") is not None else None,
                received_at=received_at,
                cp=float(ltpc["cp"]) if ltpc.get("cp") is not None else None,
            )
        )
    return ticks


class SimulatedFeed:
    mode = "simulated"

    def __init__(self, events: list[FeedEvent]) -> None:
        self._events = list(events)

    def events(self) -> Iterable[FeedEvent]:
        return list(self._events)


class LiveFeed:
    """Authorized Upstox V3 market WebSocket. One connection. LTPC only."""

    mode = "live"

    def __init__(
        self,
        settings: Settings,
        token: str,
        instrument_keys: list[str],
        *,
        config: FeedConfig = FEED_CONFIG,
    ) -> None:
        self.settings = settings
        self._token = token
        self.instrument_keys = list(instrument_keys)
        self.config = config
        self._client = httpx.Client(timeout=settings.http_timeout_seconds)

    def close(self) -> None:
        self._client.close()

    def authorize(self) -> str:
        try:
            response = self._client.get(
                MARKET_FEED_AUTHORIZE_URL,
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self._token}",
                },
            )
        except httpx.HTTPError as exc:
            raise FeedError(
                redact_text(f"Market feed authorize failed: {exc}", [self._token])
            ) from exc
        if response.status_code in {401, 403}:
            raise FeedError(
                "Upstox rejected the market-data token. Refresh UPSTOX_ACCESS_TOKEN "
                "or UPSTOX_TOKEN_FILE on the host. Token values are never printed."
            )
        if response.status_code >= 400:
            raise FeedError(
                f"Upstox market feed authorize failed with HTTP {response.status_code}."
            )
        payload = response.json()
        uri = ((payload.get("data") or {}).get("authorized_redirect_uri") or "").strip()
        if payload.get("status") != "success" or not uri.startswith("wss://"):
            raise FeedError("Upstox market feed authorize did not return a WebSocket URL.")
        return uri

    def events(self) -> Iterable[FeedEvent]:
        raise FeedError(
            "Live feed streaming runs through the monitor loop, not a static event list."
        )


def live_feed(settings: Settings, instrument_keys: list[str], config: FeedConfig = FEED_CONFIG) -> LiveFeed:
    token = require_live_token()
    if len(instrument_keys) > config.ltpc_key_cap:
        raise FeedError(
            f"Passer subscribe list has {len(instrument_keys)} keys, above the "
            f"LTPC cap of {config.ltpc_key_cap}. The monitor will not clip the list "
            "and will not open extra sockets."
        )
    return LiveFeed(settings, token, instrument_keys, config=config)


def tick_from_mapping(row: dict[str, Any]) -> Tick:
    stamp = row.get("received_at") or row.get("at")
    if isinstance(stamp, datetime):
        received = stamp if stamp.tzinfo else stamp.replace(tzinfo=IST)
    else:
        received = parse_bar_timestamp(str(stamp))
    return Tick(
        instrument_key=str(row["instrument_key"]),
        ltp=float(row["ltp"]),
        ltq=float(row.get("ltq") or 0),
        ltt_ms=int(row["ltt_ms"]) if row.get("ltt_ms") is not None else int(received.timestamp() * 1000),
        received_at=received.astimezone(IST),
        cp=float(row["cp"]) if row.get("cp") is not None else None,
        source=str(row.get("source") or "simulated"),
        freshness="live",
    )
