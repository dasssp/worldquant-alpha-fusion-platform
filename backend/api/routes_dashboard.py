from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import not_found
from backend.api.schemas import (
    DashboardJobsResponse,
    DashboardOverviewResponse,
    DashboardRecentErrorsResponse,
    DashboardStage1Response,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


@router.get("/overview", response_model=DashboardOverviewResponse)
def overview(ctx: AppContext = Depends(get_context)):
    snapshot = ctx.pipeline.monitor_snapshot()
    return {
        "summary": ctx.db.summary_counts(),
        "status_counts": snapshot.get("status_counts", {}),
        "recent_batches": ctx.candidates.list_recent_batches(limit=10),
        "rejected_reasons": snapshot.get("rejected_reasons", {}),
        "repair_reasons": snapshot.get("repair_reasons", {}),
    }


@router.get("/stage1", response_model=DashboardStage1Response)
def stage1(batch_id: str, limit: int = 200, ctx: AppContext = Depends(get_context)):
    if ctx.candidates.count_by_batch(batch_id) == 0:
        raise not_found("BATCH_NOT_FOUND", f"batch not found: {batch_id}", {"batch_id": batch_id})
    return {
        "batch_id": batch_id,
        "round_no": 1,
        "total": ctx.candidates.count_by_batch(batch_id),
        "status_counts": ctx.candidates.status_counts_for_batch_round(batch_id, round_no=1),
        "candidates": [row_to_dict(r) for r in ctx.candidates.list_batch_candidates(batch_id=batch_id, limit=limit)],
    }


@router.get("/jobs", response_model=DashboardJobsResponse)
def jobs(limit: int = 100, ctx: AppContext = Depends(get_context)):
    return {
        "simulation_jobs": [row_to_dict(r) for r in ctx.jobs.list_simulation_jobs(limit=limit)],
        "round_runs": [row_to_dict(r) for r in ctx.jobs.list_round_run_logs(limit=limit)],
    }


@router.get("/recent-errors", response_model=DashboardRecentErrorsResponse)
def recent_errors(limit: int = 50, ctx: AppContext = Depends(get_context)):
    return {"errors": [row_to_dict(r) for r in ctx.candidates.live_failures(limit=limit)]}

