from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator


SCHEMA = """
CREATE TABLE IF NOT EXISTS instruments (
    instrument_key TEXT PRIMARY KEY,
    trading_symbol TEXT NOT NULL,
    name TEXT,
    isin TEXT,
    exchange TEXT NOT NULL,
    segment TEXT NOT NULL,
    instrument_type TEXT NOT NULL,
    lot_size REAL,
    tick_size REAL,
    security_type TEXT,
    source TEXT NOT NULL,
    as_of TEXT NOT NULL,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS universe_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_date TEXT NOT NULL,
    source TEXT NOT NULL,
    source_file_time TEXT,
    raw_count INTEGER NOT NULL,
    kept_count INTEGER NOT NULL,
    dropped_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS universe_snapshot_members (
    snapshot_id INTEGER NOT NULL,
    instrument_key TEXT NOT NULL,
    trading_symbol TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, instrument_key),
    FOREIGN KEY (snapshot_id) REFERENCES universe_snapshots(snapshot_id)
);

CREATE TABLE IF NOT EXISTS universe_load_drops (
    drop_id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL,
    instrument_key TEXT,
    trading_symbol TEXT,
    reason TEXT NOT NULL,
    FOREIGN KEY (snapshot_id) REFERENCES universe_snapshots(snapshot_id)
);

CREATE TABLE IF NOT EXISTS candles (
    instrument_key TEXT NOT NULL,
    interval TEXT NOT NULL,
    bar_start TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    open_interest REAL,
    source TEXT NOT NULL,
    as_of TEXT NOT NULL,
    freshness TEXT NOT NULL,
    PRIMARY KEY (instrument_key, interval, bar_start, source)
);

CREATE TABLE IF NOT EXISTS candle_gaps (
    instrument_key TEXT NOT NULL,
    interval TEXT NOT NULL,
    missing_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    marked_at TEXT NOT NULL,
    PRIMARY KEY (instrument_key, interval, missing_date)
);

CREATE TABLE IF NOT EXISTS history_freshness (
    instrument_key TEXT NOT NULL,
    interval TEXT NOT NULL,
    last_bar_date TEXT,
    first_bar_date TEXT,
    bar_count INTEGER NOT NULL,
    gap_count INTEGER NOT NULL,
    source TEXT NOT NULL,
    as_of TEXT NOT NULL,
    freshness TEXT NOT NULL,
    complete INTEGER NOT NULL,
    PRIMARY KEY (instrument_key, interval)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    pipeline_id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL,
    snapshot_date TEXT NOT NULL,
    as_of_session TEXT NOT NULL,
    broken_filter_version TEXT NOT NULL,
    liquidity_filter_version TEXT NOT NULL,
    screen_version TEXT NOT NULL,
    cash_count INTEGER NOT NULL,
    broken_count INTEGER NOT NULL,
    illiquid_count INTEGER NOT NULL,
    survivor_count INTEGER NOT NULL,
    screen_fail_count INTEGER NOT NULL,
    passer_count INTEGER NOT NULL,
    point_in_time_path TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (snapshot_id) REFERENCES universe_snapshots(snapshot_id)
);

CREATE TABLE IF NOT EXISTS pipeline_outcomes (
    pipeline_id INTEGER NOT NULL,
    instrument_key TEXT NOT NULL,
    trading_symbol TEXT NOT NULL,
    stage TEXT NOT NULL,
    reason TEXT NOT NULL,
    reasons TEXT NOT NULL,
    detail TEXT,
    PRIMARY KEY (pipeline_id, instrument_key),
    FOREIGN KEY (pipeline_id) REFERENCES pipeline_runs(pipeline_id)
);

CREATE TABLE IF NOT EXISTS strategy_runs (
    strategy_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_id INTEGER,
    as_of_session TEXT NOT NULL,
    through_session TEXT,
    mode TEXT NOT NULL,
    versions TEXT NOT NULL,
    counts TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    evaluation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_run_id INTEGER NOT NULL,
    as_of_session TEXT NOT NULL,
    instrument_key TEXT,
    trading_symbol TEXT,
    stage TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    alert_eligible INTEGER NOT NULL,
    phone_alert INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (strategy_run_id) REFERENCES strategy_runs(strategy_run_id)
);

CREATE TABLE IF NOT EXISTS paper_ideas (
    idea_id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER,
    strategy_run_id INTEGER,
    strategy_id TEXT NOT NULL,
    strategy_version TEXT,
    parent_strategy_id TEXT,
    trading_symbol TEXT NOT NULL,
    instrument_key TEXT NOT NULL,
    signal_session TEXT NOT NULL,
    status TEXT NOT NULL,
    side TEXT NOT NULL,
    planned_entry REAL,
    stop REAL,
    t1 REAL,
    horizon_days INTEGER,
    fill_session TEXT,
    fill_price REAL,
    quantity REAL,
    exit_session TEXT,
    exit_price REAL,
    outcome TEXT,
    outcome_reason TEXT,
    pnl_after_costs REAL,
    r_multiple REAL,
    holding_days INTEGER,
    payload TEXT NOT NULL,
    FOREIGN KEY (evaluation_id) REFERENCES evaluations(evaluation_id)
);

CREATE TABLE IF NOT EXISTS live_sessions (
    session_date TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    feed_mode TEXT NOT NULL,
    subscribe_mode TEXT NOT NULL,
    subscribed_count INTEGER NOT NULL,
    reconnects INTEGER NOT NULL,
    stale_symbol_count INTEGER NOT NULL,
    host_sleep INTEGER NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    last_tick_at TEXT,
    last_heartbeat_at TEXT,
    incomplete_reasons TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS feed_symbol_health (
    session_date TEXT NOT NULL,
    instrument_key TEXT NOT NULL,
    trading_symbol TEXT,
    last_tick_at TEXT,
    last_price REAL,
    tick_count INTEGER NOT NULL,
    stale INTEGER NOT NULL,
    unhealthy INTEGER NOT NULL,
    reason TEXT,
    PRIMARY KEY (session_date, instrument_key)
);

CREATE TABLE IF NOT EXISTS feed_incidents (
    incident_id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_date TEXT NOT NULL,
    kind TEXT NOT NULL,
    instrument_key TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_scorecards (
    scorecard_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_session TEXT NOT NULL,
    session_status TEXT NOT NULL,
    payload TEXT NOT NULL,
    path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pairing_challenges (
    challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS paired_devices (
    device_id TEXT PRIMARY KEY,
    device_name TEXT NOT NULL,
    secret_hash TEXT NOT NULL,
    fcm_token TEXT,
    created_at TEXT NOT NULL,
    last_seen_at TEXT,
    revoked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notification_log (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of_session TEXT NOT NULL,
    evaluation_id INTEGER,
    symbol TEXT,
    strategy_id TEXT,
    dedupe_key TEXT NOT NULL,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,
    reason TEXT,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS host_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class Store:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def start_run(self, kind: str, mode: str, started_at: str) -> int:
        with self.session() as conn:
            cur = conn.execute(
                "INSERT INTO ingest_runs (kind, mode, started_at, status) VALUES (?, ?, ?, ?)",
                (kind, mode, started_at, "running"),
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, finished_at: str, detail: str | None = None) -> None:
        with self.session() as conn:
            conn.execute(
                "UPDATE ingest_runs SET status = ?, finished_at = ?, detail = ? WHERE run_id = ?",
                (status, finished_at, detail, run_id),
            )

    def replace_instruments(self, rows: Iterable[dict[str, Any]]) -> None:
        payload = list(rows)
        with self.session() as conn:
            conn.execute("DELETE FROM instruments")
            conn.executemany(
                """
                INSERT INTO instruments (
                    instrument_key, trading_symbol, name, isin, exchange, segment,
                    instrument_type, lot_size, tick_size, security_type, source, as_of, ingested_at
                ) VALUES (
                    :instrument_key, :trading_symbol, :name, :isin, :exchange, :segment,
                    :instrument_type, :lot_size, :tick_size, :security_type, :source, :as_of, :ingested_at
                )
                """,
                payload,
            )

    def insert_snapshot(
        self,
        snapshot: dict[str, Any],
        members: list[dict[str, Any]],
        drops: list[dict[str, Any]],
    ) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO universe_snapshots (
                    snapshot_date, source, source_file_time, raw_count, kept_count, dropped_count, created_at
                ) VALUES (
                    :snapshot_date, :source, :source_file_time, :raw_count, :kept_count, :dropped_count, :created_at
                )
                """,
                snapshot,
            )
            snapshot_id = int(cur.lastrowid)
            conn.executemany(
                """
                INSERT INTO universe_snapshot_members (snapshot_id, instrument_key, trading_symbol)
                VALUES (?, ?, ?)
                """,
                [(snapshot_id, row["instrument_key"], row["trading_symbol"]) for row in members],
            )
            conn.executemany(
                """
                INSERT INTO universe_load_drops (snapshot_id, instrument_key, trading_symbol, reason)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (
                        snapshot_id,
                        row.get("instrument_key"),
                        row.get("trading_symbol"),
                        row["reason"],
                    )
                    for row in drops
                ],
            )
            return snapshot_id

    def latest_snapshot(self) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM universe_snapshots ORDER BY snapshot_id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            snapshot = dict(row)
            members = conn.execute(
                """
                SELECT instrument_key, trading_symbol
                FROM universe_snapshot_members
                WHERE snapshot_id = ?
                ORDER BY trading_symbol
                """,
                (snapshot["snapshot_id"],),
            ).fetchall()
            drops = conn.execute(
                """
                SELECT reason, COUNT(*) AS count
                FROM universe_load_drops
                WHERE snapshot_id = ?
                GROUP BY reason
                ORDER BY reason
                """,
                (snapshot["snapshot_id"],),
            ).fetchall()
            snapshot["members"] = [dict(item) for item in members]
            snapshot["drop_counts"] = {item["reason"]: item["count"] for item in drops}
            snapshot["symbols"] = [item["trading_symbol"] for item in members]
            return snapshot

    def snapshot_members(self, snapshot_id: int | None = None) -> list[dict[str, Any]]:
        snapshot = self.latest_snapshot() if snapshot_id is None else None
        if snapshot_id is None:
            if snapshot is None:
                return []
            snapshot_id = snapshot["snapshot_id"]
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT m.instrument_key, m.trading_symbol, i.name, i.isin
                FROM universe_snapshot_members m
                LEFT JOIN instruments i ON i.instrument_key = m.instrument_key
                WHERE m.snapshot_id = ?
                ORDER BY m.trading_symbol
                """,
                (snapshot_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def upsert_candles(self, rows: Iterable[dict[str, Any]]) -> None:
        payload = list(rows)
        if not payload:
            return
        with self.session() as conn:
            conn.executemany(
                """
                INSERT INTO candles (
                    instrument_key, interval, bar_start, open, high, low, close, volume,
                    open_interest, source, as_of, freshness
                ) VALUES (
                    :instrument_key, :interval, :bar_start, :open, :high, :low, :close, :volume,
                    :open_interest, :source, :as_of, :freshness
                )
                ON CONFLICT(instrument_key, interval, bar_start, source) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    open_interest = excluded.open_interest,
                    as_of = excluded.as_of,
                    freshness = excluded.freshness
                """,
                payload,
            )

    def replace_gaps(self, instrument_key: str, interval: str, rows: list[dict[str, Any]]) -> None:
        with self.session() as conn:
            conn.execute(
                "DELETE FROM candle_gaps WHERE instrument_key = ? AND interval = ?",
                (instrument_key, interval),
            )
            if rows:
                conn.executemany(
                    """
                    INSERT INTO candle_gaps (instrument_key, interval, missing_date, reason, marked_at)
                    VALUES (:instrument_key, :interval, :missing_date, :reason, :marked_at)
                    """,
                    rows,
                )

    def upsert_freshness(self, row: dict[str, Any]) -> None:
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO history_freshness (
                    instrument_key, interval, last_bar_date, first_bar_date, bar_count, gap_count,
                    source, as_of, freshness, complete
                ) VALUES (
                    :instrument_key, :interval, :last_bar_date, :first_bar_date, :bar_count, :gap_count,
                    :source, :as_of, :freshness, :complete
                )
                ON CONFLICT(instrument_key, interval) DO UPDATE SET
                    last_bar_date = excluded.last_bar_date,
                    first_bar_date = excluded.first_bar_date,
                    bar_count = excluded.bar_count,
                    gap_count = excluded.gap_count,
                    source = excluded.source,
                    as_of = excluded.as_of,
                    freshness = excluded.freshness,
                    complete = excluded.complete
                """,
                row,
            )

    def gaps_for(self, instrument_key: str, interval: str) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT instrument_key, interval, missing_date, reason, marked_at
                FROM candle_gaps
                WHERE instrument_key = ? AND interval = ?
                ORDER BY missing_date
                """,
                (instrument_key, interval),
            ).fetchall()
            return [dict(row) for row in rows]

    def candles_for(self, instrument_key: str, interval: str) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM candles
                WHERE instrument_key = ? AND interval = ?
                ORDER BY bar_start
                """,
                (instrument_key, interval),
            ).fetchall()
            parsed = [dict(row) for row in rows]
            if interval != "1d":
                return parsed
            chosen: dict[str, dict[str, Any]] = {}
            for row in parsed:
                key = str(row["bar_start"])[:10]
                current = chosen.get(key)
                if current is None or _daily_source_rank(row) < _daily_source_rank(current):
                    chosen[key] = row
            return [chosen[key] for key in sorted(chosen)]

    def history_summary(self) -> dict[str, Any]:
        with self.session() as conn:
            symbols = conn.execute(
                "SELECT COUNT(*) AS n FROM history_freshness"
            ).fetchone()["n"]
            complete = conn.execute(
                "SELECT COUNT(*) AS n FROM history_freshness WHERE complete = 1"
            ).fetchone()["n"]
            gaps = conn.execute(
                "SELECT COUNT(*) AS n FROM candle_gaps WHERE interval = '1d'"
            ).fetchone()["n"]
            bars = conn.execute(
                "SELECT COUNT(*) AS n FROM candles WHERE interval = '1d'"
            ).fetchone()["n"]
            latest = conn.execute(
                "SELECT MAX(as_of) AS as_of FROM history_freshness"
            ).fetchone()["as_of"]
            freshness_rows = conn.execute(
                """
                SELECT instrument_key, interval, last_bar_date, bar_count, gap_count,
                       source, as_of, freshness, complete
                FROM history_freshness
                ORDER BY instrument_key
                """
            ).fetchall()
            return {
                "symbols_with_history": symbols,
                "symbols_complete": complete,
                "gap_marks": gaps,
                "bar_count": bars,
                "as_of": latest,
                "freshness": "delayed_rest" if symbols else None,
                "rows": [dict(row) for row in freshness_rows],
            }

    def instrument_count(self) -> int:
        with self.session() as conn:
            return int(conn.execute("SELECT COUNT(*) AS n FROM instruments").fetchone()["n"])

    def latest_run(self, kind: str | None = None) -> dict[str, Any] | None:
        with self.session() as conn:
            if kind:
                row = conn.execute(
                    "SELECT * FROM ingest_runs WHERE kind = ? ORDER BY run_id DESC LIMIT 1",
                    (kind,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM ingest_runs ORDER BY run_id DESC LIMIT 1"
                ).fetchone()
            return dict(row) if row else None

    def insert_pipeline_run(self, run: dict[str, Any], outcomes: list[dict[str, Any]]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO pipeline_runs (
                    snapshot_id, snapshot_date, as_of_session, broken_filter_version,
                    liquidity_filter_version, screen_version, cash_count, broken_count,
                    illiquid_count, survivor_count, screen_fail_count, passer_count,
                    point_in_time_path, created_at
                ) VALUES (
                    :snapshot_id, :snapshot_date, :as_of_session, :broken_filter_version,
                    :liquidity_filter_version, :screen_version, :cash_count, :broken_count,
                    :illiquid_count, :survivor_count, :screen_fail_count, :passer_count,
                    :point_in_time_path, :created_at
                )
                """,
                run,
            )
            pipeline_id = int(cur.lastrowid)
            conn.executemany(
                """
                INSERT INTO pipeline_outcomes (
                    pipeline_id, instrument_key, trading_symbol, stage, reason, reasons, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        pipeline_id,
                        row["instrument_key"],
                        row["trading_symbol"],
                        row["stage"],
                        row["reason"],
                        json.dumps(row.get("reasons") or [row["reason"]]),
                        json.dumps(row.get("detail") or {}, sort_keys=True),
                    )
                    for row in outcomes
                ],
            )
            return pipeline_id

    def set_pipeline_path(self, pipeline_id: int, path: str) -> None:
        with self.session() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET point_in_time_path = ? WHERE pipeline_id = ?",
                (path, pipeline_id),
            )

    def latest_pipeline(self) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM pipeline_runs ORDER BY pipeline_id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            pipeline = dict(row)
            outcomes = conn.execute(
                """
                SELECT instrument_key, trading_symbol, stage, reason, reasons, detail
                FROM pipeline_outcomes
                WHERE pipeline_id = ?
                ORDER BY trading_symbol
                """,
                (pipeline["pipeline_id"],),
            ).fetchall()
            parsed = []
            for item in outcomes:
                record = dict(item)
                record["reasons"] = json.loads(record["reasons"])
                record["detail"] = json.loads(record["detail"] or "{}")
                parsed.append(record)
            pipeline["outcomes"] = parsed
            pipeline["counts"] = {
                "cash_loaded": pipeline["cash_count"],
                "broken_dropped": pipeline["broken_count"],
                "illiquid_dropped": pipeline["illiquid_count"],
                "survivors": pipeline["survivor_count"],
                "screen_fail": pipeline["screen_fail_count"],
                "screen_passers": pipeline["passer_count"],
            }
            drop_counts: dict[str, dict[str, int]] = {}
            for item in parsed:
                if item["stage"] == "passer":
                    continue
                drop_counts.setdefault(item["stage"], {})
                drop_counts[item["stage"]][item["reason"]] = (
                    drop_counts[item["stage"]].get(item["reason"], 0) + 1
                )
            pipeline["drop_counts"] = drop_counts
            pipeline["passers"] = [
                item["trading_symbol"] for item in parsed if item["stage"] == "passer"
            ]
            pipeline["survivors"] = [
                item["trading_symbol"]
                for item in parsed
                if item["stage"] in {"screen_fail", "passer"}
            ]
            return pipeline

    def insert_strategy_run(self, run: dict[str, Any]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO strategy_runs (
                    pipeline_id, as_of_session, through_session, mode, versions, counts, created_at
                ) VALUES (
                    :pipeline_id, :as_of_session, :through_session, :mode, :versions, :counts, :created_at
                )
                """,
                run,
            )
            return int(cur.lastrowid)

    def insert_evaluations(self, strategy_run_id: int, rows: list[dict[str, Any]], created_at: str) -> list[int]:
        ids: list[int] = []
        with self.session() as conn:
            for row in rows:
                cur = conn.execute(
                    """
                    INSERT INTO evaluations (
                        strategy_run_id, as_of_session, instrument_key, trading_symbol, stage,
                        strategy_id, strategy_version, decision, reason, alert_eligible,
                        phone_alert, payload, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        strategy_run_id,
                        row["as_of_session"],
                        row.get("instrument_key"),
                        row.get("trading_symbol"),
                        row["stage"],
                        row["strategy_id"],
                        row.get("strategy_version"),
                        row["decision"],
                        row["reason"],
                        1 if row.get("alert_eligible") else 0,
                        1 if row.get("phone_alert") else 0,
                        json.dumps(row.get("payload") or {}, sort_keys=True),
                        created_at,
                    ),
                )
                ids.append(int(cur.lastrowid))
        return ids

    def insert_paper_idea(self, idea: dict[str, Any]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO paper_ideas (
                    evaluation_id, strategy_run_id, strategy_id, strategy_version, parent_strategy_id,
                    trading_symbol, instrument_key, signal_session, status, side, planned_entry,
                    stop, t1, horizon_days, fill_session, fill_price, quantity, exit_session,
                    exit_price, outcome, outcome_reason, pnl_after_costs, r_multiple, holding_days, payload
                ) VALUES (
                    :evaluation_id, :strategy_run_id, :strategy_id, :strategy_version, :parent_strategy_id,
                    :trading_symbol, :instrument_key, :signal_session, :status, :side, :planned_entry,
                    :stop, :t1, :horizon_days, :fill_session, :fill_price, :quantity, :exit_session,
                    :exit_price, :outcome, :outcome_reason, :pnl_after_costs, :r_multiple, :holding_days, :payload
                )
                """,
                {
                    **idea,
                    "payload": json.dumps(idea.get("payload") or {}, sort_keys=True)
                    if not isinstance(idea.get("payload"), str)
                    else idea.get("payload"),
                },
            )
            return int(cur.lastrowid)

    def update_paper_idea(self, idea_id: int, idea: dict[str, Any]) -> None:
        with self.session() as conn:
            conn.execute(
                """
                UPDATE paper_ideas SET
                    status = ?, fill_price = ?, quantity = ?, stop = ?, t1 = ?,
                    exit_session = ?, exit_price = ?, outcome = ?, outcome_reason = ?,
                    pnl_after_costs = ?, r_multiple = ?, holding_days = ?, payload = ?
                WHERE idea_id = ?
                """,
                (
                    idea["status"],
                    idea.get("fill_price"),
                    idea.get("quantity"),
                    idea.get("stop"),
                    idea.get("t1"),
                    idea.get("exit_session"),
                    idea.get("exit_price"),
                    idea.get("outcome"),
                    idea.get("outcome_reason"),
                    idea.get("pnl_after_costs"),
                    idea.get("r_multiple"),
                    idea.get("holding_days"),
                    json.dumps(idea.get("payload") or {}, sort_keys=True)
                    if not isinstance(idea.get("payload"), str)
                    else idea.get("payload"),
                    idea_id,
                ),
            )

    def open_paper_ideas(self) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM paper_ideas
                WHERE status IN ('PENDING_FILL', 'OPEN')
                ORDER BY idea_id
                """
            ).fetchall()
            return [self._parse_idea(row) for row in rows]

    def paper_ideas(self, strategy_run_id: int | None = None) -> list[dict[str, Any]]:
        with self.session() as conn:
            if strategy_run_id is None:
                rows = conn.execute("SELECT * FROM paper_ideas ORDER BY idea_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paper_ideas WHERE strategy_run_id = ? ORDER BY idea_id",
                    (strategy_run_id,),
                ).fetchall()
            return [self._parse_idea(row) for row in rows]

    def _parse_idea(self, row: sqlite3.Row) -> dict[str, Any]:
        idea = dict(row)
        idea["payload"] = json.loads(idea.get("payload") or "{}")
        return idea

    def evaluations_for_run(self, strategy_run_id: int) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM evaluations
                WHERE strategy_run_id = ?
                ORDER BY evaluation_id
                """,
                (strategy_run_id,),
            ).fetchall()
            parsed = []
            for row in rows:
                item = dict(row)
                item["payload"] = json.loads(item.get("payload") or "{}")
                item["alert_eligible"] = bool(item["alert_eligible"])
                item["phone_alert"] = bool(item["phone_alert"])
                parsed.append(item)
            return parsed

    def latest_strategy_run(self) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM strategy_runs ORDER BY strategy_run_id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            run = dict(row)
        run["versions"] = json.loads(run["versions"])
        run["counts"] = json.loads(run["counts"])
        run["evaluations"] = self.evaluations_for_run(run["strategy_run_id"])
        run["ideas"] = self.paper_ideas()
        return run

    def strategy_run(self, strategy_run_id: int) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM strategy_runs WHERE strategy_run_id = ?",
                (strategy_run_id,),
            ).fetchone()
            if row is None:
                return None
            run = dict(row)
        run["versions"] = json.loads(run["versions"])
        run["counts"] = json.loads(run["counts"])
        run["evaluations"] = self.evaluations_for_run(strategy_run_id)
        return run

    def dump_status(self) -> dict[str, Any]:
        snapshot = self.latest_snapshot()
        history = self.history_summary()
        pipeline = self.latest_pipeline()
        strategy_run = self.latest_strategy_run()
        if snapshot:
            snapshot = {
                key: snapshot[key]
                for key in (
                    "snapshot_id",
                    "snapshot_date",
                    "source",
                    "source_file_time",
                    "raw_count",
                    "kept_count",
                    "dropped_count",
                    "created_at",
                    "drop_counts",
                )
            }
        history_public = {key: history[key] for key in history if key != "rows"}
        pipeline_public = None
        if pipeline:
            pipeline_public = {
                "pipeline_id": pipeline["pipeline_id"],
                "snapshot_id": pipeline["snapshot_id"],
                "snapshot_date": pipeline["snapshot_date"],
                "as_of_session": pipeline["as_of_session"],
                "broken_filter_version": pipeline["broken_filter_version"],
                "liquidity_filter_version": pipeline["liquidity_filter_version"],
                "screen_version": pipeline["screen_version"],
                "counts": pipeline["counts"],
                "drop_counts": pipeline["drop_counts"],
                "point_in_time_path": pipeline["point_in_time_path"],
                "created_at": pipeline["created_at"],
            }
        strategy_public = None
        if strategy_run:
            strategy_public = {
                "strategy_run_id": strategy_run["strategy_run_id"],
                "as_of_session": strategy_run["as_of_session"],
                "through_session": strategy_run["through_session"],
                "mode": strategy_run["mode"],
                "versions": strategy_run["versions"],
                "counts": strategy_run["counts"],
                "created_at": strategy_run["created_at"],
            }
        live_session = self.latest_live_session()
        scorecard = self.latest_scorecard()
        return {
            "instrument_count": self.instrument_count(),
            "snapshot": snapshot,
            "history": history_public,
            "pipeline": pipeline_public,
            "strategy_run": strategy_public,
            "live_session": live_session,
            "scorecard": scorecard,
            "last_instrument_run": self.latest_run("instruments"),
            "last_history_run": self.latest_run("history"),
            "last_pipeline_run": self.latest_run("pipeline"),
            "last_strategy_run": self.latest_run("strategy"),
            "last_monitor_run": self.latest_run("monitor"),
            "last_after_close_run": self.latest_run("after_close"),
            "paired_device_count": len(self.paired_devices()),
            "notification_count": len(self.notifications_for()),
        }

    def upsert_live_session(self, row: dict[str, Any]) -> None:
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO live_sessions (
                    session_date, status, feed_mode, subscribe_mode, subscribed_count,
                    reconnects, stale_symbol_count, host_sleep, started_at, finished_at,
                    last_tick_at, last_heartbeat_at, incomplete_reasons, detail
                ) VALUES (
                    :session_date, :status, :feed_mode, :subscribe_mode, :subscribed_count,
                    :reconnects, :stale_symbol_count, :host_sleep, :started_at, :finished_at,
                    :last_tick_at, :last_heartbeat_at, :incomplete_reasons, :detail
                )
                ON CONFLICT(session_date) DO UPDATE SET
                    status = excluded.status,
                    feed_mode = excluded.feed_mode,
                    subscribe_mode = excluded.subscribe_mode,
                    subscribed_count = excluded.subscribed_count,
                    reconnects = excluded.reconnects,
                    stale_symbol_count = excluded.stale_symbol_count,
                    host_sleep = excluded.host_sleep,
                    started_at = excluded.started_at,
                    finished_at = excluded.finished_at,
                    last_tick_at = excluded.last_tick_at,
                    last_heartbeat_at = excluded.last_heartbeat_at,
                    incomplete_reasons = excluded.incomplete_reasons,
                    detail = excluded.detail
                """,
                {
                    **row,
                    "incomplete_reasons": json.dumps(row.get("incomplete_reasons") or [], sort_keys=True)
                    if not isinstance(row.get("incomplete_reasons"), str)
                    else row.get("incomplete_reasons"),
                    "detail": json.dumps(row.get("detail") or {}, sort_keys=True)
                    if not isinstance(row.get("detail"), str)
                    else row.get("detail"),
                    "host_sleep": 1 if row.get("host_sleep") else 0,
                },
            )

    def live_session(self, session_date: str) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM live_sessions WHERE session_date = ?",
                (session_date,),
            ).fetchone()
            return self._parse_live_session(row) if row else None

    def latest_live_session(self) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM live_sessions ORDER BY session_date DESC LIMIT 1"
            ).fetchone()
            return self._parse_live_session(row) if row else None

    def _parse_live_session(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["incomplete_reasons"] = json.loads(item.get("incomplete_reasons") or "[]")
        item["detail"] = json.loads(item.get("detail") or "{}")
        item["host_sleep"] = bool(item.get("host_sleep"))
        return item

    def replace_symbol_health(self, session_date: str, rows: list[dict[str, Any]]) -> None:
        with self.session() as conn:
            conn.execute("DELETE FROM feed_symbol_health WHERE session_date = ?", (session_date,))
            if rows:
                conn.executemany(
                    """
                    INSERT INTO feed_symbol_health (
                        session_date, instrument_key, trading_symbol, last_tick_at, last_price,
                        tick_count, stale, unhealthy, reason
                    ) VALUES (
                        :session_date, :instrument_key, :trading_symbol, :last_tick_at, :last_price,
                        :tick_count, :stale, :unhealthy, :reason
                    )
                    """,
                    [
                        {
                            **row,
                            "session_date": session_date,
                            "stale": 1 if row.get("stale") else 0,
                            "unhealthy": 1 if row.get("unhealthy") else 0,
                        }
                        for row in rows
                    ],
                )

    def symbol_health(self, session_date: str) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM feed_symbol_health
                WHERE session_date = ?
                ORDER BY trading_symbol
                """,
                (session_date,),
            ).fetchall()
            parsed = []
            for row in rows:
                item = dict(row)
                item["stale"] = bool(item["stale"])
                item["unhealthy"] = bool(item["unhealthy"])
                parsed.append(item)
            return parsed

    def insert_incident(self, row: dict[str, Any]) -> None:
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO feed_incidents (session_date, kind, instrument_key, detail, created_at)
                VALUES (:session_date, :kind, :instrument_key, :detail, :created_at)
                """,
                row,
            )

    def incidents_for(self, session_date: str) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM feed_incidents
                WHERE session_date = ?
                ORDER BY incident_id
                """,
                (session_date,),
            ).fetchall()
            return [dict(row) for row in rows]

    def insert_scorecard(self, row: dict[str, Any]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO daily_scorecards (as_of_session, session_status, payload, path, created_at)
                VALUES (:as_of_session, :session_status, :payload, :path, :created_at)
                """,
                {
                    **row,
                    "payload": json.dumps(row.get("payload") or {}, sort_keys=True)
                    if not isinstance(row.get("payload"), str)
                    else row.get("payload"),
                },
            )
            return int(cur.lastrowid)

    def latest_scorecard(self) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM daily_scorecards ORDER BY scorecard_id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["payload"] = json.loads(item.get("payload") or "{}")
            return item

    def scorecard_for(self, session_date: str) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                """
                SELECT * FROM daily_scorecards
                WHERE as_of_session = ?
                ORDER BY scorecard_id DESC LIMIT 1
                """,
                (session_date,),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["payload"] = json.loads(item.get("payload") or "{}")
            return item

    def append_gaps(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        with self.session() as conn:
            conn.executemany(
                """
                INSERT INTO candle_gaps (instrument_key, interval, missing_date, reason, marked_at)
                VALUES (:instrument_key, :interval, :missing_date, :reason, :marked_at)
                ON CONFLICT(instrument_key, interval, missing_date) DO UPDATE SET
                    reason = excluded.reason,
                    marked_at = excluded.marked_at
                """,
                rows,
            )

    def insert_pairing_challenge(self, row: dict[str, Any]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO pairing_challenges (code_hash, expires_at, used, created_at)
                VALUES (:code_hash, :expires_at, :used, :created_at)
                """,
                {**row, "used": 1 if row.get("used") else 0},
            )
            return int(cur.lastrowid)

    def unused_pairing_challenges(self) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM pairing_challenges
                WHERE used = 0
                ORDER BY challenge_id DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def mark_pairing_challenge_used(self, challenge_id: int) -> None:
        with self.session() as conn:
            conn.execute(
                "UPDATE pairing_challenges SET used = 1 WHERE challenge_id = ?",
                (challenge_id,),
            )

    def insert_paired_device(self, row: dict[str, Any]) -> None:
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO paired_devices (
                    device_id, device_name, secret_hash, fcm_token, created_at, last_seen_at, revoked
                ) VALUES (
                    :device_id, :device_name, :secret_hash, :fcm_token, :created_at, :last_seen_at, :revoked
                )
                """,
                {**row, "revoked": 1 if row.get("revoked") else 0},
            )

    def paired_devices(self, *, include_revoked: bool = False) -> list[dict[str, Any]]:
        with self.session() as conn:
            if include_revoked:
                rows = conn.execute("SELECT * FROM paired_devices ORDER BY created_at").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM paired_devices WHERE revoked = 0 ORDER BY created_at"
                ).fetchall()
            parsed = []
            for row in rows:
                item = dict(row)
                item["revoked"] = bool(item["revoked"])
                parsed.append(item)
            return parsed

    def device_by_secret_hash(self, secret_hash: str) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM paired_devices WHERE secret_hash = ? AND revoked = 0",
                (secret_hash,),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["revoked"] = bool(item["revoked"])
            return item

    def touch_device(self, device_id: str, last_seen_at: str, fcm_token: str | None = None) -> None:
        with self.session() as conn:
            if fcm_token is None:
                conn.execute(
                    "UPDATE paired_devices SET last_seen_at = ? WHERE device_id = ?",
                    (last_seen_at, device_id),
                )
            else:
                conn.execute(
                    "UPDATE paired_devices SET last_seen_at = ?, fcm_token = ? WHERE device_id = ?",
                    (last_seen_at, fcm_token, device_id),
                )

    def insert_notification(self, row: dict[str, Any]) -> int:
        with self.session() as conn:
            cur = conn.execute(
                """
                INSERT INTO notification_log (
                    as_of_session, evaluation_id, symbol, strategy_id, dedupe_key,
                    channel, status, reason, payload, created_at
                ) VALUES (
                    :as_of_session, :evaluation_id, :symbol, :strategy_id, :dedupe_key,
                    :channel, :status, :reason, :payload, :created_at
                )
                """,
                {
                    **row,
                    "payload": json.dumps(row.get("payload") or {}, sort_keys=True)
                    if not isinstance(row.get("payload"), str)
                    else row.get("payload"),
                },
            )
            return int(cur.lastrowid)

    def notifications_for(self, session_date: str | None = None) -> list[dict[str, Any]]:
        with self.session() as conn:
            if session_date is None:
                rows = conn.execute(
                    "SELECT * FROM notification_log ORDER BY notification_id"
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM notification_log
                    WHERE as_of_session = ?
                    ORDER BY notification_id
                    """,
                    (session_date,),
                ).fetchall()
            parsed = []
            for row in rows:
                item = dict(row)
                item["payload"] = json.loads(item.get("payload") or "{}")
                parsed.append(item)
            return parsed

    def sent_dedupe_keys(self, session_date: str | None = None) -> set[str]:
        sent_status = {"logged", "sent", "fcm_sent"}
        keys: set[str] = set()
        for row in self.notifications_for(session_date):
            if row.get("status") in sent_status:
                keys.add(str(row["dedupe_key"]))
        return keys

    def mark_evaluation_phone_alert(self, evaluation_id: int) -> None:
        with self.session() as conn:
            conn.execute(
                "UPDATE evaluations SET phone_alert = 1 WHERE evaluation_id = ?",
                (evaluation_id,),
            )

    def strategy_run_count(self) -> int:
        with self.session() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM strategy_runs").fetchone()
            return int(row["n"] if row is not None else 0)

    def strategy_run_for_session(self, session_date: str) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                """
                SELECT * FROM strategy_runs
                WHERE as_of_session = ?
                ORDER BY strategy_run_id DESC LIMIT 1
                """,
                (session_date,),
            ).fetchone()
            if row is None:
                return None
            run = dict(row)
        run["versions"] = json.loads(run["versions"])
        run["counts"] = json.loads(run["counts"])
        run["evaluations"] = self.evaluations_for_run(run["strategy_run_id"])
        return run

    def evaluation(self, evaluation_id: int) -> dict[str, Any] | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT * FROM evaluations WHERE evaluation_id = ?",
                (evaluation_id,),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["payload"] = json.loads(item.get("payload") or "{}")
            item["alert_eligible"] = bool(item["alert_eligible"])
            item["phone_alert"] = bool(item["phone_alert"])
            return item

    def host_setting(self, key: str, default: str | None = None) -> str | None:
        with self.session() as conn:
            row = conn.execute(
                "SELECT value FROM host_settings WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return default
            return str(row["value"])

    def set_host_setting(self, key: str, value: str) -> None:
        with self.session() as conn:
            conn.execute(
                """
                INSERT INTO host_settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def candles_for_session(self, instrument_key: str, interval: str, session_date: str) -> list[dict[str, Any]]:
        with self.session() as conn:
            rows = conn.execute(
                """
                SELECT * FROM candles
                WHERE instrument_key = ? AND interval = ? AND bar_start LIKE ?
                ORDER BY bar_start
                """,
                (instrument_key, interval, f"{session_date}%"),
            ).fetchall()
            return [dict(row) for row in rows]


def json_detail(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True)


def _daily_source_rank(row: dict[str, Any]) -> int:
    source = str(row.get("source") or "")
    freshness = str(row.get("freshness") or "")
    if source == "upstox" or freshness == "delayed_rest":
        return 0
    return 1
