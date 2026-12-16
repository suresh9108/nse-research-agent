from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from nse_research_agent.calendar import expected_sessions, last_session_on_or_before
from nse_research_agent.clock import now_ist, to_ist_iso
from nse_research_agent.config import INTERVAL_DAILY, Settings
from nse_research_agent.filters import (
    BROKEN_FILTER,
    LIQUIDITY_FILTER,
    SCREEN_CONFIG,
    BrokenFilter,
    LiquidityFilter,
    ScreenConfig,
    versions_payload,
)
from nse_research_agent.history import ohlc_reason
from nse_research_agent.indicators import atr, median, rsi, sma, sma_at
from nse_research_agent.store import Store, json_detail


class PipelineError(RuntimeError):
    pass


STAGE_BROKEN = "broken"
STAGE_ILLIQUID = "illiquid"
STAGE_SCREEN_FAIL = "screen_fail"
STAGE_PASSER = "passer"

BROKEN_MISSING_KEY = "missing_instrument_key"
BROKEN_DUPLICATE_KEY = "duplicate_instrument_key"
BROKEN_NO_HISTORY = "no_history"
BROKEN_STALE_LAST_BAR = "stale_last_bar"
BROKEN_INSUFFICIENT_HISTORY = "insufficient_history"
BROKEN_NON_POSITIVE = "non_positive_price"
BROKEN_IMPOSSIBLE_OHLC = "impossible_ohlc"
BROKEN_CORPORATE_ACTION = "untrusted_corporate_action"
BROKEN_FEED_GAP = "feed_gap"

ILLIQUID_CLOSE = "close_below_min"
ILLIQUID_TURNOVER = "median_turnover_below_min"
ILLIQUID_SPARSE_VOLUME = "too_few_volume_sessions"
ILLIQUID_RECENT_ZERO = "recent_zero_volume"

SCREEN_INSUFFICIENT = "insufficient_history"
SCREEN_NO_SHAPE = "no_setup_shape"


def _bar_date(row: dict[str, Any]) -> str:
    return str(row["bar_start"])[:10]


def resolve_as_of(store: Store, as_of: date | None) -> date:
    if as_of is not None:
        return last_session_on_or_before(as_of)
    summary = store.history_summary()
    last_dates = [
        date.fromisoformat(row["last_bar_date"])
        for row in summary["rows"]
        if row.get("last_bar_date")
    ]
    if last_dates:
        return last_session_on_or_before(max(last_dates))
    snapshot = store.latest_snapshot()
    if snapshot and snapshot.get("snapshot_date"):
        return last_session_on_or_before(date.fromisoformat(snapshot["snapshot_date"]))
    raise PipelineError("No stored history or snapshot is available to choose an as-of session.")


def _closed_bars(store: Store, instrument_key: str, as_of: date) -> list[dict[str, Any]]:
    bars = store.candles_for(instrument_key, INTERVAL_DAILY)
    cutoff = as_of.isoformat()
    return [row for row in bars if _bar_date(row) <= cutoff]


def _lookback_sessions(as_of: date, count: int) -> list[date]:
    # Walk back far enough to collect `count` expected sessions.
    start = as_of
    sessions: list[date] = []
    guard = 0
    while len(sessions) < count and guard < 400:
        window = expected_sessions(start, as_of)
        if len(window) >= count:
            return window[-count:]
        start = date.fromordinal(start.toordinal() - 14)
        sessions = window
        guard += 1
    return sessions[-count:]


def classify_broken(
    member: dict[str, Any],
    bars: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    *,
    as_of: date,
    duplicate_keys: set[str],
    untrusted_corporate_actions: set[str],
    rules: BrokenFilter = BROKEN_FILTER,
) -> list[str]:
    reasons: list[str] = []
    key = str(member.get("instrument_key") or "").strip()
    symbol = str(member.get("trading_symbol") or "").strip()
    if not key:
        reasons.append(BROKEN_MISSING_KEY)
        return reasons
    if key in duplicate_keys:
        reasons.append(BROKEN_DUPLICATE_KEY)
    if not bars:
        reasons.append(BROKEN_NO_HISTORY)
        if symbol in untrusted_corporate_actions or key in untrusted_corporate_actions:
            reasons.append(BROKEN_CORPORATE_ACTION)
        return reasons

    last_bar = _bar_date(bars[-1])
    if last_bar != as_of.isoformat():
        reasons.append(BROKEN_STALE_LAST_BAR)

    if len(bars) < rules.min_closed_bars:
        reasons.append(BROKEN_INSUFFICIENT_HISTORY)
    else:
        closes = [float(row["close"]) for row in bars]
        highs = [float(row["high"]) for row in bars]
        lows = [float(row["low"]) for row in bars]
        if sma(closes, rules.sma_slow) is None or sma_at(closes, rules.sma_slow, len(closes) - 2) is None:
            reasons.append(BROKEN_INSUFFICIENT_HISTORY)
        elif atr(highs, lows, closes, rules.atr_period) is None:
            reasons.append(BROKEN_INSUFFICIENT_HISTORY)

    lookback = {session.isoformat() for session in _lookback_sessions(as_of, rules.lookback_sessions)}
    present = {_bar_date(row) for row in bars}
    for row in bars:
        if _bar_date(row) not in lookback:
            continue
        open_ = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        close = float(row["close"])
        problem = ohlc_reason(open_, high, low, close)
        if problem == "non_positive_price" and BROKEN_NON_POSITIVE not in reasons:
            reasons.append(BROKEN_NON_POSITIVE)
        elif problem and BROKEN_IMPOSSIBLE_OHLC not in reasons:
            reasons.append(BROKEN_IMPOSSIBLE_OHLC)

    gap_dates = {
        str(item["missing_date"])
        for item in gaps
        if str(item.get("missing_date")) in lookback
    }
    missing_lookback = lookback - present
    if gap_dates or missing_lookback:
        reasons.append(BROKEN_FEED_GAP)

    if symbol in untrusted_corporate_actions or key in untrusted_corporate_actions:
        reasons.append(BROKEN_CORPORATE_ACTION)
    return reasons


