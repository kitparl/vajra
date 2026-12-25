from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from research_service.backtester import run_backtest
from research_service.target_backtest import Costs, MissingFunding, run_targets
from vajra_strategies import Candle, SmaCross
from vajra_strategies.targets import SmaBaseline

T0 = datetime(2025, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)
FREE = Costs(D(0), D(0))


class _Script:
    """Target after the close of bar n is plan[n]."""

    name, mode, bar, history = "script", "long_short", HOUR, 1

    def __init__(self, plan: Sequence[int]) -> None:
        self.plan = plan

    def target(self, closed: Sequence[Candle], current: int) -> int:
        index = (closed[-1].open_time - T0) // HOUR
        return self.plan[index] if index < len(self.plan) else current


def _bars(prices: Sequence[tuple[float, float]]) -> list[Candle]:
    """(open, close) of each hourly bar."""
    return [
        Candle(T0 + i * HOUR, D(str(o)), D(str(max(o, c))), D(str(min(o, c))), D(str(c)), D(1))
        for i, (o, c) in enumerate(prices)
    ]


def _funding(bars: Sequence[Candle], rate: str = "0") -> dict[datetime, D]:
    return {b.open_time: D(rate) for b in bars}


def _run(
    plan: Sequence[int], prices: Sequence[tuple[float, float]], costs: Costs = FREE, rate: str = "0", start: int = 0
):
    bars = _bars(prices)
    return run_targets(bars, _Script(plan), _funding(bars, rate), costs, T0 + start * HOUR, bars[-1].open_time + HOUR)


PRICES = [(100, 100), (100, 110), (120, 120), (130, 130)]


def test_long_trade_is_filled_at_the_next_open() -> None:
    result = _run([1, 1, 0, 0], PRICES)

    assert (result.trades, result.gross, result.net) == (1, pytest.approx(0.30), pytest.approx(0.30))


def test_short_trade_earns_when_the_price_falls() -> None:
    result = _run([-1, -1, 0, 0], [(100, 100), (100, 95), (90, 90), (80, 80)])

    assert result.net == pytest.approx(0.20)


def test_fees_and_slippage_on_both_sides() -> None:
    result = _run([1, 1, 0, 0], PRICES, Costs(D("0.001"), D("10")))

    assert result.fees == pytest.approx(0.001 + 0.001 * 1.3)
    assert result.slippage == pytest.approx(0.001 + 0.001 * 1.3)
    assert result.net == pytest.approx(0.30 - 2 * 0.0023)
    assert Costs().doubled() == Costs(D("0.0010"), D("4"))


def test_a_flip_closes_and_opens() -> None:
    result = _run([1, -1, 0, 0], PRICES, Costs(D("0.001"), D(0)))

    # long 100 -> 120, then short 120 -> 130
    assert result.trades == 2
    assert result.gross == pytest.approx(0.20 - 10 / 120)
    assert result.fees == pytest.approx(0.001 * (1 + 1.2 + 1 + 130 / 120))


@pytest.mark.parametrize(
    ("side", "rate", "expected"), [(1, "0.08", 2), (-1, "0.08", -2), (1, "-0.08", -2), (-1, "-0.08", 2)]
)
def test_longs_pay_positive_funding_and_shorts_receive_it(side: int, rate: str, expected: int) -> None:
    flat = [(100, 100)] * 4
    result = _run([side, side, 0, 0], flat, rate=rate)

    # held for two hours at 0.08% per 8 hours = 0.01% an hour
    assert result.funding == pytest.approx(expected * 0.0001)
    assert result.net == pytest.approx(-expected * 0.0001)


def test_missing_funding_stops_the_run() -> None:
    bars = _bars(PRICES)

    with pytest.raises(MissingFunding, match="2025-01-01T01"):
        run_targets(bars, _Script([1, 1, 0, 0]), {}, FREE, T0, bars[-1].open_time + HOUR)


def test_open_position_is_closed_at_the_end_with_costs() -> None:
    result = _run([1, 1, 1, 1], PRICES, Costs(D("0.001"), D(0)))

    assert result.trades == 1
    assert result.net == pytest.approx(0.30 - 0.001 - 0.0013)


def test_daily_values_mark_to_market_and_add_up() -> None:
    prices = [(100 + i, 101 + i) for i in range(72)]
    result = _run([1] * 60 + [0] * 12, prices, Costs(D("0.001"), D("5")), rate="0.01")

    assert set(result.daily) == {date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)}
    assert all(value != 0 for value in result.daily.values())
    assert sum(result.daily.values()) == pytest.approx(result.net)
    assert result.net == pytest.approx(result.gross - result.fees - result.slippage - result.funding)


def test_quiet_days_count_as_zero() -> None:
    result = _run([0] * 72, [(100, 100)] * 72)

    assert result.daily == {date(2025, 1, d): 0.0 for d in (1, 2, 3)}


def test_bars_before_the_start_only_warm_up() -> None:
    prices = [(100, 100), (200, 200), (200, 220), (220, 220)]

    # the target decided on the last warm-up bar is filled at the start
    result = _run([1, 1, 0, 0], prices, start=2)

    assert result.trades == 1
    assert result.gross == pytest.approx(0.10)


def test_later_bars_never_change_earlier_days() -> None:
    prices = [(100 + (i * 7) % 13, 100 + (i * 5) % 11) for i in range(24 * 12)]
    changed = [*prices[: 24 * 8], *[(o * 3, c * 3) for o, c in prices[24 * 8 :]]]
    results = []
    for series in (prices, changed):
        bars = _bars(series)
        results.append(run_targets(bars, SmaBaseline(), _funding(bars), Costs(), T0, bars[-1].open_time + HOUR))

    # the fill of the last unchanged day's final decision belongs to the next day
    kept = [date(2025, 1, d) for d in range(1, 9)]
    assert [results[0].daily[d] for d in kept] == [results[1].daily[d] for d in kept]
    assert results[0].trades > 0


def test_agrees_with_the_existing_backtester_for_sma() -> None:
    prices = [(1000 + (i * 37) % 101 + i % 200, 1000 + (i * 53) % 97 + i % 200) for i in range(2000)]
    bars = _bars(prices)

    class _Hourly(SmaCross):
        @property
        def max_span(self) -> timedelta:
            return (self.slow + 5) * HOUR

    old = run_backtest(bars, _Hourly(), D(1), D("0.0005"), D(2))
    new = run_targets(bars, SmaBaseline(), _funding(bars), Costs(), T0, bars[-1].open_time + HOUR)

    assert new.trades == len(old.trades) > 5
    assert new.net == pytest.approx(sum(float(t.pnl / t.entry_price) for t in old.trades), abs=1e-4 * new.trades)
