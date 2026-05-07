from __future__ import annotations

import sqlite3
from typing import Any, Dict, Iterable, List

from backend.database import FusionDB
from backend.domain import statuses


class CandidateRepository:
    def __init__(self, db: FusionDB) -> None:
        self.db = db

    def insert_candidates(self, rows: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        return self.db.insert_candidates(rows)

    def update_status(self, candidate_ids: Iterable[int], status: str, reason: str = "") -> None:
        self.db.update_candidate_status(candidate_ids, status, reason=reason)

    def update_status_by_ids(self, candidate_ids: List[int], status: str, reason: str = "") -> int:
        return self.db.update_candidates_status_by_ids(candidate_ids, status, reason=reason)

    def fetch_by_status(self, status: str, limit: int = 200) -> List[sqlite3.Row]:
        return self.db.fetch_candidates_by_status(status, limit=limit)

    def fetch_by_status_batch(self, status: str, batch_id: str, limit: int = 500) -> List[sqlite3.Row]:
        return self.db.fetch_candidates_by_status_batch(status, batch_id=batch_id, limit=limit)

    def fetch_by_round_status(self, round_no: int, status: str, limit: int = 500) -> List[sqlite3.Row]:
        return self.db.fetch_candidates_by_round_status(round_no=round_no, status=status, limit=limit)

    def list_recent_batches(self, limit: int = 30) -> List[str]:
        return self.db.list_recent_batches(limit=limit)

    def status_counts(self) -> Dict[str, int]:
        return self.db.candidate_status_counts()

    def status_counts_for_batch_round(self, batch_id: str, round_no: int) -> Dict[str, int]:
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT status, COUNT(*) AS cnt
                FROM alpha_candidates
                WHERE batch_id = ? AND round_no = ?
                GROUP BY status
                """,
                (batch_id, round_no),
            ).fetchall()
        return {str(r["status"]): int(r["cnt"]) for r in rows}

    def count_by_batch(self, batch_id: str) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM alpha_candidates WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
        return int(row["cnt"] or 0) if row else 0

    def list_batch_candidates(
        self,
        batch_id: str,
        status: str | None = None,
        limit: int = 500,
    ) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            if status and status != "ALL":
                return conn.execute(
                    """
                    SELECT candidate_id, expression, template_id, pattern_id, source_mode, status, reject_reason, created_at
                    FROM alpha_candidates
                    WHERE batch_id = ? AND status = ?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (batch_id, status, limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT candidate_id, expression, template_id, pattern_id, source_mode, status, reject_reason, created_at
                FROM alpha_candidates
                WHERE batch_id = ?
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (batch_id, limit),
            ).fetchall()

    def generated_round_counts(self, batch_id: str = "") -> Dict[int, int]:
        with self.db.connect() as conn:
            if batch_id:
                rows = conn.execute(
                    """
                    SELECT round_no, COUNT(*) AS cnt
                    FROM alpha_candidates
                    WHERE batch_id = ? AND status = ?
                    GROUP BY round_no
                    ORDER BY round_no
                    """,
                    (batch_id, statuses.GENERATED),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT round_no, COUNT(*) AS cnt
                    FROM alpha_candidates
                    WHERE status = ?
                    GROUP BY round_no
                    ORDER BY round_no
                    """,
                    (statuses.GENERATED,),
                ).fetchall()
        return {int(r["round_no"]): int(r["cnt"]) for r in rows}

    def list_generated_round1(self, batch_id: str = "", limit: int = 2000) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            if batch_id:
                return conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status = ? AND round_no = 1 AND batch_id = ?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (statuses.GENERATED, batch_id, limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND round_no = 1
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (statuses.GENERATED, limit),
            ).fetchall()

    def list_generated_by_batch_any_round(self, batch_id: str, limit: int = 2000) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND batch_id = ?
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (statuses.GENERATED, batch_id, limit),
            ).fetchall()

    def list_queued_round1(self, batch_id: str = "", limit: int = 2000) -> List[sqlite3.Row]:
        """Return queued candidates at round_no=1 for Stage1 prefilter scanning."""
        with self.db.connect() as conn:
            if batch_id:
                return conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status = ? AND round_no = 1 AND batch_id = ?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (statuses.QUEUED, batch_id, limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND round_no = 1
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (statuses.QUEUED, limit),
            ).fetchall()

    def list_stage1_prefiltered(self, batch_id: str = "", limit: int = 2000) -> List[sqlite3.Row]:
        """Return candidates that passed stage1 prefilter, ready for pruning."""
        with self.db.connect() as conn:
            if batch_id:
                return conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status = ? AND round_no = 1 AND batch_id = ?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (statuses.STAGE1_PREFILTERED, batch_id, limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND round_no = 1
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (statuses.STAGE1_PREFILTERED, limit),
            ).fetchall()

    def list_stage1_ready(self, batch_id: str = "", limit: int = 300) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            if batch_id:
                return conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status = ? AND round_no = 1 AND batch_id = ?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (statuses.STAGE1_READY, batch_id, limit),
                ).fetchall()
            return conn.execute(
                """
                SELECT *
                FROM alpha_candidates
                WHERE status = ? AND round_no = 1
                ORDER BY candidate_id DESC
                LIMIT ?
                """,
                (statuses.STAGE1_READY, limit),
            ).fetchall()

    def list_existing_ids(self, candidate_ids: List[int]) -> List[int]:
        ids = [int(x) for x in candidate_ids if int(x) > 0]
        if not ids:
            return []
        placeholders = ",".join(["?"] * len(ids))
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT candidate_id
                FROM alpha_candidates
                WHERE candidate_id IN ({placeholders})
                """,
                ids,
            ).fetchall()
        return [int(r["candidate_id"]) for r in rows]

    def list_by_round_and_ids(self, round_no: int, candidate_ids: List[int]) -> List[sqlite3.Row]:
        ids = [int(x) for x in candidate_ids if int(x) > 0]
        if not ids:
            return []
        placeholders = ",".join(["?"] * len(ids))
        with self.db.connect() as conn:
            return conn.execute(
                f"""
                SELECT *
                FROM alpha_candidates
                WHERE candidate_id IN ({placeholders})
                ORDER BY candidate_id
                """,
                ids,
            ).fetchall()

    def live_failures(self, limit: int = 50) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            return conn.execute(
                """
                SELECT candidate_id, status, reject_reason, updated_at
                FROM alpha_candidates
                WHERE status = ? OR reject_reason LIKE 'backtest_error:%' OR reject_reason LIKE 'round_backtest_error:%'
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (statuses.FAILED, limit),
            ).fetchall()

