from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Engine, text

from signal_service.signal_log import SignalRow

_COLUMNS = "symbol, day, decided_at, close, close_28d_ago, target, position, owned, action, signal_id, reason"


@dataclass(frozen=True)
class Decision:
    symbol: str
    day: date  # the closed UTC day it was decided on
    decided_at: datetime
    close: Decimal | None
    close_28d_ago: Decimal | None
    target: int | None  # None when skipped
    position: int
    owned: bool  # the open position is a long that momentum bought
    action: str  # BUY, SELL, NONE or SKIPPED
    signal_id: UUID | None
    reason: str | None


class MomentumStore:
    """Table signal.momentum_decision: one decision per symbol and day."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, decision: Decision, signal: SignalRow | None) -> bool:
        """Store the decision and its signal in one transaction. False when the day is already decided."""
        sql = text(
            f"insert into signal.momentum_decision ({_COLUMNS}) values (:symbol, :day, :decided_at, :close, "
            ":close_28d_ago, :target, :position, :owned, :action, :signal_id, :reason) "
            "on conflict (symbol, day) do nothing"
        )
        with self._engine.begin() as conn:
            if conn.execute(sql, vars(decision)).rowcount == 0:
                return False
            if signal is not None:
                signal.insert_into(conn)
            return True

    def last(self, symbol: str) -> Decision | None:
        return next(iter(self.decisions(symbol, 1)), None)

    def since_out(self, symbol: str) -> list[Decision]:
        """Every "long" decision after the last day the rule said "out"."""
        sql = text(
            f"select {_COLUMNS} from signal.momentum_decision where symbol = :symbol and target = 1 and day > coalesce("
            "(select max(day) from signal.momentum_decision where symbol = :symbol and target = 0), '-infinity')"
        )
        with self._engine.connect() as conn:
            return [Decision(*row) for row in conn.execute(sql, {"symbol": symbol})]

    def decisions(self, symbol: str, limit: int) -> list[Decision]:
        """Newest day first."""
        sql = text(
            f"select {_COLUMNS} from signal.momentum_decision where symbol = :symbol order by day desc limit :limit"
        )
        with self._engine.connect() as conn:
            return [Decision(*row) for row in conn.execute(sql, {"symbol": symbol, "limit": limit})]
