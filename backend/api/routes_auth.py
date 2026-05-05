from __future__ import annotations

from fastapi import APIRouter, Depends

from backend.api.deps import AppContext, get_context
from backend.api.errors import backend_error, unauthorized
from backend.api.schemas import BrainLoginRequest, BrainSessionResponse
from backend.brain_api import BrainAPIClient, BrainCredentials

router = APIRouter(prefix="/auth/brain", tags=["auth"])


@router.get("/status", response_model=BrainSessionResponse)
def brain_status(ctx: AppContext = Depends(get_context)):
    return {
        "ready": ctx.brain_client.is_ready(),
        "message": "BRAIN session ready" if ctx.brain_client.is_ready() else "BRAIN session not ready",
    }


@router.post("/login", response_model=BrainSessionResponse)
def brain_login(request: BrainLoginRequest, ctx: AppContext = Depends(get_context)):
    try:
        client = BrainAPIClient(
            credentials=BrainCredentials(
                username=request.username,
                password=request.password,
                verify_ssl=request.verify_ssl,
            )
        )
        if not client.login():
            raise unauthorized("BRAIN_LOGIN_FAILED", "BRAIN login failed")
        ctx.set_brain_client(client)
        return {"ready": True, "message": "BRAIN session ready"}
    except Exception as exc:
        if getattr(exc, "status_code", None):
            raise
        raise backend_error("BRAIN login failed") from exc


@router.post("/logout", response_model=BrainSessionResponse)
def brain_logout(ctx: AppContext = Depends(get_context)):
    ctx.set_brain_client(BrainAPIClient(credentials=None))
    return {"ready": False, "message": "BRAIN session cleared"}
