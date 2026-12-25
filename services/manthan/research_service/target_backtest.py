"""Pure engine for target strategies: next-open fills, fees, slippage and funding, marked to market every day.

One fixed position size, no compounding. All results are fractions of the position value at entry.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from vajra_strategies import Candle
from vajra_strategies.targets import TargetStrategy

_HOUR = timedelta(hours=1)
_HOURS_PER_RATE = 8  # Delta quotes funding in percent per 8 hours


class MissingFunding(Exception):
    """An hour with an open position has no funding rate; its cost would silently be left out."""


@dataclass(frozen=True)
class Costs:
    """Per side."""

    fee_rate: Decimal = Decimal("0.0005")
    slippage_bps: Decimal = Decimal("2")

    def doubled(self) -> Costs:
        return Costs(self.fee_rate * 2, self.slippage_bps * 2)


@dataclass(frozen=True)
class LabResult:
    daily: dict[date, float]  # net result of every UTC day in the range, 0 on quiet days
    trades: int
    gross: float
    fees: float
    slippage: float
    funding: float  # positive: paid
    net: float


class _Book:
    def __init__(self, costs: Costs) -> None:
        self._fee_rate = float(costs.fee_rate)
        self._slippage = float(costs.slippage_bps) / 10_000
        self.position = 0
        self._entry = self._mark = 0.0
        self.trades = 0
        self.gross = self.fees = self.slippage = self.funding = 0.0

    @property
    def net(self) -> float:
        return self.gross - self.fees - self.slippage - self.funding

    def move_to(self, price: float) -> None:
        if self.position:
            self.gross += self.position * (price - self._mark) / self._entry
            self._mark = price

    def change(self, target: int, price: float) -> None:
        if target == self.position:
            return
        if self.position:
            self._pay(price / self._entry)
            self.trades += 1
        self.position = target
        if target:
            self._entry = self._mark = price
            self._pay(1.0)

    def pay_funding(self, rate_pct: Decimal, price: float) -> None:
        self.funding += self.position * float(rate_pct) / 100 / _HOURS_PER_RATE * price / self._entry

    def _pay(self, value: float) -> None:
        self.fees += self._fee_rate * value
        self.slippage += self._slippage * value


def run_targets(
    bars: Sequence[Candle],
    strategy: TargetStrategy,
    funding: Mapping[datetime, Decimal],
    costs: Costs,
    start: datetime,
    end: datetime,
) -> LabResult:
    """Trade the bars opening in [start, end). A target is decided after a bar closes and filled at the next open.

    Earlier bars are only history for the first decisions. A position open at the end is closed at the last close.
    """
    book = _Book(costs)
    daily: dict[date, float] = {}
    first = next((i for i, bar in enumerate(bars) if bar.open_time >= start), len(bars))
    last = next((i for i in range(first, len(bars)) if bars[i].open_time >= end), len(bars)) - 1
    for i in range(first, last + 1):
        bar, before = bars[i], book.net
        opened, closed = float(bar.open), float(bar.close)
        book.move_to(opened)
        if i > 0:
            book.change(strategy.target(bars[max(0, i - strategy.history) : i], book.position), opened)
        if book.position:
            for hour in range(strategy.bar // _HOUR):
                at = bar.open_time + hour * _HOUR
                if at not in funding:
                    raise MissingFunding(f"no funding rate for {at.isoformat()}")
                book.pay_funding(funding[at], opened)
        book.move_to(closed)
        if i == last:
            book.change(0, closed)
        day = bar.open_time.date()
        daily[day] = daily.get(day, 0.0) + book.net - before
    return LabResult(daily, book.trades, book.gross, book.fees, book.slippage, book.funding, book.net)
