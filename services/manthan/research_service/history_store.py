from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import Engine, text
from vajra_strategies import Candle

MAX_GAPS = 10


@dataclass(frozen=True)
class Gap:
    after: datetime  # open time of the last candle before the hole
    minutes: int


@dataclass(frozen=True)
class Coverage:
    symbol: str
    first: datetime | None
    last: datetime | None
    candles: int
    missing_minutes: int  # between first and last
    zero_volume: int
    gaps: list[Gap]  # the longest ones, longest first


class HistoryStore:
    """Table research.market_candle: production candles for research, never used for paper or live trading."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_day(self, symbol: str, candles: Sequence[Candle]) -> int:
        """All or nothing; candles already stored stay as they are. Returns how many were new."""
        columns = ("open", "high", "low", "close", "volume")
        sql = text(
            f"insert into research.market_candle (symbol, open_time, {', '.join(columns)}) "
            "select :symbol, * from unnest(cast(:open_time as timestamptz[]), "
            f"{', '.join(f'cast(:{c} as numeric[])' for c in columns)}) on conflict do nothing"
        )
        params = {c: [getattr(candle, c) for candle in candles] for c in ("open_time", *columns)}
        with self._engine.begin() as conn:
            return conn.execute(sql, {"symbol": symbol, **params}).rowcount

    def last_day(self, symbol: str) -> date | None:
        sql = text("select max(open_time) from research.market_candle where symbol = :symbol")
        with self._engine.connect() as conn:
            last = conn.execute(sql, {"symbol": symbol}).scalar()
        return None if last is None else last.astimezone(UTC).date()

    def coverage(self, symbol: str) -> Coverage:
        totals = text(
            "select min(open_time), max(open_time), count(*), count(*) filter (where volume = 0) "
            "from research.market_candle where symbol = :symbol"
        )
        holes = text(
            "select previous, cast(extract(epoch from open_time - previous) / 60 as integer) - 1 as minutes from ("
            "select open_time, lag(open_time) over (order by open_time) as previous "
            "from research.market_candle where symbol = :symbol) c "
            "where open_time - previous > interval '1 minute' order by minutes desc, previous"
        )
        with self._engine.connect() as conn:
            first, last, candles, zero_volume = conn.execute(totals, {"symbol": symbol}).one()
            gaps = [Gap(after, minutes) for after, minutes in conn.execute(holes, {"symbol": symbol})]
        return Coverage(symbol, first, last, candles, sum(g.minutes for g in gaps), zero_volume, gaps[:MAX_GAPS])
