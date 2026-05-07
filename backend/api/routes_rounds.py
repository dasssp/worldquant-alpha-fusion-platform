from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error, invalid_request, not_found, unauthorized
from backend.api.schemas import (
    QueueGeneratedRequest,
    QueueSelectedRequest,
    RoundBacktestRequest,
    RoundFilterPreviewRequest,
    RoundPromoteRequest,
    Stage1BacktestRequest,
    Stage1PrefilterRequest,
    Stage1PruneRequest,
)

router = APIRouter(prefix="/rounds", tags=["rounds"])


def _ensure_batch_exists(ctx: AppContext, batch_id: str) -> None:
    if batch_id and ctx.candidates.count_by_batch(batch_id) == 0:
        raise not_found("BATCH_NOT_FOUND", f"batch not found: {batch_id}", {"batch_id": batch_id})


@router.post("/stage1/prune", response_model=Dict[str, Any])
def stage1_prune(request: Stage1PruneRequest, ctx: AppContext = Depends(get_context)):
    _ensure_batch_exists(ctx, request.batch_id)
    try:
        return ctx.pipeline.stage1_prune_candidates(
            batch_id=request.batch_id,
            keep_per_field=request.keep_per_field,
            scan_limit=request.scan_limit,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_STAGE1_PRUNE_REQUEST", str(exc), {"batch_id": request.batch_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"batch_id": request.batch_id}) from exc


@router.post("/stage1/prefilter", response_model=Dict[str, Any])
def stage1_prefilter(request: Stage1PrefilterRequest, ctx: AppContext = Depends(get_context)):
    _ensure_batch_exists(ctx, request.batch_id)
    try:
        return ctx.pipeline.stage1_prefilter_candidates(
            batch_id=request.batch_id,
            scan_limit=request.scan_limit,
            allowed_operators=request.allowed_operators,
            allowed_windows=request.allowed_windows,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_STAGE1_PREFILTER_REQUEST", str(exc), {"batch_id": request.batch_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"batch_id": request.batch_id}) from exc


@router.post("/stage1/backtest", response_model=Dict[str, Any])
def stage1_backtest(request: Stage1BacktestRequest, ctx: AppContext = Depends(get_context)):
    _ensure_batch_exists(ctx, request.batch_id)
    if not request.dry_run and not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "live backtest requires logged-in BRAIN session")
    try:
        return ctx.pipeline.stage1_run_backtest(
            batch_id=request.batch_id,
            limit=request.limit,
            dry_run=request.dry_run,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_STAGE1_BACKTEST_REQUEST", str(exc), {"batch_id": request.batch_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"batch_id": request.batch_id}) from exc


@router.post("/queue/generated", response_model=Dict[str, Any])
def queue_generated(request: QueueGeneratedRequest, ctx: AppContext = Depends(get_context)):
    _ensure_batch_exists(ctx, request.batch_id)
    try:
        if request.batch_id:
            return ctx.pipeline.queue_validated_candidates_by_batch(
                batch_id=request.batch_id,
                limit=request.limit,
                mode=request.mode,
            )
        return ctx.pipeline.queue_validated_candidates(limit=request.limit, mode=request.mode)
    except Exception as exc:
        raise backend_error(str(exc), {"batch_id": request.batch_id}) from exc


@router.post("/queue/selected", response_model=Dict[str, Any])
def queue_selected(request: QueueSelectedRequest, ctx: AppContext = Depends(get_context)):
    try:
        return ctx.pipeline.queue_selected_candidates(selected_ids=request.selected_ids, mode=request.mode)
    except Exception as exc:
        raise backend_error(str(exc), {"selected_count": len(request.selected_ids)}) from exc


@router.post("/backtest", response_model=Dict[str, Any])
def run_backtest_batch(request: RoundBacktestRequest, ctx: AppContext = Depends(get_context)):
    if not request.dry_run and not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "live backtest requires logged-in BRAIN session")
    try:
        return ctx.pipeline.run_backtest_batch(limit=request.limit, dry_run=request.dry_run)
    except Exception as exc:
        raise backend_error(str(exc)) from exc


@router.post("/{round_no}/filter/preview", response_model=List[Dict[str, Any]])
def preview_round_filter(
    round_no: int,
    request: RoundFilterPreviewRequest,
    ctx: AppContext = Depends(get_context),
):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    _ensure_batch_exists(ctx, request.batch_id)
    effective_round = round_no - 1 if round_no > 1 else round_no
    try:
        return ctx.pipeline.preview_round_filter(
            round_no=effective_round,
            sharpe_min=request.sharpe_min,
            fitness_min=request.fitness_min,
            turnover_max=request.turnover_max,
            batch_id=request.batch_id,
            independent_mode=request.independent_mode,
            include_reverse=request.include_reverse,
            start_date=request.start_date,
            end_date=request.end_date,
            top_n=request.top_n,
            max_per_pattern=request.max_per_pattern,
            limit=request.limit,
        )
    except Exception as exc:
        raise backend_error(str(exc), {"round_no": round_no}) from exc


@router.post("/{round_no}/filter/legacy", response_model=Dict[str, Any])
def legacy_round_filter(
    round_no: int,
    request: RoundFilterPreviewRequest,
    ctx: AppContext = Depends(get_context),
):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    _ensure_batch_exists(ctx, request.batch_id)
    effective_round = round_no - 1 if round_no > 1 else round_no
    try:
        return ctx.pipeline.filter_round_results(
            round_no=effective_round,
            sharpe_min=request.sharpe_min,
            fitness_min=request.fitness_min,
            turnover_max=request.turnover_max,
            batch_id=request.batch_id,
            independent_mode=request.independent_mode,
            include_reverse=request.include_reverse,
            start_date=request.start_date,
            end_date=request.end_date,
            limit=request.limit,
        )
    except Exception as exc:
        raise backend_error(str(exc), {"round_no": round_no}) from exc


@router.post("/{round_no}/promote", response_model=Dict[str, Any])
def promote_round(
    round_no: int,
    request: RoundPromoteRequest,
    ctx: AppContext = Depends(get_context),
):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    try:
        return ctx.pipeline.promote_selected_round_candidates(
            round_no=round_no,
            selected_ids=request.selected_ids,
            strategy_options=request.strategy_options,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_PROMOTE_REQUEST", str(exc), {"round_no": round_no}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"round_no": round_no}) from exc


@router.get("/{round_no}/strategy-profiles", response_model=Dict[str, Any])
def strategy_profiles(round_no: int, ctx: AppContext = Depends(get_context)):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    return ctx.pipeline.get_stage_strategy_profiles(round_no)


@router.post("/{round_no}/queue", response_model=Dict[str, Any])
def queue_round(round_no: int, request: QueueGeneratedRequest, ctx: AppContext = Depends(get_context)):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    try:
        return ctx.pipeline.queue_round_candidates(round_no=round_no, limit=request.limit, mode=request.mode)
    except Exception as exc:
        raise backend_error(str(exc), {"round_no": round_no}) from exc


@router.post("/{round_no}/backtest", response_model=Dict[str, Any])
def run_round_backtest(round_no: int, request: RoundBacktestRequest, ctx: AppContext = Depends(get_context)):
    if round_no < 1 or round_no > 4:
        raise invalid_request("INVALID_ROUND", "round_no must be between 1 and 4", {"round_no": round_no})
    if not request.dry_run and not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "live backtest requires logged-in BRAIN session")
    try:
        return ctx.pipeline.run_round_backtest(round_no=round_no, limit=request.limit, dry_run=request.dry_run)
    except Exception as exc:
        raise backend_error(str(exc), {"round_no": round_no}) from exc
