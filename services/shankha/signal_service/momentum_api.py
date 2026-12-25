"""Internal read-only view of the momentum paper trial's decisions."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query, Request

from signal_service.momentum_store import MomentumStore


def momentum_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/momentum")

    @router.get("/decisions")
    def decisions(
        request: Request, symbol: str = "ETHUSD", limit: Annotated[int, Query(ge=1, le=400)] = 50
    ) -> list[dict[str, object]]:
        store: MomentumStore = request.app.state.momentum_store
        return [asdict(decision) for decision in store.decisions(symbol, limit)]

    return router
