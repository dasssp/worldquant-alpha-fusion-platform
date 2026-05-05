from __future__ import annotations

from typing import Any, Dict, List

from backend.brain_api import BrainAPIClient
from backend.domain import statuses
from backend.repositories.candidate_repository import CandidateRepository
from backend.repositories.result_repository import ResultRepository


class SubmissionService:
    def __init__(
        self,
        candidates: CandidateRepository,
        results: ResultRepository,
        brain_client: BrainAPIClient,
    ) -> None:
        self.candidates = candidates
        self.results = results
        self.brain_client = brain_client

    def run_submission_checks(self, rows: List[Any], limit: int = 200, dry_run: bool = True) -> Dict[str, Any]:
        checked = 0
        passed = 0
        failed = 0
        for row in rows[:limit]:
            cid = int(row["candidate_id"])
            latest = self.results.latest_for_candidate(cid)
            if not latest:
                continue
            alpha_id = latest["brain_alpha_id"] or f"LOCAL_{cid}"
            out = self.brain_client.check_submission(alpha_id, dry_run=dry_run)
            checked += 1
            if out["check_status"] == statuses.PASS:
                passed += 1
                self.candidates.update_status([cid], statuses.GOLD)
            else:
                failed += 1
                self.candidates.update_status([cid], statuses.CHECK_FAILED)
        return {"checked": checked, "passed": passed, "failed": failed}

