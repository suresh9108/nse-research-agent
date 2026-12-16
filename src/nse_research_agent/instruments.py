from __future__ import annotations

import gzip
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from nse_research_agent.clock import now_ist, to_ist_iso, today_ist
from nse_research_agent.config import (
    CASH_EXCHANGE,
    CASH_SEGMENT,
    CASH_SERIES,
    INSTRUMENT_MASTER_URL,
    SOURCE_NAME,
    Settings,
)
from nse_research_agent.store import Store, json_detail
from nse_research_agent.token import require_live_token


DROP_NOT_NSE = "not_nse_exchange"
DROP_NOT_CASH = "not_nse_cash_equity"
DROP_NOT_EQ_SERIES = "not_eq_series"
DROP_MISSING_KEY = "missing_instrument_key"
DROP_MISSING_SYMBOL = "missing_trading_symbol"
DROP_DUPLICATE_KEY = "duplicate_instrument_key"


@dataclass
class InstrumentLoad:
    raw_count: int
    kept: list[dict[str, Any]]
    drops: list[dict[str, Any]]
    source_file_time: str | None
    source: str


def load_instrument_records(path: Path) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    if path.suffix == ".gz" or raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Instrument master must be a JSON array.")
    return payload


def classify_records(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    kept: list[dict[str, Any]] = []
    drops: list[dict[str, Any]] = []
    seen_keys: Counter[str] = Counter()

    for record in records:
        key = str(record.get("instrument_key") or "").strip()
        symbol = str(record.get("trading_symbol") or "").strip()
        exchange = str(record.get("exchange") or "").strip()
        segment = str(record.get("segment") or "").strip()
        series = str(record.get("instrument_type") or "").strip()

        reason = None
        if exchange != CASH_EXCHANGE:
            reason = DROP_NOT_NSE
        elif segment != CASH_SEGMENT:
            reason = DROP_NOT_CASH
        elif series != CASH_SERIES:
            reason = DROP_NOT_EQ_SERIES
        elif not key:
            reason = DROP_MISSING_KEY
        elif not symbol:
            reason = DROP_MISSING_SYMBOL

        if reason:
            drops.append(
                {
                    "instrument_key": key or None,
                    "trading_symbol": symbol or None,
                    "reason": reason,
                }
            )
            continue

        seen_keys[key] += 1
        kept.append(record)

    unique: list[dict[str, Any]] = []
    duplicate_keys = {key for key, count in seen_keys.items() if count > 1}
    for record in kept:
        key = str(record.get("instrument_key")).strip()
        if key in duplicate_keys:
            drops.append(
                {
                    "instrument_key": key,
                    "trading_symbol": record.get("trading_symbol"),
                    "reason": DROP_DUPLICATE_KEY,
                }
            )
            continue
        unique.append(record)
    return unique, drops


def download_live_instrument_master(settings: Settings) -> tuple[Path, str | None]:
    require_live_token()
    settings.instrument_archive_path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(
        INSTRUMENT_MASTER_URL,
        headers={"User-Agent": "nse-research-agent/0.1 (private personal use)"},
    )
    with urlopen(request, timeout=settings.http_timeout_seconds) as response:
        body = response.read()
        last_modified = response.headers.get("Last-Modified")
    settings.instrument_archive_path.write_bytes(body)
    source_file_time = None
    if last_modified:
        try:
            parsed = datetime.strptime(last_modified, "%a, %d %b %Y %H:%M:%S %Z")
            source_file_time = parsed.isoformat()
        except ValueError:
            source_file_time = last_modified
    return settings.instrument_archive_path, source_file_time


def ingest_instruments(
    store: Store,
    settings: Settings,
    *,
    live: bool,
    source_path: Path | None = None,
    source_file_time: str | None = None,
) -> dict[str, Any]:
    started = to_ist_iso(now_ist())
    mode = "live" if live else "offline"
    run_id = store.start_run("instruments", mode, started)
    try:
        if live:
            path, downloaded_time = download_live_instrument_master(settings)
            source_file_time = source_file_time or downloaded_time
        else:
            path = source_path or (settings.fixture_dir / "nse_instruments.json")
            if source_file_time is None:
                meta_path = settings.fixture_dir / "instrument_master_meta.json"
                if meta_path.is_file():
                    source_file_time = json.loads(meta_path.read_text(encoding="utf-8")).get(
                        "source_file_time"
                    )
        records = load_instrument_records(path)
        kept, drops = classify_records(records)
        as_of = to_ist_iso(now_ist())
        snapshot_date = today_ist().isoformat()
        instrument_rows = []
        members = []
        for record in kept:
            instrument_rows.append(
                {
                    "instrument_key": record["instrument_key"],
                    "trading_symbol": record["trading_symbol"],
                    "name": record.get("name"),
                    "isin": record.get("isin"),
                    "exchange": record.get("exchange"),
                    "segment": record.get("segment"),
                    "instrument_type": record.get("instrument_type"),
                    "lot_size": record.get("lot_size"),
                    "tick_size": record.get("tick_size"),
                    "security_type": record.get("security_type"),
                    "source": SOURCE_NAME,
                    "as_of": as_of,
                    "ingested_at": as_of,
                }
            )
            members.append(
                {
                    "instrument_key": record["instrument_key"],
                    "trading_symbol": record["trading_symbol"],
                }
            )
        store.replace_instruments(instrument_rows)
        snapshot_id = store.insert_snapshot(
            {
                "snapshot_date": snapshot_date,
                "source": SOURCE_NAME,
                "source_file_time": source_file_time,
                "raw_count": len(records),
                "kept_count": len(members),
                "dropped_count": len(drops),
                "created_at": as_of,
            },
            members,
            drops,
        )
        result = {
            "snapshot_id": snapshot_id,
            "snapshot_date": snapshot_date,
            "source": SOURCE_NAME,
            "source_file_time": source_file_time,
            "raw_count": len(records),
            "kept_count": len(members),
            "dropped_count": len(drops),
            "drop_counts": dict(Counter(item["reason"] for item in drops)),
            "mode": mode,
        }
        store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail(result))
        return result
    except Exception as exc:
        store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise
