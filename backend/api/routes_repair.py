from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import invalid_request
from backend.api.schemas import RepairBuildRequest
from backend.services.repair_engine import RepairEngine

router = APIRouter(prefix="/repair", tags=["repair"])


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


@router.get("/queue", response_model=list[dict[str, Any]])
def repair_queue(limit: int = 500, ctx: AppContext = Depends(get_context)):
    if limit < 1 or limit > 5000:
        raise invalid_request("INVALID_LIMIT", "limit must be between 1 and 5000", {"limit": limit})
    return [row_to_dict(r) for r in ctx.db.list_repair_queue(limit=limit)]


@router.post("/build", response_model=dict[str, Any])
def build_repair_queue(request: RepairBuildRequest, ctx: AppContext = Depends(get_context)):
    return ctx.pipeline.build_repair_queue(limit=request.limit)


@router.post("/auto-fix", response_model=dict[str, Any])
def auto_fix(limit: int = 50, ctx: AppContext = Depends(get_context)):
    engine = RepairEngine(ctx.candidates)
    return engine.repair_and_queue(limit=limit)
