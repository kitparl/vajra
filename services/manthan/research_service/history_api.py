from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter

from research_service.delta_history import SYMBOLS
from research_service.history_store import Coverage, HistoryStore


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(UTC).isoformat()


def _coverage_json(coverage: Coverage) -> dict[str, Any]:
    return {
        "symbol": coverage.symbol,
        "first": _iso(coverage.first),
        "last": _iso(coverage.last),
        "candles": coverage.candles,
        "missing_minutes": coverage.missing_minutes,
        "zero_volume": coverage.zero_volume,
        "gaps": [{"after": _iso(gap.after), "minutes": gap.minutes} for gap in coverage.gaps],
        "funding_hours": coverage.funding_hours,
        "missing_funding_hours": coverage.missing_funding_hours,
    }


def history_router(store: HistoryStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1/history")

    @router.get("")
    def coverage() -> list[dict[str, Any]]:
        return [_coverage_json(store.coverage(symbol)) for symbol in SYMBOLS]

    return router
