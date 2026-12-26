from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from research_service import paper_match
from research_service.backtester import BacktestResult, Trade
from research_service.paper_match import PaperMatch, judge, match
from research_service.signal_client import PaperSignal
from vajra_common.core_client import SignalOrder
from vajra_strategies import Candle

T0 = datetime(2026, 12, 1, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
PRICE = Decimal(50_000)
CONTRACT = Decimal("0.001")
FEE = Decimal("0.025")


def _at(minute: int) -> datetime:
    return T0 + minute * MINUTE


def _candles(count: int = 100) -> list[Candle]:
    return [Candle(_at(i), PRICE, PRICE, PRICE, PRICE, Decimal(1)) for i in range(count)]


def _trade(buy: int, sell: int, pnl: str = "-0.07", closed_at_end: bool = False) -> Trade:
    """Decided on the candles `buy` and `sell`, filled at the open of the next one."""
    return Trade("BUY", _at(buy + 1), PRICE, _at(sell + 1), PRICE, 2 * FEE, Decimal(pnl), closed_at_end, _at(buy))


def _result(*trades: Trade) -> BacktestResult:
    net = sum((t.pnl for t in trades), Decimal(0))
    fees = sum((t.fees for t in trades), Decimal(0))
    return BacktestResult(list(trades), 100, 0, net + fees, fees, net, Decimal(0), None)


class _Paper:
    """Signals of the paper side and the orders they became."""

    def __init__(self) -> None:
        self.signals: list[PaperSignal] = []
        self.orders: dict[UUID, SignalOrder] = {}

    def signal(self, minute: int, side: str, order: SignalOrder | None = None, expired: bool = False) -> _Paper:
        signal = PaperSignal(UUID(int=len(self.signals) + 1), side, _at(minute), expired)
        self.signals.append(signal)
        if order is not None:
            self.orders[signal.signal_id] = order
        return self

    def fill(self, minute: int, side: str, price: Decimal = PRICE, size: int = 1, state: str = "FILLED") -> _Paper:
        return self.signal(minute, side, SignalOrder(state, None, size, price, FEE * size))


def _match(
    result: BacktestResult,
    paper: _Paper,
    crossings: dict[datetime, datetime] | None = None,
    candles: Sequence[Candle] | None = None,
    end: int = 100,
) -> PaperMatch:
    found = _candles() if candles is None else candles
    return match(found, (T0, _at(end)), result, paper.signals, paper.orders, crossings or {}, CONTRACT)


def _only(found: PaperMatch) -> str:
    assert sum(found.outcomes.values()) == found.backtest_trades == 1
    return next(iter(found.outcomes))


def test_same_entry_and_exit_is_captured() -> None:
    paper = _Paper().fill(10, "BUY", Decimal(50_000)).fill(20, "SELL", Decimal(50_100))

    found = _match(_result(_trade(10, 20)), paper)

    assert _only(found) == "captured"
    assert (found.captured_share, found.paper_trades, found.only_paper, found.unpaired_fills) == (1.0, 1, 0, 0)
    assert found.matched_paper_net == found.paper_net == Decimal("0.05")  # 100 * 0.001 - 2 * 0.025
    assert found.matched_backtest_net == found.backtest_net == Decimal("-0.07")


def test_late_exit_counts_in_the_paper_net_but_not_as_matched() -> None:
    paper = _Paper().fill(10, "BUY").fill(25, "SELL", Decimal(49_000))

    found = _match(_result(_trade(10, 20)), paper)

    assert _only(found) == "other exit"
    assert found.captured_share == 0.0
    assert (found.matched_paper_net, found.matched_backtest_net) == (Decimal(0), Decimal(0))
    assert found.paper_net == Decimal("-1.05")


def test_entry_that_is_still_open_on_paper_is_another_exit() -> None:
    found = _match(_result(_trade(10, 20)), _Paper().fill(10, "BUY"))

    assert _only(found) == "other exit"
    assert (found.paper_trades, found.unpaired_fills) == (0, 1)


@pytest.mark.parametrize(
    ("order", "outcome"),
    [
        (SignalOrder("RISK_REJECTED", "RISK_CHECK_FAILED", 0, None, Decimal(0)), "refused: RISK_CHECK_FAILED"),
        (SignalOrder("CANCELLED", None, 0, None, Decimal(0)), "refused: CANCELLED"),
        (None, "no order"),
    ],
)
def test_signal_that_was_not_filled_gives_its_reason(order: SignalOrder | None, outcome: str) -> None:
    assert _only(_match(_result(_trade(10, 20)), _Paper().signal(10, "BUY", order))) == outcome


def test_expired_signal() -> None:
    assert _only(_match(_result(_trade(10, 20)), _Paper().signal(10, "BUY", expired=True))) == "expired"


def test_paper_that_already_holds_a_position_cannot_buy_again() -> None:
    paper = _Paper().fill(5, "BUY").fill(30, "SELL")

    found = _match(_result(_trade(10, 20)), paper, {_at(10): _at(12)})

    assert _only(found) == "already long"
    assert found.only_paper == 1


def test_proven_downtime_comes_before_the_position_it_left_open() -> None:
    paper = _Paper().fill(5, "BUY").fill(30, "SELL")

    assert _only(_match(_result(_trade(10, 20)), paper, {_at(10): _at(50)})) == "service off"


def test_paper_is_flat_again_after_its_exit() -> None:
    paper = _Paper().fill(1, "BUY").fill(5, "SELL")

    assert _only(_match(_result(_trade(10, 20)), paper)) == "no signal, reason unknown"


@pytest.mark.parametrize(
    ("seen", "outcome"),
    [
        (timedelta(minutes=4, seconds=1), "service off"),
        (timedelta(minutes=4), "no signal, reason unknown"),
        (None, "no signal, reason unknown"),
    ],
)
def test_no_signal_is_downtime_only_with_proof(seen: timedelta | None, outcome: str) -> None:
    crossings = {} if seen is None else {_at(10): _at(10) + seen}

    assert _only(_match(_result(_trade(10, 20)), _Paper(), crossings)) == outcome


def test_partly_filled_then_cancelled_counts_per_contract() -> None:
    paper = _Paper().fill(10, "BUY", size=3, state="CANCELLED").fill(20, "SELL", Decimal(50_100), size=3)

    found = _match(_result(_trade(10, 20)), paper)

    assert _only(found) == "captured"
    assert found.paper_net == Decimal("0.05")


def test_legs_of_different_size_are_not_a_trade() -> None:
    found = _match(_result(_trade(10, 20)), _Paper().fill(10, "BUY", size=2).fill(20, "SELL", size=1))

    assert (found.paper_trades, found.unpaired_fills, found.paper_net) == (0, 2, Decimal(0))


def test_positions_over_the_edges_are_neither_missed_nor_a_loss() -> None:
    paper = _Paper().fill(2, "SELL").fill(90, "BUY")
    at_the_end = _trade(90, 99, "-5", closed_at_end=True)

    found = _match(_result(at_the_end), paper)

    assert (found.backtest_trades, found.outcomes, found.backtest_net) == (0, {}, Decimal(0))
    assert (found.paper_trades, found.only_paper, found.unpaired_fills, found.paper_net) == (0, 0, 2, Decimal(0))


def test_paper_trade_that_ran_past_the_backtest_end_is_not_only_paper() -> None:
    paper = _Paper().fill(90, "BUY").fill(95, "SELL")

    assert _match(_result(_trade(90, 99, closed_at_end=True)), paper).only_paper == 0


def test_nothing_at_all_is_a_clean_no() -> None:
    found = _match(_result(), _Paper())

    assert (found.captured_share, found.fill_cost_bps, found.paper_net) == (0.0, None, Decimal(0))
    assert [c.passed for c in judge(28, found)] == [True, True, False, False, False]


def test_fill_cost_is_the_average_distance_from_the_next_open_and_positive_is_worse() -> None:
    paper = _Paper().fill(10, "BUY", Decimal(50_005)).fill(20, "SELL", Decimal(49_985))  # 1 and 3 bps worse

    assert _match(_result(_trade(10, 20)), paper).fill_cost_bps == 2


def test_fill_on_the_newest_candle_has_no_next_open_yet() -> None:
    assert _match(_result(), _Paper().fill(99, "BUY", Decimal(60_000))).fill_cost_bps is None


def test_missing_candles_count_over_the_whole_period_also_at_its_edges() -> None:
    warm_up = [Candle(_at(i), PRICE, PRICE, PRICE, PRICE, Decimal(1)) for i in range(-60, 0)]
    stored = _candles(98)[1:50] + _candles(98)[51:]

    found = _match(_result(), _Paper(), candles=[*warm_up, *stored])

    assert found.missing_candles == pytest.approx(0.04)


GOOD = PaperMatch(
    backtest_trades=10,
    outcomes={"captured": 9, "service off": 1},
    captured_share=0.9,
    fill_cost_bps=Decimal(2),
    matched_paper_net=Decimal(1),
    matched_backtest_net=Decimal(1),
    paper_net=Decimal("0.01"),
    backtest_net=Decimal(1),
    paper_trades=9,
    only_paper=0,
    unpaired_fills=0,
    missing_candles=0.01,
)


def test_limits_are_the_agreed_ones() -> None:
    assert (paper_match.MIN_DAYS, paper_match.MAX_MISSING_CANDLES) == (28, 0.01)
    assert (paper_match.MIN_CAPTURED, paper_match.MAX_FILL_COST_BPS) == (0.90, Decimal(2))


def test_exactly_on_every_limit_passes() -> None:
    assert all(check.passed for check in judge(28, GOOD))


@pytest.mark.parametrize(
    ("days", "found", "failing"),
    [
        (27, GOOD, 0),
        (28, replace(GOOD, missing_candles=0.0101), 1),
        (28, replace(GOOD, captured_share=0.899), 2),
        (28, replace(GOOD, fill_cost_bps=Decimal("2.01")), 3),
        (28, replace(GOOD, paper_net=Decimal(0)), 4),
    ],
)
def test_one_step_beyond_a_limit_fails(days: int, found: PaperMatch, failing: int) -> None:
    assert [i for i, check in enumerate(judge(days, found)) if not check.passed] == [failing]


def test_exactly_one_percent_missing_is_not_spoiled_by_rounding() -> None:
    found = _match(_result(), _Paper(), candles=_candles(99))

    assert found.missing_candles <= paper_match.MAX_MISSING_CANDLES
