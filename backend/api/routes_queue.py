from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error, invalid_request
from backend.api.schemas import QueueBumpRequest

router = APIRouter(prefix="/queue", tags=["queue"])


@router.get("", response_model=List[Dict[str, Any]])
def get_queue(
    status: str = "",
    batch_id: str = "",
    limit: int = 500,
    ctx: AppContext = Depends(get_context),
):
    try:
        rows = ctx.db.get_queue(status=status, batch_id=batch_id, limit=limit)
        return [dict(r) for r in rows]
    except Exception as exc:
        raise backend_error(str(exc)) from exc


@router.post("/bump", response_model=Dict[str, Any])
def bump_queue(request: QueueBumpRequest, ctx: AppContext = Depends(get_context)):
    if not request.candidate_ids:
        raise invalid_request("EMPTY_IDS", "candidate_ids is required", {})
    try:
        updated = ctx.db.bump_queue_priority(request.candidate_ids)
        return {"updated": updated, "candidate_ids": request.candidate_ids}
    except Exception as exc:
        raise backend_error(str(exc)) from exc