def classify_illiquid(
    bars: list[dict[str, Any]],
    rules: LiquidityFilter = LIQUIDITY_FILTER,
) -> list[str]:
    reasons: list[str] = []
    if not bars:
        return [ILLIQUID_CLOSE]
    last_close = float(bars[-1]["close"])
    if last_close < rules.min_last_close:
        reasons.append(ILLIQUID_CLOSE)

    turnover_window = bars[-rules.median_turnover_sessions :]
    turnovers = [float(row["close"]) * float(row["volume"]) for row in turnover_window]
    median_turnover = median(turnovers)
    if median_turnover is None or median_turnover < rules.min_median_turnover:
        reasons.append(ILLIQUID_TURNOVER)

    volume_window = bars[-rules.volume_lookback_sessions :]
    sessions_with_volume = sum(1 for row in volume_window if float(row["volume"]) > 0)
    if sessions_with_volume < rules.min_sessions_with_volume:
        reasons.append(ILLIQUID_SPARSE_VOLUME)

    recent = bars[-rules.recent_sessions :]
    zero_recent = sum(1 for row in recent if float(row["volume"]) <= 0)
    if zero_recent > rules.max_zero_volume_days_recent:
        reasons.append(ILLIQUID_RECENT_ZERO)
    return reasons


def screen_survivor(
    bars: list[dict[str, Any]],
    *,
    trading_symbol: str,
    instrument_key: str,
    open_paper_symbols: set[str],
    rules: ScreenConfig = SCREEN_CONFIG,
) -> tuple[bool, str, dict[str, Any]]:
    detail: dict[str, Any] = {"shapes": []}
    closes = [float(row["close"]) for row in bars]
    highs = [float(row["high"]) for row in bars]
    lows = [float(row["low"]) for row in bars]
    volumes = [float(row["volume"]) for row in bars]

    sma_slow = sma(closes, rules.sma_slow)
    sma_slow_prev = sma_at(closes, rules.sma_slow, len(closes) - 2) if len(closes) >= 2 else None
    sma_fast = sma(closes, rules.sma_fast)
    atr_value = atr(highs, lows, closes, rules.atr_period)
    avg_volume = sma(volumes, rules.volume_avg_sessions)
    rsi_value = rsi(closes, rules.c2_rsi_period)
    detail.update(
        {
            "close": closes[-1] if closes else None,
            "sma_50": sma_slow,
            "sma_50_prev": sma_slow_prev,
            "sma_20": sma_fast,
            "atr_14": atr_value,
            "avg_volume_20": avg_volume,
            "rsi_14": rsi_value,
            "yesterday_high": highs[-2] if len(highs) >= 2 else None,
        }
    )
    enough = None not in (sma_slow, sma_slow_prev, sma_fast, atr_value, avg_volume)
    if not enough:
        return False, SCREEN_INSUFFICIENT, detail

    paper_hit = trading_symbol in open_paper_symbols or instrument_key in open_paper_symbols
    if paper_hit:
        detail["shapes"].append("open_paper_idea")

    s1 = closes[-1] > float(sma_slow) and float(sma_slow) >= float(sma_slow_prev)
    if s1:
        detail["shapes"].append("s1_shaped")

    yesterday_high = highs[-2]
    proximity = yesterday_high * (1.0 - rules.s2_proximity_pct / 100.0)
    s2 = closes[-1] > yesterday_high or closes[-1] >= proximity
    if s2:
        detail["shapes"].append("s2_shaped")

    c2 = bool(rules.c2_enabled and rsi_value is not None and rsi_value < rules.c2_rsi_stretch)
    if c2:
        detail["shapes"].append("c2_shaped")

    if detail["shapes"]:
        return True, "passed:" + ",".join(detail["shapes"]), detail
    return False, SCREEN_NO_SHAPE, detail


