"""Request range rules and candle loading from core, shared by the backtest and experiment APIs."""

from collections.abc import Callable
from datetime import datetime, timedelta

import httpx2
from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from vajra_common.core_client import CoreClient, CoreUnavailable, InstrumentInfo
from vajra_strategies import Candle

MAX_RANGE = timedelta(days=180)


class RangeRequest(BaseModel):
    symbol: str = Field(min_length=1)
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode="after")
    def _valid_range(self) -> RangeRequest:
        if self.start >= self.end:
            raise ValueError("start must be before end")
        if self.end - self.start > MAX_RANGE:
            raise ValueError(f"range must not exceed {MAX_RANGE.days} days")
        return self


def closed_end(start: datetime, end: datetime, clock: Callable[[], datetime]) -> tuple[datetime, bool]:
    """The range end clamped to the last closed minute, and whether the range reached the live edge.

    Never includes the still-open current minute: its close is not final and a re-run would differ.
    Raises HTTPException 422 when no closed candle is left.
    """
    current_minute = clock().replace(second=0, microsecond=0)
    clamped = min(end, current_minute)
    if clamped <= start:
        raise HTTPException(422, detail="range contains no closed candles")
    return clamped, end >= current_minute


def load_market(
    core: CoreClient, symbol: str, start: datetime, end: datetime, reaches_live_edge: bool
) -> tuple[InstrumentInfo, list[Candle]]:
    """Instrument and candles for [start, end) from `closed_end`.

    Raises HTTPException: 422 for an unknown symbol, 503 when core fails.
    """
    try:
        info = core.instrument(symbol)
    except KeyError as error:
        raise HTTPException(422, detail=f"unknown symbol: {symbol}") from error
    except (CoreUnavailable, httpx2.HTTPStatusError) as error:
        raise HTTPException(503, detail=f"core-service error: {error}") from error
    try:
        candles = core.candles(symbol, start, end)
    except (CoreUnavailable, httpx2.HTTPStatusError) as error:
        raise HTTPException(503, detail=f"core-service error: {error}") from error
    if reaches_live_edge:
        # core re-fetches only the newest stored candle, so at the live edge it may still be a snapshot
        candles = candles[:-1]
    return info, candles
