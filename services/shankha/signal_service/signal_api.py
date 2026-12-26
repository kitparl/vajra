"""Internal read-only view of the stored signals; research-service compares them with its backtest."""

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime

from signal_service.settings import StrategySettings
from signal_service.shadow_book import ShadowStore
from signal_service.signal_log import SignalLog

MAX_RANGE = timedelta(days=180)
Period = tuple[datetime, datetime]


def _period(
    start: Annotated[AwareDatetime, Query(alias="from")], end: Annotated[AwareDatetime, Query(alias="to")]
) -> Period:
    if start >= end:
        raise HTTPException(422, detail="from must be before to")
    if end - start > MAX_RANGE:
        raise HTTPException(422, detail=f"range must not exceed {MAX_RANGE.days} days")
    return start, end


def signal_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/signals")

    @router.get("")
    def signals(
        request: Request, strategy: str, symbol: str, period: Annotated[Period, Depends(_period)]
    ) -> dict[str, Any]:
        """Signals by the open time of the candle they were decided on; fast and slow are today's settings."""
        settings: StrategySettings = request.app.state.strategy_settings
        log: SignalLog = request.app.state.signal_log
        return {
            "fast": settings.sma_fast,
            "slow": settings.sma_slow,
            "signals": log.for_candles(strategy, symbol, *period),
        }

    @router.get("/crossings")
    def crossings(request: Request, symbol: str, period: Annotated[Period, Depends(_period)]) -> list[dict[str, Any]]:
        """When each SMA crossing up was first looked at. Shadow catches up after downtime, so a late look proves it."""
        store: ShadowStore = request.app.state.shadow_store
        return store.first_seen(symbol, *period)

    return router
