from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error, invalid_request, not_found, unauthorized
from backend.api.schemas import DatasetAPIGenerationRequest, DatasetAPITemplateGenerationRequest, DatasetGenerationRequest, TemplateGenerationRequest

router = APIRouter(prefix="/generation", tags=["generation"])


@router.get("/brain/datasets", response_model=Dict[str, Any])
def brain_datasets(
    region: str = "USA",
    universe: str = "TOP3000",
    delay: int = 1,
    ctx: AppContext = Depends(get_context),
):
    if not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "BRAIN dataset discovery requires logged-in BRAIN session")
    try:
        payload = ctx.brain_client.fetch_datasets(region=region, universe=universe, delay=delay)
        return {"payload": payload}
    except Exception as exc:
        raise backend_error(str(exc), {"region": region, "universe": universe, "delay": delay}) from exc


@router.get("/brain/datafields", response_model=Dict[str, Any])
def brain_datafields(
    dataset_id: str,
    region: str = "USA",
    universe: str = "TOP3000",
    delay: int = 1,
    limit: int = 50,
    max_records: int = 500,
    ctx: AppContext = Depends(get_context),
):
    if not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "BRAIN data fields query requires logged-in BRAIN session")
    try:
        fields = ctx.brain_client.fetch_datafields(
            dataset_id=dataset_id,
            region=region,
            universe=universe,
            delay=delay,
            limit=limit,
            max_records=max_records,
        )
        return {"fields": fields, "total": len(fields)}
    except Exception as exc:
        raise backend_error(str(exc), {"dataset_id": dataset_id, "region": region, "universe": universe}) from exc


@router.post("/templates/{template_id}/candidates", response_model=Dict[str, Any])
def generate_from_template(
    template_id: str,
    request: TemplateGenerationRequest,
    ctx: AppContext = Depends(get_context),
):
    try:
        template = ctx.db.get_template_payload(template_id)
    except ValueError as exc:
        raise not_found("TEMPLATE_NOT_FOUND", str(exc), {"template_id": template_id}) from exc
    try:
        return ctx.pipeline.generate_candidates(template, max_candidates=request.max_candidates)
    except ValueError as exc:
        raise invalid_request("INVALID_GENERATION_REQUEST", str(exc), {"template_id": template_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"template_id": template_id}) from exc


@router.post("/datasets/{dataset_id}/candidates", response_model=Dict[str, Any])
def generate_from_dataset(
    dataset_id: str,
    request: DatasetGenerationRequest,
    ctx: AppContext = Depends(get_context),
):
    if dataset_id not in ctx.dataset_registry.get("datasets", {}):
        raise not_found("DATASET_NOT_FOUND", f"dataset not found: {dataset_id}", {"dataset_id": dataset_id})
    try:
        return ctx.pipeline.generate_candidates_from_dataset(
            dataset_id=dataset_id,
            max_fields=request.max_fields,
            basic_ops=request.basic_ops,
            ts_ops=request.ts_ops,
            windows=request.windows,
            max_candidates=request.max_candidates,
            settings=request.settings,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_GENERATION_REQUEST", str(exc), {"dataset_id": dataset_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"dataset_id": dataset_id}) from exc


@router.post("/datasets/{dataset_id}/api-candidates", response_model=Dict[str, Any])
def generate_from_dataset_api(
    dataset_id: str,
    request: DatasetAPIGenerationRequest,
    ctx: AppContext = Depends(get_context),
):
    if not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "API dataset generation requires logged-in BRAIN session")
    try:
        return ctx.pipeline.generate_candidates_from_dataset_api(
            dataset_id=dataset_id,
            max_fields=request.max_fields,
            basic_ops=request.basic_ops,
            ts_ops=request.ts_ops,
            windows=request.windows,
            max_candidates=request.max_candidates,
            settings=request.settings,
            max_api_records=request.max_api_records,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_GENERATION_REQUEST", str(exc), {"dataset_id": dataset_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"dataset_id": dataset_id}) from exc


@router.post("/datasets/{dataset_id}/api-template-candidates", response_model=Dict[str, Any])
def generate_from_dataset_api_template(
    dataset_id: str,
    request: DatasetAPITemplateGenerationRequest,
    ctx: AppContext = Depends(get_context),
):
    if not ctx.brain_client.is_ready():
        raise unauthorized("BRAIN_SESSION_REQUIRED", "API dataset generation requires logged-in BRAIN session")
    try:
        template = ctx.db.get_template_payload(request.template_id)
    except ValueError as exc:
        raise not_found("TEMPLATE_NOT_FOUND", str(exc), {"template_id": request.template_id}) from exc
    try:
        return ctx.pipeline.generate_candidates_from_dataset_api_template(
            dataset_id=dataset_id,
            template=template,
            max_fields=request.max_fields,
            max_candidates=request.max_candidates,
            settings=request.settings,
            max_api_records=request.max_api_records,
        )
    except ValueError as exc:
        raise invalid_request("INVALID_GENERATION_REQUEST", str(exc), {"dataset_id": dataset_id}) from exc
    except Exception as exc:
        raise backend_error(str(exc), {"dataset_id": dataset_id}) from exc
