"""Internal read-only view of the momentum paper trial; the gateway proxies it to the terminal's Trials panel."""

from collections.abc import Set
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from vajra_strategies.trials import MOMENTUM_TRIAL

from signal_service.momentum_store import MomentumStore
from signal_service.settings import MomentumSettings

DEFAULT_SYMBOL = "ETHUSD"
MAX_DECISIONS = 400  # more than the trial has days
DUE_AFTER = timedelta(minutes=30)  # from a day's close until its decision counts as missing
_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class MomentumState:
    """What start-up made of the settings. settings is None when they are invalid; reason says why it does not run."""

    enabled: bool = False
    settings: MomentumSettings | None = None
    reason: str | None = None

    @property
    def running(self) -> bool:
        return self.enabled and self.reason is None


def _days(period: tuple[datetime, datetime]) -> int:
    return (period[1] - period[0]).days


def days_done(now: datetime) -> int:
    """Full days of the trial behind us."""
    return min(max((now - MOMENTUM_TRIAL[0]).days, 0), _days(MOMENTUM_TRIAL))


def missing_days(decided: Set[date], now: datetime) -> list[date]:
    """Days that are due and have no decision, oldest first. A trial day is decided on the close of the day before."""
    first = MOMENTUM_TRIAL[0].date() - _ONE_DAY
    due = min((now - DUE_AFTER - MOMENTUM_TRIAL[0]).days + 1, _days(MOMENTUM_TRIAL))
    return [day for i in range(due) if (day := first + i * _ONE_DAY) not in decided]


def momentum_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/momentum")

    @router.get("/summary")
    def summary(request: Request) -> dict[str, Any]:
        state: MomentumState = request.app.state.momentum
        store: MomentumStore = request.app.state.momentum_store
        symbol = state.settings.momentum_symbol if state.settings else DEFAULT_SYMBOL
        now = datetime.now(UTC)
        start, end = MOMENTUM_TRIAL
        return {
            "enabled": state.enabled,
            "running": state.running,
            "reason": state.reason,
            "symbol": symbol,
            "trial": {
                "start": start.date(),
                "end": end.date(),
                "days_done": days_done(now),
                "days": _days(MOMENTUM_TRIAL),
            },
            "missing_days": missing_days({d.day for d in store.decisions(symbol, MAX_DECISIONS)}, now),
        }

    @router.get("/decisions")
    def decisions(
        request: Request, symbol: str = DEFAULT_SYMBOL, limit: Annotated[int, Query(ge=1, le=MAX_DECISIONS)] = 50
    ) -> list[dict[str, object]]:
        store: MomentumStore = request.app.state.momentum_store
        return [asdict(decision) for decision in store.decisions(symbol, limit)]

    return router
