from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from signal_service.alerts import SIGNAL_EXPIRED, WARN, AlertOutbox, insert_alert
from signal_service.paper_store import PaperStore


@dataclass(frozen=True)
class SignalRow:
    signal_id: UUID
    strategy: str
    symbol: str
    side: str
    order_type: str
    size: int
    generated_at: datetime
    candle_time: datetime | None = None
    paper_only: bool = False

    def insert_into(self, conn: Connection) -> None:
        sql = text(
            "insert into signal.signal_log "
            "(signal_id, strategy, symbol, side, order_type, size, generated_at, candle_time, paper_only) "
            "values (:signal_id, :strategy, :symbol, :side, :order_type, :size, :generated_at, "
            ":candle_time, :paper_only)"
        )
        conn.execute(sql, vars(self))


class SignalLog:
    """Table signal.signal_log: every signal is stored first, then published (outbox)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self.alerts = AlertOutbox(engine)
        self.paper = PaperStore(engine)

    def last_side(self, strategy: str) -> str | None:
        sql = text("select side from signal.signal_log where strategy = :s order by generated_at desc limit 1")
        with self._engine.connect() as conn:
            return conn.execute(sql, {"s": strategy}).scalar()

    def insert(self, signal: SignalRow) -> None:
        with self._engine.begin() as conn:
            signal.insert_into(conn)

    def unpublished(self, limit: int) -> list[SignalRow]:
        sql = text(
            "select signal_id, strategy, symbol, side, order_type, size, generated_at, candle_time, paper_only "
            "from signal.signal_log "
            "where published_at is null and expired_at is null order by generated_at limit :limit"
        )
        with self._engine.connect() as conn:
            return [SignalRow(*row) for row in conn.execute(sql, {"limit": limit})]

    def has_signal_for_candle(self, strategy: str, symbol: str, candle_time: datetime) -> bool:
        sql = text(
            "select exists (select 1 from signal.signal_log where strategy = :s and symbol = :sym and candle_time = :t)"
        )
        with self._engine.connect() as conn:
            return bool(conn.execute(sql, {"s": strategy, "sym": symbol, "t": candle_time}).scalar())

    def last_live(self, strategy: str, symbol: str) -> SignalRow | None:
        """The newest signal that did not expire; an expired one never became an order."""
        sql = text(
            "select signal_id, strategy, symbol, side, order_type, size, generated_at, candle_time, paper_only "
            "from signal.signal_log where strategy = :s and symbol = :sym and expired_at is null "
            "order by generated_at desc limit 1"
        )
        with self._engine.connect() as conn:
            row = conn.execute(sql, {"s": strategy, "sym": symbol}).first()
            return None if row is None else SignalRow(*row)

    def last_live_side(self, strategy: str, symbol: str) -> str | None:
        last = self.last_live(strategy, symbol)
        return None if last is None else last.side

    def signal_id_for_candle(self, strategy: str, symbol: str, side: str, candle_time: datetime) -> UUID | None:
        sql = text(
            "select signal_id from signal.signal_log "
            "where strategy = :s and symbol = :sym and side = :side and candle_time = :t"
        )
        with self._engine.connect() as conn:
            return conn.execute(sql, {"s": strategy, "sym": symbol, "side": side, "t": candle_time}).scalar()

    def for_candles(self, strategy: str, symbol: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Signals decided on candles with start <= open time < end, oldest first."""
        sql = text(
            "select signal_id, side, candle_time, expired_at is not null as expired from signal.signal_log "
            "where strategy = :s and symbol = :sym and candle_time >= :start and candle_time < :end "
            "order by candle_time"
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, {"s": strategy, "sym": symbol, "start": start, "end": end})
            return [dict(row._mapping) for row in rows]

    def mark_expired(self, signal_id: UUID, at: datetime, alert_message: str) -> None:
        """Expire the row and queue its SIGNAL_EXPIRED alert in one transaction."""
        sql = text("update signal.signal_log set expired_at = :at where signal_id = :id")
        with self._engine.begin() as conn:
            conn.execute(sql, {"at": at, "id": signal_id})
            insert_alert(conn, at, SIGNAL_EXPIRED, WARN, alert_message)

    def mark_published(self, signal_id: UUID, at: datetime) -> None:
        sql = text("update signal.signal_log set published_at = :at where signal_id = :id")
        with self._engine.begin() as conn:
            conn.execute(sql, {"at": at, "id": signal_id})
