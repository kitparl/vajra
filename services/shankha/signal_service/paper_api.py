"""Internal read-only view of the deployed paper filter and its entry decisions."""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from signal_service.paper_filter import PaperState
from signal_service.paper_store import PaperStore


def paper_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/paper")

    @router.get("/summary")
    def summary(request: Request) -> dict[str, object]:
        state: PaperState = request.app.state.paper
        store: PaperStore = request.app.state.paper_store
        model = state.model
        return {
            "enabled": state.enabled,
            "model": {
                "loaded": model is not None,
                "name": model.name if model else None,
                "version": model.version if model else None,
                "threshold": model.threshold if model else None,
                "manifest_sha256": state.pin,
                "reason": state.reason,
            },
            "counts": store.counts(state.pin),
        }

    @router.get("/decisions")
    def decisions(request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict[str, object]]:
        store: PaperStore = request.app.state.paper_store
        return store.decisions(limit)

    return router
