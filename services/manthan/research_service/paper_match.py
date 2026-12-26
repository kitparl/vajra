"""Matches paper trades with the backtest's and judges them by limits set before any report. Pure, no I/O."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from uuid import UUID

from vajra_common.core_client import SignalOrder
from vajra_strategies import Candle

from research_service.backtester import BacktestResult, Trade
from research_service.signal_client import PaperSignal
from research_service.strategy_lab import Check, Period

MIN_DAYS = 28
MAX_MISSING_CANDLES = 0.01
MIN_CAPTURED = 0.90
MAX_FILL_COST_BPS = Decimal(2)  # what the backtest assumes per fill
SEEN_LIVE = timedelta(minutes=4)  # signal-service never acts on an older candle (its MAX_SIGNAL_AGE)

CAPTURED = "captured"
OTHER_EXIT = "other exit"
EXPIRED = "expired"
NO_ORDER = "no order"
ALREADY_LONG = "already long"
SERVICE_OFF = "service off"
NO_SIGNAL = "no signal, reason unknown"

_MINUTE = timedelta(minutes=1)
_BPS = Decimal(10_000)
_ZERO = Decimal(0)


@dataclass(frozen=True)
class PaperMatch:
    """All money is per contract. Trades that are open at an edge of the period are not counted on either side."""

    backtest_trades: int
    outcomes: dict[str, int]  # what paper did with each backtest trade, most frequent first
    captured_share: float
    fill_cost_bps: Decimal | None  # average distance from the next open, positive is worse; None without fills
    matched_paper_net: Decimal
    matched_backtest_net: Decimal
    paper_net: Decimal  # every closed paper trade, not only the matched ones
    backtest_net: Decimal
    paper_trades: int
    only_paper: int
    unpaired_fills: int
    missing_candles: float


@dataclass(frozen=True)
class _Fill:
    candle_time: datetime
    side: str
    size: int
    price: Decimal
    fee: Decimal  # per contract


@dataclass(frozen=True)
class _PaperTrade:
    entry: _Fill
    exit: _Fill

    def net(self, contract_value: Decimal) -> Decimal:
        return (self.exit.price - self.entry.price) * contract_value - self.entry.fee - self.exit.fee


def match(
    candles: Sequence[Candle],
    period: Period,
    result: BacktestResult,
    signals: Sequence[PaperSignal],
    orders: Mapping[UUID, SignalOrder],
    crossings: Mapping[datetime, datetime],
    contract_value: Decimal,
) -> PaperMatch:
    """`candles` are those of the backtest, `crossings` maps a candle to when signal-service first looked at it."""
    next_candle = {candle.open_time: following for candle, following in pairwise(candles)}
    fills = _fills(signals, orders)
    paper = _pair(fills)
    paper_by_entry = {trade.entry.candle_time: trade for trade in paper}
    buys = {signal.candle_time: signal for signal in signals if signal.side == "BUY"}

    def outcome(trade: Trade, entry: datetime) -> str:
        signal = buys.get(entry)
        if signal is not None:
            order = orders.get(signal.signal_id)
            if order is None:
                return EXPIRED if signal.expired else NO_ORDER
            if order.filled_size == 0:
                return f"refused: {order.reason or order.state}"
            sold = paper_by_entry.get(entry)
            following = next_candle.get(sold.exit.candle_time) if sold else None
            return CAPTURED if following and following.open_time == trade.exit_time else OTHER_EXIT
        # proof first: a position that stayed open because the service was off is not the reason itself
        if entry in crossings and crossings[entry] - entry > SEEN_LIVE:
            return SERVICE_OFF
        return ALREADY_LONG if _holds(fills, entry) else NO_SIGNAL

    entries = {t.decision_time for t in result.trades}
    closed = [(t, t.decision_time) for t in result.trades if not t.closed_at_end and t.decision_time is not None]
    outcomes = Counter(outcome(trade, entry) for trade, entry in closed)
    captured = [(trade, paper_by_entry[entry]) for trade, entry in closed if outcome(trade, entry) == CAPTURED]
    return PaperMatch(
        backtest_trades=len(closed),
        outcomes=dict(outcomes.most_common()),
        captured_share=len(captured) / len(closed) if closed else 0.0,
        fill_cost_bps=_fill_cost(fills, next_candle),
        matched_paper_net=sum((sold.net(contract_value) for _, sold in captured), _ZERO),
        matched_backtest_net=sum((trade.pnl for trade, _ in captured), _ZERO),
        paper_net=sum((trade.net(contract_value) for trade in paper), _ZERO),
        backtest_net=sum((trade.pnl for trade, _ in closed), _ZERO),
        paper_trades=len(paper),
        only_paper=sum(trade.entry.candle_time not in entries for trade in paper),
        unpaired_fills=len(fills) - 2 * len(paper),
        missing_candles=_missing(candles, period),
    )


def judge(days: int, found: PaperMatch) -> list[Check]:
    cost = found.fill_cost_bps
    return [
        Check(f"at least {MIN_DAYS} days", days >= MIN_DAYS, str(days)),
        Check(
            f"at most {MAX_MISSING_CANDLES:.0%} of the candles missing",
            found.missing_candles <= MAX_MISSING_CANDLES,
            f"{found.missing_candles:.2%}",
        ),
        Check(
            f"at least {MIN_CAPTURED:.0%} of the backtest's trades captured",
            found.captured_share >= MIN_CAPTURED,
            f"{found.captured_share:.1%}",
        ),
        Check(
            f"fills at most {MAX_FILL_COST_BPS} bps worse than the next open",
            cost is not None and cost <= MAX_FILL_COST_BPS,
            "no fills" if cost is None else f"{cost:.2f} bps",
        ),
        Check("paper earns after fees", found.paper_net > 0, f"{found.paper_net:+.3f} USD per contract"),
    ]


def _fills(signals: Sequence[PaperSignal], orders: Mapping[UUID, SignalOrder]) -> list[_Fill]:
    """Filled signals, oldest first. An order that filled partly before it was cancelled is a fill too."""
    fills = []
    for signal in sorted(signals, key=lambda s: s.candle_time):
        order = orders.get(signal.signal_id)
        if order is None or order.filled_size == 0 or order.avg_fill_price is None:
            continue
        fee = order.fees / order.filled_size
        fills.append(_Fill(signal.candle_time, signal.side, order.filled_size, order.avg_fill_price, fee))
    return fills


def _pair(fills: Sequence[_Fill]) -> list[_PaperTrade]:
    """A BUY and the fill right after it, when that is a SELL of the same size."""
    return [
        _PaperTrade(first, second)
        for first, second in pairwise(fills)
        if (first.side, second.side) == ("BUY", "SELL") and first.size == second.size
    ]


def _holds(fills: Sequence[_Fill], at: datetime) -> bool:
    """Paper was long when the candle `at` was decided on: its newest earlier fill is a BUY."""
    earlier = [fill for fill in fills if fill.candle_time < at]
    return bool(earlier) and earlier[-1].side == "BUY"


def _fill_cost(fills: Sequence[_Fill], next_candle: Mapping[datetime, Candle]) -> Decimal | None:
    costs = [
        (fill.price / following.open - 1) * _BPS * (1 if fill.side == "BUY" else -1)
        for fill in fills
        if (following := next_candle.get(fill.candle_time)) is not None
    ]
    return sum(costs, _ZERO) / len(costs) if costs else None


def _missing(candles: Sequence[Candle], period: Period) -> float:
    """Share of the period's minutes without a candle, holes at its edges included."""
    start, end = period
    expected = (end - start) // _MINUTE
    return (expected - sum(start <= candle.open_time < end for candle in candles)) / expected
