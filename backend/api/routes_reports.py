from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/list", response_model=List[Dict[str, Any]])
def list_reports(ctx: AppContext = Depends(get_context)):
    reports_dir = ctx.paths.reports_dir
    if not reports_dir.exists():
        return []
    files = sorted(reports_dir.glob("fusion_report_*.md"), reverse=True)
    return [{"file": str(p.name), "path": str(p), "size": p.stat().st_size} for p in files[:30]]


@router.post("/generate", response_model=Dict[str, str])
def generate_report(ctx: AppContext = Depends(get_context)):
    try:
        path = ctx.pipeline.export_markdown_report(ctx.paths.reports_dir)
        return {"path": str(path)}
    except Exception as exc:
        raise backend_error(str(exc)) from exc
