import random
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from vajra_strategies import Candle
from vajra_strategies.targets import Breakout, MeanReversion, Momentum, SmaBaseline, TargetStrategy

T0 = datetime(2025, 1, 1, tzinfo=UTC)
ALL: list[TargetStrategy] = [
    SmaBaseline(),
    *(kind(short) for kind in (Breakout, Momentum, MeanReversion) for short in (False, True)),
]


def _bars(strategy: TargetStrategy, closes: Sequence[float]) -> list[Candle]:
    """Bars whose high and low are 1 above and below the close."""
    return [
        Candle(
            T0 + i * strategy.bar,
            Decimal(str(c)),
            Decimal(str(c + 1)),
            Decimal(str(c - 1)),
            Decimal(str(c)),
            Decimal(1),
        )
        for i, c in enumerate(closes)
    ]


def _target(strategy: TargetStrategy, closes: Sequence[float], current: int = 0) -> int:
    return strategy.target(_bars(strategy, closes), current)


def test_breakout_uses_twenty_days_in_and_ten_days_out() -> None:
    long_only, both = Breakout(False), Breakout(True)
    flat = [100.0] * 120
    assert _target(both, [*flat, 101]) == 0  # the old high itself is not a breakout
    assert _target(both, [*flat, 101.5]) == 1
    assert (_target(both, [*flat, 98.5]), _target(long_only, [*flat, 98.5])) == (-1, 0)

    rising = [50.0] * 60 + [100.0] * 60  # 20-day low 49, 10-day low 99
    assert _target(both, [*rising, 99.5], current=1) == 1
    assert _target(both, [*rising, 98.5], current=1) == 0
    assert _target(both, [*rising, 48], current=1) == -1
    falling = [150.0] * 60 + [100.0] * 60
    assert _target(both, [*falling, 101.5], current=-1) == 0
    assert _target(both, [*falling, 100.5], current=-1) == -1


def test_momentum_compares_with_28_days_ago() -> None:
    closes = [100.0, *[500.0] * 27]
    assert _target(Momentum(True), [*closes, 101]) == 1
    assert (_target(Momentum(True), [*closes, 99]), _target(Momentum(False), [*closes, 99])) == (-1, 0)
    assert _target(Momentum(True), [*closes, 100], current=1) == 1


def test_mean_reversion_buys_a_sharp_fall_and_leaves_at_the_mean() -> None:
    calm = [99.0, 101.0] * 23 + [99.0]  # 47 bars
    both, long_only = MeanReversion(True), MeanReversion(False)
    assert _target(both, [*calm, 99]) == 0
    assert _target(both, [*calm, 90]) == 1
    assert (_target(both, [*calm, 110]), _target(long_only, [*calm, 110])) == (-1, 0)
    assert _target(both, [*calm, 98], current=1) == 1
    assert _target(both, [*calm, 101], current=1) == 0
    assert _target(both, [*calm, 102], current=-1) == -1
    assert _target(both, [*calm, 99], current=-1) == 0


def test_sma_baseline_follows_the_live_rule_on_hourly_bars() -> None:
    strategy = SmaBaseline()
    crossing_up = [100.0] * 60 + [101]
    assert _target(strategy, crossing_up) == 1
    assert _target(strategy, [100.0] * 60 + [99], current=1) == 0
    assert _target(strategy, [*crossing_up[1:], 102], current=1) == 1


@pytest.mark.parametrize("strategy", ALL, ids=lambda s: f"{s.name}-{s.mode}")
def test_rules_every_strategy_must_keep(strategy: TargetStrategy) -> None:
    rng = random.Random(7)
    price, closes = 1000.0, []
    for _ in range(1000):
        price += rng.choice([-9, -4, 4, 9]) + (25 if rng.random() < 0.05 else 0) - (25 if rng.random() < 0.05 else 0)
        closes.append(price)
    bars = _bars(strategy, closes)
    current, seen = 0, set()
    for i in range(strategy.history, len(bars) + 1):
        current = strategy.target(bars[i - strategy.history : i], current)
        seen.add(current)
        assert strategy.target(bars[:i], current) == strategy.target(bars[i - strategy.history : i], current)

    assert seen <= ({-1, 0, 1} if strategy.mode == "long_short" else {0, 1})
    assert 1 in seen
    assert strategy.target(bars[: strategy.history - 1], 0) == 0
    assert _target(strategy, [100.0] * strategy.history) == 0
