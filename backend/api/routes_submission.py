from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error, unauthorized
from backend.api.schemas import SubmissionChecksRunRequest

router = APIRouter(prefix="/submission", tags=["submission"])


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


@router.post("/checks/run", response_model=Dict[str, int])
def run_submission_checks(request: SubmissionChecksRunRequest, ctx: AppContext = Depends(get_context)):
    if not request.dry_run and not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "live submission checks require logged-in BRAIN session")
    try:
        return ctx.pipeline.run_submission_checks(limit=request.limit, dry_run=request.dry_run)
    except Exception as exc:
        raise backend_error(str(exc)) from exc


@router.get("/checks", response_model=List[Dict[str, Any]])
def list_submission_checks(limit: int = 300, ctx: AppContext = Depends(get_context)):
    return [row_to_dict(r) for r in ctx.db.list_submission_checks(limit=limit)]


@router.get("/ranking", response_model=List[Dict[str, Any]])
def submission_ranking(limit: int = 300, ctx: AppContext = Depends(get_context)):
    return ctx.pipeline.submission_ranking(limit=limit)
