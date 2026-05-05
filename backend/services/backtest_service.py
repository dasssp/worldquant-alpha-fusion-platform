from __future__ import annotations

import json
from typing import Any, Dict, List

from backend.brain_api import BrainAPIClient
from backend.domain import statuses
from backend.repositories.candidate_repository import CandidateRepository
from backend.repositories.job_repository import JobRepository
from backend.repositories.result_repository import ResultRepository


class BacktestService:
    def __init__(
        self,
        candidates: CandidateRepository,
        results: ResultRepository,
        jobs: JobRepository,
        brain_client: BrainAPIClient,
    ) -> None:
        self.candidates = candidates
        self.results = results
        self.jobs = jobs
        self.brain_client = brain_client

    def queue_validated_candidates(self, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.candidates.fetch_by_status(statuses.GENERATED, limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            return {"queued": 0, "job_id": None}
        self.candidates.update_status(ids, statuses.QUEUED)
        job_id = self.jobs.queue_simulation_job(mode=mode, candidate_ids=ids)
        return {"queued": len(ids), "job_id": job_id}

    def queue_validated_candidates_by_batch(self, batch_id: str, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.candidates.fetch_by_status_batch(statuses.GENERATED, batch_id=batch_id, limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            return {"queued": 0, "job_id": None, "batch_id": batch_id}
        self.candidates.update_status(ids, statuses.QUEUED)
        job_id = self.jobs.queue_simulation_job(mode=mode, candidate_ids=ids)
        return {"queued": len(ids), "job_id": job_id, "batch_id": batch_id}

    def queue_round_candidates(self, round_no: int, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.candidates.fetch_by_round_status(round_no=round_no, status=statuses.GENERATED, limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            result = {"queued": 0, "job_id": None, "round_no": round_no}
            self.jobs.insert_round_run_log(round_no, "queue", {"limit": limit, "mode": mode}, result)
            return result
        self.candidates.update_status(ids, statuses.QUEUED)
        job_id = self.jobs.queue_simulation_job(mode=mode, candidate_ids=ids)
        result = {"queued": len(ids), "job_id": job_id, "round_no": round_no}
        self.jobs.insert_round_run_log(round_no, "queue", {"limit": limit, "mode": mode}, result)
        return result

    def queue_selected_candidates(self, selected_ids: List[int], mode: str = "single") -> Dict[str, Any]:
        picked = self.candidates.list_existing_ids(selected_ids)
        if not picked:
            return {"queued": 0, "job_id": None}
        self.candidates.update_status(picked, statuses.QUEUED)
        job_id = self.jobs.queue_simulation_job(mode=mode, candidate_ids=picked)
        return {"queued": len(picked), "job_id": job_id}

    def run_backtest_batch(self, limit: int = 50, dry_run: bool = True) -> Dict[str, Any]:
        rows = self.candidates.fetch_by_status(statuses.QUEUED, limit=limit)
        if not rows:
            return {"processed": 0}

        processed = 0
        passed_ids: List[int] = []
        repair_ids: List[int] = []
        errors: List[Dict[str, Any]] = []
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = json.loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.results.upsert_backtest_result(cid, result, status=statuses.COMPLETED, dry_run=dry_run)
                processed += 1
                sharpe = float(result.get("sharpe", 0))
                fitness = float(result.get("fitness", 0))
                turnover = float(result.get("turnover", 0))
                if sharpe >= 1.25 and fitness >= 1.0 and turnover <= 0.7:
                    passed_ids.append(cid)
                else:
                    repair_ids.append(cid)
            except Exception as e:
                errors.append({"candidate_id": cid, "error": str(e)})
                self.candidates.update_status([cid], statuses.FAILED, reason=f"backtest_error:{str(e)[:120]}")

        if passed_ids:
            self.candidates.update_status(passed_ids, statuses.CHECK_READY)
        if repair_ids:
            self.candidates.update_status(repair_ids, statuses.REPAIR_NEEDED)
        return {
            "processed": processed,
            "check_ready": len(passed_ids),
            "repair_needed": len(repair_ids),
            "errors": errors,
        }

    def run_round_backtest(self, round_no: int, limit: int = 80, dry_run: bool = True) -> Dict[str, Any]:
        rows = self.candidates.fetch_by_round_status(round_no=round_no, status=statuses.QUEUED, limit=limit)
        if not rows:
            result = {"processed": 0, "round_no": round_no}
            self.jobs.insert_round_run_log(round_no, "run_backtest", {"limit": limit, "dry_run": dry_run}, result)
            return result
        processed = 0
        failed = 0
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = json.loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.results.upsert_backtest_result(cid, result, status=statuses.COMPLETED, dry_run=dry_run)
                self.candidates.update_status([cid], statuses.ROUND_DONE)
                processed += 1
            except Exception as e:
                self.candidates.update_status([cid], statuses.FAILED, reason=f"round_backtest_error:{str(e)[:120]}")
                failed += 1
        result = {"processed": processed, "failed": failed, "round_no": round_no}
        self.jobs.insert_round_run_log(round_no, "run_backtest", {"limit": limit, "dry_run": dry_run}, result)
        return result

