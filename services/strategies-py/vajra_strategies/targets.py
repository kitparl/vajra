"""Strategies for the Strategy Lab (0051): each names the position it wants after every closed bar.

Pure rules with fixed parameters. The target is -1 (short), 0 (flat) or 1 (long); only the last `history` bars are read.
"""

from collections.abc import Sequence
from datetime import timedelta
from statistics import fmean, pstdev
from typing import Protocol

from vajra_strategies.candle import Candle
from vajra_strategies.sma_cross import SmaCross

LONG_ONLY = "long_only"
LONG_SHORT = "long_short"
_HOUR = timedelta(hours=1)


class TargetStrategy(Protocol):
    name: str
    mode: str
    bar: timedelta
    history: int

    def target(self, closed: Sequence[Candle], current: int) -> int:
        """Wanted position after the newest closed bar; 0 while there are fewer than `history` bars."""
        ...


class _LongShort:
    def __init__(self, allow_short: bool) -> None:
        self.mode = LONG_SHORT if allow_short else LONG_ONLY
        self._short = -1 if allow_short else 0


class Breakout(_LongShort):
    """Long above the 20-day high, out below the 10-day low; short is the mirror."""

    name = "breakout"
    bar = 4 * _HOUR
    entry_bars = 120
    exit_bars = 60
    history = entry_bars + 1

    def target(self, closed: Sequence[Candle], current: int) -> int:
        if len(closed) < self.history:
            return 0
        close, before = closed[-1].close, closed[-self.history : -1]
        if close > max(c.high for c in before):
            return 1
        if close < min(c.low for c in before):
            return self._short
        recent = before[-self.exit_bars :]
        if current == 1 and close < min(c.low for c in recent):
            return 0
        if current == -1 and close > max(c.high for c in recent):
            return 0
        return current


class Momentum(_LongShort):
    """Long while the close is above the close 28 days ago, otherwise short or flat."""

    name = "momentum"
    bar = 24 * _HOUR
    history = 28 + 1

    def target(self, closed: Sequence[Candle], current: int) -> int:
        if len(closed) < self.history:
            return 0
        now, then = closed[-1].close, closed[-self.history].close
        if now == then:
            return current
        return 1 if now > then else self._short


class MeanReversion(_LongShort):
    """Long when the close is over 2 standard deviations below the 48-bar mean, out at the mean; short is the mirror."""

    name = "mean_reversion"
    bar = _HOUR
    history = 48
    deviations = 2

    def target(self, closed: Sequence[Candle], current: int) -> int:
        if len(closed) < self.history:
            return 0
        closes = [float(c.close) for c in closed[-self.history :]]
        distance, limit = closes[-1] - fmean(closes), self.deviations * pstdev(closes)
        if distance < -limit:
            return 1
        if distance > limit:
            return self._short
        if current * distance >= 0:  # a long at or above the mean, a short at or below it
            return 0
        return current


class _HourlySmaCross(SmaCross):
    @property
    def max_span(self) -> timedelta:
        return (self.slow + 5) * _HOUR


class SmaBaseline:
    """Today's SMA 20/60 rule on hourly bars, for comparison."""

    name = "sma_cross"
    mode = LONG_ONLY
    bar = _HOUR

    def __init__(self) -> None:
        self._rule = _HourlySmaCross()
        self.history = self._rule.min_candles

    def target(self, closed: Sequence[Candle], current: int) -> int:
        side = self._rule.decide(closed, current)
        if side is None:
            return current
        return 1 if side == "BUY" else 0
