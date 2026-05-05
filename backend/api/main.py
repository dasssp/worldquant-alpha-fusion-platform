from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.deps import AppContext, get_context
from backend.api.errors import not_found
from backend.api.routes_auth import router as auth_router
from backend.api.routes_dashboard import router as dashboard_router
from backend.api.routes_generation import router as generation_router
from backend.api.routes_repair import router as repair_router
from backend.api.routes_reports import router as reports_router
from backend.api.routes_results import router as results_router
from backend.api.routes_rounds import router as rounds_router
from backend.api.routes_submission import router as submission_router
from backend.api.routes_system import router as system_router
from backend.api.routes_queue import router as queue_router
from backend.api.schemas import (
    BatchStatusResponse,
    BatchesResponse,
    DatasetSummary,
    DatasetsResponse,
    HealthResponse,
    RoundRunLogRow,
    SummaryResponse,
    TemplateSummary,
)

app = FastAPI(title="Alpha Fusion Platform API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:3001",
        "http://localhost:3001",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row)


@app.get("/health", response_model=HealthResponse)
def health(ctx: AppContext = Depends(get_context)):
    return {"status": "ok", "db_path": str(ctx.paths.db_path)}


@app.get("/summary", response_model=SummaryResponse)
def summary(ctx: AppContext = Depends(get_context)):
    return ctx.db.summary_counts()


@app.get("/batches", response_model=BatchesResponse)
def batches(limit: int = 30, ctx: AppContext = Depends(get_context)):
    return {"batches": ctx.candidates.list_recent_batches(limit=limit)}


@app.get("/batches/{batch_id}/status", response_model=BatchStatusResponse)
def batch_status(batch_id: str, round_no: int = 1, ctx: AppContext = Depends(get_context)):
    if ctx.candidates.count_by_batch(batch_id) == 0:
        raise not_found("BATCH_NOT_FOUND", f"batch not found: {batch_id}", {"batch_id": batch_id})
    return {
        "batch_id": batch_id,
        "round_no": round_no,
        "status_counts": ctx.candidates.status_counts_for_batch_round(batch_id, round_no=round_no),
    }


@app.get("/templates", response_model=list[TemplateSummary])
def templates(ctx: AppContext = Depends(get_context)):
    return [row_to_dict(r) for r in ctx.db.list_templates()]


@app.get("/datasets", response_model=DatasetsResponse)
def datasets(ctx: AppContext = Depends(get_context)):
    datasets_map = ctx.dataset_registry.get("datasets", {})
    return {
        "count": len(datasets_map),
        "datasets": [
            {
                "dataset_id": dataset_id,
                "name_cn": payload.get("name_cn", ""),
                "field_count": payload.get("field_count", len(payload.get("fields", []))),
                "type_dist": payload.get("type_dist", {}),
            }
            for dataset_id, payload in sorted(datasets_map.items())
            if isinstance(payload, dict)
        ],
    }


@app.get("/rounds/logs", response_model=list[RoundRunLogRow])
def round_logs(limit: int = 200, ctx: AppContext = Depends(get_context)):
    return [row_to_dict(r) for r in ctx.jobs.list_round_run_logs(limit=limit)]


app.include_router(auth_router)
app.include_router(dashboard_router)
app.include_router(generation_router)
app.include_router(rounds_router)
app.include_router(results_router)
app.include_router(repair_router)
app.include_router(submission_router)
app.include_router(reports_router)
app.include_router(system_router)
app.include_router(queue_router)
