from __future__ import annotations

import sqlite3
from typing import Any, Dict, List

from backend.database import FusionDB


class JobRepository:
    def __init__(self, db: FusionDB) -> None:
        self.db = db

    def queue_simulation_job(self, mode: str, candidate_ids: List[int]) -> int:
        return self.db.queue_simulation_job(mode=mode, candidate_ids=candidate_ids)

    def list_simulation_jobs(self, limit: int = 100) -> List[sqlite3.Row]:
        return self.db.list_simulation_jobs(limit=limit)

    def insert_round_run_log(self, round_no: int, action: str, params: Dict[str, Any], result: Dict[str, Any]) -> int:
        return self.db.insert_round_run_log(round_no=round_no, action=action, params=params, result=result)

    def list_round_run_logs(self, limit: int = 200) -> List[sqlite3.Row]:
        return self.db.list_round_run_logs(limit=limit)

