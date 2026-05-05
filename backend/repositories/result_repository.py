from __future__ import annotations

import sqlite3
from typing import Any, Dict, List

from backend.database import FusionDB


class ResultRepository:
    def __init__(self, db: FusionDB) -> None:
        self.db = db

    def upsert_backtest_result(self, candidate_id: int, payload: Dict[str, Any], status: str = "completed", dry_run: bool = True) -> None:
        self.db.upsert_backtest_result(candidate_id, payload, status=status, dry_run=dry_run)

    def latest_for_candidate(self, candidate_id: int) -> sqlite3.Row | None:
        return self.db.latest_result_for_candidate(candidate_id)

    def list_backtest_results(self, limit: int = 500) -> List[sqlite3.Row]:
        return self.db.list_backtest_results(limit=limit)

    def latest_results_view(self, limit: int = 500, exclude_dry_run: bool = False, batch_id: str = "") -> List[sqlite3.Row]:
        return self.db.latest_results_view(limit=limit, exclude_dry_run=exclude_dry_run, batch_id=batch_id)

    def latest_results_by_round(self, round_no: int, limit: int = 1000, batch_id: str = "", exclude_dry_run: bool = False) -> List[sqlite3.Row]:
        return self.db.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id, exclude_dry_run=exclude_dry_run)

    def live_results(self, limit: int = 50) -> List[sqlite3.Row]:
        with self.db.connect() as conn:
            return conn.execute(
                """
                SELECT result_id, candidate_id, brain_alpha_id, sharpe, fitness, turnover, status, created_at
                FROM backtest_results
                ORDER BY result_id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

