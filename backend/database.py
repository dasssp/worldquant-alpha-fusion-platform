from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha1
from pathlib import Path
from typing import Any, Dict, Iterable, List

from .domain import statuses


def utc_now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


class FusionDB:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS templates (
                    template_id TEXT PRIMARY KEY,
                    template_version TEXT NOT NULL,
                    pattern_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alpha_candidates (
                    candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    expression TEXT NOT NULL,
                    expression_hash TEXT NOT NULL UNIQUE,
                    template_id TEXT NOT NULL,
                    template_version TEXT NOT NULL,
                    pattern_id TEXT NOT NULL,
                    source_mode TEXT NOT NULL DEFAULT 'template',
                    source_ref TEXT NOT NULL DEFAULT '',
                    batch_id TEXT NOT NULL DEFAULT '',
                    round_no INTEGER NOT NULL DEFAULT 1,
                    promoted_from_round INTEGER NOT NULL DEFAULT 0,
                    field_slots_json TEXT NOT NULL,
                    settings_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reject_reason TEXT NOT NULL DEFAULT '',
                    parent_candidate_id INTEGER,
                    stage TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_alpha_candidates_status
                ON alpha_candidates(status);

                CREATE TABLE IF NOT EXISTS simulation_jobs (
                    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mode TEXT NOT NULL,
                    candidate_ids_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    external_job_ref TEXT NOT NULL DEFAULT '',
                    progress_url TEXT NOT NULL DEFAULT '',
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS backtest_results (
                    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL,
                    brain_alpha_id TEXT NOT NULL DEFAULT '',
                    sharpe REAL,
                    fitness REAL,
                    turnover REAL,
                    margin REAL,
                    returns REAL,
                    drawdown REAL,
                    self_correlation REAL,
                    production_correlation REAL,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_backtest_results_candidate
                ON backtest_results(candidate_id);

                CREATE TABLE IF NOT EXISTS repair_queue (
                    repair_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    action_plan_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS submission_checks (
                    check_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL,
                    check_status TEXT NOT NULL,
                    self_correlation REAL,
                    production_correlation REAL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS submission_feedback (
                    feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL,
                    submitted INTEGER NOT NULL,
                    performance_delta REAL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS round_runs (
                    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    round_no INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            # Backward-compatible column migration for existing DB files
            self._ensure_column(conn, "alpha_candidates", "source_mode TEXT NOT NULL DEFAULT 'template'")
            self._ensure_column(conn, "alpha_candidates", "source_ref TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "alpha_candidates", "batch_id TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "alpha_candidates", "round_no INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "alpha_candidates", "promoted_from_round INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "backtest_results", "dry_run INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "alpha_candidates", "queue_priority INTEGER NOT NULL DEFAULT 0")
            # One-time: mark existing simulated results (brain_alpha_id starts with "DRY") as dry_run=1
            conn.execute("UPDATE backtest_results SET dry_run = 1 WHERE dry_run = 0 AND brain_alpha_id LIKE 'DRY%'")

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column_def: str) -> None:
        col_name = column_def.split()[0]
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        existing = {r[1] for r in rows}
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column_def}")

    def upsert_templates(self, templates: Iterable[Dict[str, Any]]) -> None:
        now = utc_now()
        with self.connect() as conn:
            for t in templates:
                conn.execute(
                    """
                    INSERT INTO templates (
                        template_id, template_version, pattern_id, category, payload_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(template_id) DO UPDATE SET
                        template_version=excluded.template_version,
                        pattern_id=excluded.pattern_id,
                        category=excluded.category,
                        payload_json=excluded.payload_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        t["template_id"],
                        t["template_version"],
                        t["pattern_id"],
                        t["category"],
                        json.dumps(t, ensure_ascii=False),
                        now,
                        now,
                    ),
                )

    def list_templates(self) -> List[sqlite3.Row]:
        with self.connect() as conn:
            cur = conn.execute(
                "SELECT template_id, template_version, pattern_id, category FROM templates ORDER BY template_id"
            )
            return cur.fetchall()

    def get_template_payload(self, template_id: str) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM templates WHERE template_id = ?",
                (template_id,),
            ).fetchone()
        if not row:
            raise ValueError(f"template not found: {template_id}")
        return json.loads(row["payload_json"])

    @staticmethod
    def _candidate_hash(expression: str, settings: Dict[str, Any]) -> str:
        canonical_settings = json.dumps(settings or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha1(f"{expression}|{canonical_settings}".encode("utf-8")).hexdigest()

    def insert_candidates(self, rows: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        inserted = 0
        duplicated = 0
        inserted_ids: List[int] = []
        now = utc_now()
        with self.connect() as conn:
            for row in rows:
                settings = row.get("settings") or {}
                expression_hash = self._candidate_hash(row["expression"], settings)
                try:
                    cur = conn.execute(
                        """
                        INSERT INTO alpha_candidates (
                            expression, expression_hash, template_id, template_version, pattern_id,
                            source_mode, source_ref, batch_id,
                            round_no, promoted_from_round,
                            field_slots_json, settings_json, status, reject_reason, parent_candidate_id,
                            stage, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["expression"],
                            expression_hash,
                            row["template_id"],
                            row["template_version"],
                            row["pattern_id"],
                            row.get("source_mode", "template"),
                            row.get("source_ref", ""),
                            row.get("batch_id", ""),
                            row.get("round_no", 1),
                            row.get("promoted_from_round", 0),
                            json.dumps(row["field_slots"], ensure_ascii=False),
                            json.dumps(settings, ensure_ascii=False),
                            row.get("status", statuses.GENERATED),
                            row.get("reject_reason", ""),
                            row.get("parent_candidate_id"),
                            row.get("stage", "first_order"),
                            now,
                            now,
                        ),
                    )
                    inserted += 1
                    inserted_ids.append(int(cur.lastrowid))
                except sqlite3.IntegrityError:
                    duplicated += 1
        return {"inserted": inserted, "duplicated": duplicated, "inserted_ids": inserted_ids}

    def update_candidate_status(self, candidate_ids: Iterable[int], status: str, reason: str = "") -> None:
        ids = list(candidate_ids)
        if not ids:
            return
        now = utc_now()
        placeholders = ",".join(["?"] * len(ids))
        with self.connect() as conn:
            conn.execute(
                f"""
                UPDATE alpha_candidates
                SET status = ?, reject_reason = ?, updated_at = ?
                WHERE candidate_id IN ({placeholders})
                """,
                [status, reason, now] + ids,
            )

    def fetch_candidates_by_status(self, status: str, limit: int = 200) -> List[sqlite3.Row]:
        with self.connect() as conn:
            cur = conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ?
                ORDER BY queue_priority ASC, candidate_id ASC
                LIMIT ?
                """,
                (status, limit),
            )
            return cur.fetchall()

    def fetch_candidates_by_status_batch(self, status: str, batch_id: str, limit: int = 500) -> List[sqlite3.Row]:
        with self.connect() as conn:
            cur = conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND batch_id = ?
                ORDER BY queue_priority ASC, candidate_id ASC
                LIMIT ?
                """,
                (status, batch_id, limit),
            )
            return cur.fetchall()

    def list_recent_batches(self, limit: int = 30) -> List[str]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT batch_id
                FROM alpha_candidates
                WHERE COALESCE(batch_id, '') != ''
                GROUP BY batch_id
                ORDER BY MAX(candidate_id) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [str(r["batch_id"]) for r in rows]

    def fetch_candidates_by_round_status(self, round_no: int, status: str, limit: int = 500) -> List[sqlite3.Row]:
        with self.connect() as conn:
            cur = conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE round_no = ? AND status = ?
                ORDER BY queue_priority ASC, candidate_id ASC
                LIMIT ?
                """,
                (round_no, status, limit),
            )
            return cur.fetchall()

    def queue_simulation_job(self, mode: str, candidate_ids: List[int]) -> int:
        now = utc_now()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO simulation_jobs (
                    mode, candidate_ids_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (mode, json.dumps(candidate_ids), statuses.QUEUED, now, now),
            )
            return int(cur.lastrowid)

    def list_simulation_jobs(self, limit: int = 100) -> List[sqlite3.Row]:
        with self.connect() as conn:
            cur = conn.execute(
                """
                SELECT *
                FROM simulation_jobs
                ORDER BY job_id DESC
                LIMIT ?
                """,
                (limit,),
            )
            return cur.fetchall()

    def upsert_backtest_result(self, candidate_id: int, payload: Dict[str, Any], status: str = "completed", dry_run: bool = True) -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO backtest_results (
                    candidate_id, brain_alpha_id, sharpe, fitness, turnover, margin, returns, drawdown,
                    self_correlation, production_correlation, status, dry_run, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate_id,
                    payload.get("brain_alpha_id", ""),
                    payload.get("sharpe"),
                    payload.get("fitness"),
                    payload.get("turnover"),
                    payload.get("margin"),
                    payload.get("returns"),
                    payload.get("drawdown"),
                    payload.get("self_correlation"),
                    payload.get("production_correlation"),
                    status,
                    1 if dry_run else 0,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def latest_result_for_candidate(self, candidate_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM backtest_results
                WHERE candidate_id = ?
                ORDER BY result_id DESC
                LIMIT 1
                """,
                (candidate_id,),
            ).fetchone()

    def list_backtest_results(self, limit: int = 500) -> List[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM backtest_results
                ORDER BY result_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def insert_repair_item(self, candidate_id: int, reason: str, action_plan: List[str], status: str = "pending") -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO repair_queue (
                    candidate_id, reason, action_plan_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate_id,
                    reason,
                    json.dumps(action_plan, ensure_ascii=False),
                    status,
                    now,
                    now,
                ),
            )

    def list_repair_queue(self, limit: int = 300) -> List[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM repair_queue
                ORDER BY repair_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def insert_submission_check(
        self,
        candidate_id: int,
        check_status: str,
        self_correlation: float | None,
        production_correlation: float | None,
        payload: Dict[str, Any],
    ) -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO submission_checks (
                    candidate_id, check_status, self_correlation, production_correlation, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate_id,
                    check_status,
                    self_correlation,
                    production_correlation,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )

    def list_submission_checks(self, limit: int = 300) -> List[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM submission_checks
                ORDER BY check_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def list_check_ready_candidates(self, limit: int = 200) -> List[sqlite3.Row]:
        return self.fetch_candidates_by_status(statuses.CHECK_READY, limit=limit)

    def list_repair_needed_candidates(self, limit: int = 200) -> List[sqlite3.Row]:
        return self.fetch_candidates_by_status(statuses.REPAIR_NEEDED, limit=limit)

    def summary_counts(self) -> Dict[str, int]:
        with self.connect() as conn:
            data = {}
            for table in (
                "templates",
                "alpha_candidates",
                "simulation_jobs",
                "backtest_results",
                "repair_queue",
                "submission_checks",
            ):
                row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}").fetchone()
                data[table] = int(row["cnt"])
            return data

    def candidate_status_counts(self) -> Dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS cnt
                FROM alpha_candidates
                GROUP BY status
                """
            ).fetchall()
        return {r["status"]: int(r["cnt"]) for r in rows}

    def rejected_reason_counts(self) -> Dict[str, int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT reject_reason, COUNT(*) AS cnt
                FROM alpha_candidates
                WHERE COALESCE(reject_reason, '') != ''
                GROUP BY reject_reason
                ORDER BY cnt DESC
                """
            ).fetchall()
        return {r["reject_reason"]: int(r["cnt"]) for r in rows}

    def latest_results_view(self, limit: int = 500, exclude_dry_run: bool = False, batch_id: str = "") -> List[sqlite3.Row]:
        with self.connect() as conn:
            dry_filter = "AND r.dry_run = 0" if exclude_dry_run else ""
            batch_filter = "AND c.batch_id = ?" if batch_id else ""
            params: List[Any] = []
            if batch_id:
                params.append(batch_id)
            params.append(limit)
            rows = conn.execute(
                f"""
                WITH latest AS (
                    SELECT candidate_id, MAX(result_id) AS max_result_id
                    FROM backtest_results
                    GROUP BY candidate_id
                )
                SELECT
                    c.candidate_id,
                    c.template_id,
                    c.pattern_id,
                    c.status AS candidate_status,
                    c.round_no,
                    c.batch_id,
                    c.promoted_from_round,
                    c.expression,
                    r.result_id,
                    r.brain_alpha_id,
                    r.sharpe,
                    r.fitness,
                    r.turnover,
                    r.margin,
                    r.returns,
                    r.drawdown,
                    r.self_correlation,
                    r.production_correlation,
                    r.status AS result_status,
                    r.dry_run,
                    r.created_at AS result_created_at
                FROM latest l
                JOIN backtest_results r ON r.result_id = l.max_result_id {dry_filter}
                JOIN alpha_candidates c ON c.candidate_id = l.candidate_id
                WHERE 1=1 {batch_filter}
                ORDER BY r.result_id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return rows

    def latest_results_by_round(self, round_no: int, limit: int = 1000, batch_id: str = "", exclude_dry_run: bool = False) -> List[sqlite3.Row]:
        with self.connect() as conn:
            dry_filter = "AND r.dry_run = 0" if exclude_dry_run else ""
            sql = f"""
                WITH latest AS (
                    SELECT candidate_id, MAX(result_id) AS max_result_id
                    FROM backtest_results
                    GROUP BY candidate_id
                )
                SELECT
                    c.candidate_id,
                    c.template_id,
                    c.pattern_id,
                    c.status AS candidate_status,
                    c.round_no,
                    c.batch_id,
                    c.promoted_from_round,
                    c.expression,
                    r.result_id,
                    r.brain_alpha_id,
                    r.sharpe,
                    r.fitness,
                    r.turnover,
                    r.margin,
                    r.returns,
                    r.drawdown,
                    r.self_correlation,
                    r.production_correlation,
                    r.status AS result_status,
                    r.dry_run,
                    r.created_at AS result_created_at
                FROM latest l
                JOIN backtest_results r ON r.result_id = l.max_result_id {dry_filter}
                JOIN alpha_candidates c ON c.candidate_id = l.candidate_id
                WHERE c.round_no = ?
            """
            params: List[Any] = [round_no]
            if batch_id:
                sql += " AND c.batch_id = ?"
                params.append(batch_id)
            sql += """
                ORDER BY r.result_id DESC
                LIMIT ?
            """
            params.append(limit)
            rows = conn.execute(sql, tuple(params)).fetchall()
        return rows

    def update_candidates_status_by_ids(self, candidate_ids: List[int], status: str, reason: str = "") -> int:
        if not candidate_ids:
            return 0
        now = utc_now()
        placeholders = ",".join(["?"] * len(candidate_ids))
        with self.connect() as conn:
            cur = conn.execute(
                f"""
                UPDATE alpha_candidates
                SET status = ?, reject_reason = ?, updated_at = ?
                WHERE candidate_id IN ({placeholders})
                """,
                [status, reason, now] + candidate_ids,
            )
        return cur.rowcount

    def latest_submission_check_by_candidate(self, candidate_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM submission_checks
                WHERE candidate_id = ?
                ORDER BY check_id DESC
                LIMIT 1
                """,
                (candidate_id,),
            ).fetchone()

    def insert_round_run_log(self, round_no: int, action: str, params: Dict[str, Any], result: Dict[str, Any]) -> int:
        now = utc_now()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO round_runs (round_no, action, params_json, result_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    round_no,
                    action,
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False),
                    now,
                ),
            )
            return int(cur.lastrowid)

    def list_round_run_logs(self, limit: int = 200) -> List[sqlite3.Row]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM round_runs
                ORDER BY run_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return rows

    def get_queue(self, status: str = "", batch_id: str = "", limit: int = 500) -> List[sqlite3.Row]:
        """Return queued/running candidates with queue position."""
        with self.connect() as conn:
            where = "WHERE status IN ('queued', 'running')"
            params: List[Any] = []
            if status:
                where += " AND status = ?"
                params.append(status)
            if batch_id:
                where += " AND batch_id = ?"
                params.append(batch_id)
            params.append(limit)
            return conn.execute(
                f"""
                SELECT candidate_id, expression, template_id, batch_id, round_no, status,
                       queue_priority, created_at, updated_at,
                       ROW_NUMBER() OVER (ORDER BY queue_priority ASC, candidate_id ASC) AS position
                FROM alpha_candidates
                {where}
                ORDER BY queue_priority ASC, candidate_id ASC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()

    def bump_queue_priority(self, candidate_ids: List[int]) -> int:
        """Bump candidates to top of queue (set priority below current min)."""
        if not candidate_ids:
            return 0
        ids = [int(x) for x in candidate_ids if int(x) > 0]
        if not ids:
            return 0
        placeholders = ",".join(["?"] * len(ids))
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MIN(queue_priority), 0) FROM alpha_candidates WHERE status IN ('queued', 'running')"
            ).fetchone()
            min_pri = int(row[0]) if row else 0
            new_pri = min_pri - 1
            cur = conn.execute(
                f"UPDATE alpha_candidates SET queue_priority = ?, updated_at = ? WHERE candidate_id IN ({placeholders})",
                [new_pri, utc_now()] + ids,
            )
        return cur.rowcount
