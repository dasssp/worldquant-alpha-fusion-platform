from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error
from backend.bootstrap import bootstrap_templates

router = APIRouter(prefix="/system", tags=["system"])


@router.post("/import-templates", response_model=Dict[str, Any])
def import_templates(ctx: AppContext = Depends(get_context)):
    """Import templates from config/templates.json (手写配置文件，与 wiki 下的 Markdown 知识文档对应)."""
    try:
        loaded = bootstrap_templates(ctx.db, ctx.paths.template_catalog_path)
        return {"imported": len(loaded), "template_ids": [t["template_id"] for t in loaded], "source": str(ctx.paths.template_catalog_path)}
    except Exception as exc:
        raise backend_error(str(exc)) from exc


@router.post("/sync-registry", response_model=Dict[str, Any])
def sync_registry(ctx: AppContext = Depends(get_context)):
    src = Path("/Users/zghangyu/Desktop/zy/wiki/templates/dataset_registry.json")
    dst = ctx.paths.dataset_registry_path
    if not src.exists():
        raise backend_error("wiki 数据集注册表不存在", {"source": str(src)})
    try:
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        from backend.api.deps import reset_context_cache
        reset_context_cache()
        return {"synced": True, "source": str(src), "dest": str(dst)}
    except Exception as exc:
        raise backend_error(str(exc)) from exc


@router.post("/restart", response_model=Dict[str, Any])
def restart_backend(ctx: AppContext = Depends(get_context)):
    """Trigger uvicorn reload by touching this file. Only works with --reload flag."""
    import os
    import time
    target = Path(__file__).resolve()
    try:
        # Touch the file to trigger uvicorn's file-watch reload
        target.touch()
        return {"restarted": True, "message": f"已触发重载（uvicorn --reload），监控文件: {target}"}
    except Exception as exc:
        raise backend_error(str(exc)) from exc
