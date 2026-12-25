from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import Engine, text
from vajra_strategies import Candle

MAX_GAPS = 10
BATCH = 10_000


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
    funding_hours: int
    missing_funding_hours: int  # between the first and last rate


class HistoryStore:
    """Tables market_candle, funding_rate (Delta), daily_candle and funding_rate_8h (long history) of schema research.

    Production data for research only, never for paper or live trading.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_day(self, symbol: str, candles: Sequence[Candle]) -> int:
        """All or nothing; candles already stored stay as they are. Returns how many were new."""
        return self._add_candles("market_candle", symbol, candles)

    def add_daily(self, symbol: str, candles: Sequence[Candle]) -> int:
        return self._add_candles("daily_candle", symbol, candles)

    def _add_candles(self, table: str, symbol: str, candles: Sequence[Candle]) -> int:
        columns = ("open", "high", "low", "close", "volume")
        sql = text(
            f"insert into research.{table} (symbol, open_time, {', '.join(columns)}) "
            "select :symbol, * from unnest(cast(:open_time as timestamptz[]), "
            f"{', '.join(f'cast(:{c} as numeric[])' for c in columns)}) on conflict do nothing"
        )
        params = {c: [getattr(candle, c) for candle in candles] for c in ("open_time", *columns)}
        with self._engine.begin() as conn:
            return conn.execute(sql, {"symbol": symbol, **params}).rowcount

    def last_day(self, symbol: str) -> date | None:
        return self._last("market_candle", symbol)

    def candles(self, symbol: str, start: datetime, end: datetime) -> Iterator[Candle]:
        """Candles opening in [start, end), ascending, read in batches: a year of them is half a million."""
        sql = text(
            "select open_time, open, high, low, close, volume from research.market_candle "
            "where symbol = :symbol and open_time >= :start and open_time < :end order by open_time"
        )
        with self._engine.connect().execution_options(yield_per=BATCH) as conn:
            for row in conn.execute(sql, {"symbol": symbol, "start": start, "end": end}):
                yield Candle(*row)

    def daily(self, symbol: str, start: datetime, end: datetime) -> Iterator[Candle]:
        """Daily candles opening in [start, end), ascending."""
        sql = text(
            "select open_time, open, high, low, close, volume from research.daily_candle "
            "where symbol = :symbol and open_time >= :start and open_time < :end order by open_time"
        )
        with self._engine.connect() as conn:
            for opened, *values in conn.execute(sql, {"symbol": symbol, "start": start, "end": end}):
                yield Candle(opened.astimezone(UTC), *values)

    def add_funding_8h(self, symbol: str, rates: Sequence[tuple[datetime, Decimal]]) -> int:
        return self._add_rates("funding_rate_8h", "funding_time", symbol, rates)

    def funding_8h(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, Decimal]:
        """Rates in percent with a funding time in (start, end]: each one pays for the 8 hours before it."""
        sql = text(
            "select funding_time, rate_pct_8h from research.funding_rate_8h "
            "where symbol = :symbol and funding_time > :start and funding_time <= :end order by funding_time"
        )
        with self._engine.connect() as conn:
            return {at: rate for at, rate in conn.execute(sql, {"symbol": symbol, "start": start, "end": end})}

    def add_funding(self, symbol: str, rates: Sequence[tuple[datetime, Decimal]]) -> int:
        return self._add_rates("funding_rate", "open_time", symbol, rates)

    def _add_rates(self, table: str, time: str, symbol: str, rates: Sequence[tuple[datetime, Decimal]]) -> int:
        sql = text(
            f"insert into research.{table} (symbol, {time}, rate_pct_8h) select :symbol, * from "
            "unnest(cast(:times as timestamptz[]), cast(:rates as numeric[])) on conflict do nothing"
        )
        params = {"symbol": symbol, "times": [at for at, _ in rates], "rates": [rate for _, rate in rates]}
        with self._engine.begin() as conn:
            return conn.execute(sql, params).rowcount

    def last_funding_day(self, symbol: str) -> date | None:
        return self._last("funding_rate", symbol)

    def funding(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, Decimal]:
        """Rate in percent per 8 hours for every hour in [start, end)."""
        sql = text(
            "select open_time, rate_pct_8h from research.funding_rate "
            "where symbol = :symbol and open_time >= :start and open_time < :end order by open_time"
        )
        with self._engine.connect() as conn:
            return {at: rate for at, rate in conn.execute(sql, {"symbol": symbol, "start": start, "end": end})}

    def _last(self, table: str, symbol: str) -> date | None:
        sql = text(f"select max(open_time) from research.{table} where symbol = :symbol")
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
        funding = text(
            "select count(*), coalesce(extract(epoch from max(open_time) - min(open_time)) / 3600 + 1 - count(*), 0) "
            "from research.funding_rate where symbol = :symbol"
        )
        with self._engine.connect() as conn:
            hours, missing_hours = conn.execute(funding, {"symbol": symbol}).one()
            first, last, candles, zero_volume = conn.execute(totals, {"symbol": symbol}).one()
            gaps = [Gap(after, minutes) for after, minutes in conn.execute(holes, {"symbol": symbol})]
        missing = sum(g.minutes for g in gaps)
        return Coverage(symbol, first, last, candles, missing, zero_volume, gaps[:MAX_GAPS], hours, int(missing_hours))