def _duplicate_keys(members: Iterable[dict[str, Any]]) -> set[str]:
    counts: Counter[str] = Counter(
        str(row.get("instrument_key") or "").strip() for row in members
    )
    return {key for key, count in counts.items() if key and count > 1}


def run_pipeline(
    store: Store,
    settings: Settings,
    *,
    as_of: date | None = None,
    open_paper_symbols: Iterable[str] | None = None,
    untrusted_corporate_actions: Iterable[str] | None = None,
    broken_rules: BrokenFilter = BROKEN_FILTER,
    liquidity_rules: LiquidityFilter = LIQUIDITY_FILTER,
    screen_rules: ScreenConfig = SCREEN_CONFIG,
    persist: bool = True,
) -> dict[str, Any]:
    started = to_ist_iso(now_ist())
    run_id = store.start_run("pipeline", "offline", started) if persist else None
    try:
        snapshot = store.latest_snapshot()
        if snapshot is None:
            raise PipelineError("No NSE cash snapshot is stored. Run instrument ingest first.")
        members = store.snapshot_members(snapshot["snapshot_id"])
        if not members:
            raise PipelineError("The latest cash snapshot has no members.")
        session = resolve_as_of(store, as_of)
        paper = {item.strip() for item in (open_paper_symbols or []) if item and item.strip()}
        untrusted = {
            item.strip() for item in (untrusted_corporate_actions or []) if item and item.strip()
        }
        duplicates = _duplicate_keys(members)
        outcomes: list[dict[str, Any]] = []

        for member in members:
            key = str(member.get("instrument_key") or "").strip()
            symbol = str(member.get("trading_symbol") or "").strip()
            bars = _closed_bars(store, key, session) if key else []
            gaps = store.gaps_for(key, INTERVAL_DAILY) if key else []
            broken_reasons = classify_broken(
                member,
                bars,
                gaps,
                as_of=session,
                duplicate_keys=duplicates,
                untrusted_corporate_actions=untrusted,
                rules=broken_rules,
            )
            if broken_reasons:
                outcomes.append(
                    {
                        "instrument_key": key,
                        "trading_symbol": symbol,
                        "stage": STAGE_BROKEN,
                        "reason": broken_reasons[0],
                        "reasons": broken_reasons,
                        "detail": {"last_bar": _bar_date(bars[-1]) if bars else None},
                    }
                )
                continue

            illiquid_reasons = classify_illiquid(bars, liquidity_rules)
            paper_hit = symbol in paper or key in paper
            if illiquid_reasons and not paper_hit:
                outcomes.append(
                    {
                        "instrument_key": key,
                        "trading_symbol": symbol,
                        "stage": STAGE_ILLIQUID,
                        "reason": illiquid_reasons[0],
                        "reasons": illiquid_reasons,
                        "detail": {
                            "last_close": float(bars[-1]["close"]),
                            "median_turnover_20": median(
                                [
                                    float(row["close"]) * float(row["volume"])
                                    for row in bars[-liquidity_rules.median_turnover_sessions :]
                                ]
                            ),
                        },
                    }
                )
                continue

            passed, reason, detail = screen_survivor(
                bars,
                trading_symbol=symbol,
                instrument_key=key,
                open_paper_symbols=paper,
                rules=screen_rules,
            )
            outcomes.append(
                {
                    "instrument_key": key,
                    "trading_symbol": symbol,
                    "stage": STAGE_PASSER if passed else STAGE_SCREEN_FAIL,
                    "reason": reason if passed else f"SCREEN_FAIL:{reason}",
                    "reasons": [reason] if passed else [f"SCREEN_FAIL:{reason}"],
                    "detail": detail,
                }
            )

        counts = {
            "cash_loaded": len(members),
            "broken_dropped": sum(1 for row in outcomes if row["stage"] == STAGE_BROKEN),
            "illiquid_dropped": sum(1 for row in outcomes if row["stage"] == STAGE_ILLIQUID),
            "survivors": sum(
                1 for row in outcomes if row["stage"] in {STAGE_SCREEN_FAIL, STAGE_PASSER}
            ),
            "screen_fail": sum(1 for row in outcomes if row["stage"] == STAGE_SCREEN_FAIL),
            "screen_passers": sum(1 for row in outcomes if row["stage"] == STAGE_PASSER),
            "full_evaluations": 0,
            "alerts_pushed": 0,
            "evaluations_logged": len(outcomes),
        }
        drop_counts: dict[str, dict[str, int]] = {
            STAGE_BROKEN: dict(
                Counter(row["reason"] for row in outcomes if row["stage"] == STAGE_BROKEN)
            ),
            STAGE_ILLIQUID: dict(
                Counter(row["reason"] for row in outcomes if row["stage"] == STAGE_ILLIQUID)
            ),
            STAGE_SCREEN_FAIL: dict(
                Counter(row["reason"] for row in outcomes if row["stage"] == STAGE_SCREEN_FAIL)
            ),
        }
        created_at = to_ist_iso(now_ist())
        pipeline_id = None
        point_path = None
        if persist:
            pipeline_id = store.insert_pipeline_run(
                {
                    "snapshot_id": snapshot["snapshot_id"],
                    "snapshot_date": snapshot["snapshot_date"],
                    "as_of_session": session.isoformat(),
                    "broken_filter_version": broken_rules.version,
                    "liquidity_filter_version": liquidity_rules.version,
                    "screen_version": screen_rules.version,
                    "cash_count": counts["cash_loaded"],
                    "broken_count": counts["broken_dropped"],
                    "illiquid_count": counts["illiquid_dropped"],
                    "survivor_count": counts["survivors"],
                    "screen_fail_count": counts["screen_fail"],
                    "passer_count": counts["screen_passers"],
                    "point_in_time_path": None,
                    "created_at": created_at,
                },
                outcomes,
            )
            point_path = write_point_in_time_file(
                settings,
                pipeline_id=pipeline_id,
                snapshot=snapshot,
                as_of=session,
                counts=counts,
                drop_counts=drop_counts,
                outcomes=outcomes,
                versions=versions_payload(broken_rules, liquidity_rules, screen_rules),
                created_at=created_at,
            )
            store.set_pipeline_path(pipeline_id, str(point_path))
        result = {
            "pipeline_id": pipeline_id,
            "snapshot_id": snapshot["snapshot_id"],
            "snapshot_date": snapshot["snapshot_date"],
            "as_of_session": session.isoformat(),
            "versions": {
                "broken": broken_rules.version,
                "liquidity": liquidity_rules.version,
                "screen": screen_rules.version,
            },
            "counts": counts,
            "drop_counts": drop_counts,
            "point_in_time_path": str(point_path) if point_path else None,
            "reject_sample": sample_rejects(outcomes),
            "passers": [
                row["trading_symbol"] for row in outcomes if row["stage"] == STAGE_PASSER
            ],
            "outcomes": outcomes,
            "orders": "disabled",
        }
        if persist and run_id is not None:
            store.finish_run(run_id, "ok", to_ist_iso(now_ist()), json_detail(result["counts"]))
        return result
    except Exception as exc:
        if persist and run_id is not None:
            store.finish_run(run_id, "error", to_ist_iso(now_ist()), type(exc).__name__)
        raise


