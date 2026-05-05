from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import invalid_request
from backend.api.schemas import BacktestResultRow, CandidateRow, ResultThresholdRequest

router = APIRouter(tags=["results"])


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


@router.get("/results/recent", response_model=list[BacktestResultRow])
def recent_results(
    limit: int = 100,
    round_no: Optional[int] = None,
    batch_id: str = "",
    candidate_status: str = "",
    include_dry_run: bool = False,
    ctx: AppContext = Depends(get_context),
):
    if limit < 1 or limit > 5000:
        raise invalid_request("INVALID_LIMIT", "limit must be between 1 and 5000", {"limit": limit})
    if round_no is not None and (round_no < 1 or round_no > 4):
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    exclude_dry_run = not include_dry_run
    rows = (
        ctx.results.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id, exclude_dry_run=exclude_dry_run)
        if round_no is not None
        else ctx.results.latest_results_view(limit=limit, exclude_dry_run=exclude_dry_run, batch_id=batch_id)
    )
    out = [row_to_dict(r) for r in rows]
    if candidate_status:
        out = [r for r in out if r.get("candidate_status") == candidate_status]
    return out


@router.get("/candidates", response_model=list[CandidateRow])
def candidates(status: str = "generated", batch_id: str = "", limit: int = 200, ctx: AppContext = Depends(get_context)):
    rows = (
        ctx.candidates.fetch_by_status_batch(status, batch_id=batch_id, limit=limit)
        if batch_id
        else ctx.candidates.fetch_by_status(status, limit=limit)
    )
    out = []
    for row in rows:
        item = row_to_dict(row)
        for key in ("field_slots_json", "settings_json"):
            if isinstance(item.get(key), str):
                item[key] = json.loads(item[key])
        out.append(item)
    return out


@router.post("/results/thresholds", response_model=dict[str, Any])
def apply_thresholds(request: ResultThresholdRequest, ctx: AppContext = Depends(get_context)):
    return ctx.pipeline.apply_result_thresholds(
        sharpe_min=request.sharpe_min,
        fitness_min=request.fitness_min,
        turnover_max=request.turnover_max,
        source_status=request.source_status,
        target_status=request.target_status,
        limit=request.limit,
    )