def sample_rejects(outcomes: list[dict[str, Any]], per_stage: int = 5) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in outcomes:
        if row["stage"] == STAGE_PASSER:
            continue
        bucket = grouped[row["stage"]]
        if len(bucket) >= per_stage:
            continue
        bucket.append(
            {
                "trading_symbol": row["trading_symbol"],
                "instrument_key": row["instrument_key"],
                "reason": row["reason"],
                "reasons": row["reasons"],
            }
        )
    return dict(grouped)


def write_point_in_time_file(
    settings: Settings,
    *,
    pipeline_id: int,
    snapshot: dict[str, Any],
    as_of: date,
    counts: dict[str, int],
    drop_counts: dict[str, dict[str, int]],
    outcomes: list[dict[str, Any]],
    versions: dict[str, Any],
    created_at: str,
) -> Path:
    directory = settings.data_dir / "universe"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"pipeline-{as_of.isoformat()}-{pipeline_id}.json"
    payload = {
        "pipeline_id": pipeline_id,
        "snapshot_id": snapshot["snapshot_id"],
        "snapshot_date": snapshot["snapshot_date"],
        "as_of_session": as_of.isoformat(),
        "source": snapshot.get("source"),
        "created_at": created_at,
        "versions": versions,
        "counts": counts,
        "drop_counts": drop_counts,
        "cash_symbols": snapshot.get("symbols") or [],
        "survivors": [
            row["trading_symbol"]
            for row in outcomes
            if row["stage"] in {STAGE_SCREEN_FAIL, STAGE_PASSER}
        ],
        "passers": [
            row["trading_symbol"] for row in outcomes if row["stage"] == STAGE_PASSER
        ],
        "outcomes": [
            {
                "instrument_key": row["instrument_key"],
                "trading_symbol": row["trading_symbol"],
                "stage": row["stage"],
                "reason": row["reason"],
                "reasons": row["reasons"],
            }
            for row in outcomes
        ],
        "note": "Point-in-time universe funnel. Research record only. No orders.",
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    latest = directory / "pipeline-latest.json"
    latest.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path
