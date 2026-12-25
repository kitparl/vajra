"""Champion vs challenger: which shadow model was right on the trades where they disagreed.

Pure functions, monitoring only: the result never changes a model, a signal or an order.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from math import sqrt
from statistics import mean, stdev

MIN_DAYS = 14
MIN_DISAGREEMENTS = 30
MIN_STANDARD_ERRORS = 2  # a smaller difference is within the noise of a few lucky trades
NOT_ENOUGH_DATA = "not_enough_data"
NO_CLEAR_DIFFERENCE = "no_clear_difference"
CHALLENGER_BETTER = "challenger_better"
CHAMPION_BETTER = "champion_better"
_ZERO = Decimal(0)


@dataclass(frozen=True)
class Pair:
    """One virtual trade that is closed for both models, with each model's own verdict and net P&L."""

    decision_time: datetime
    champion_allow: bool
    champion_net: Decimal
    challenger_allow: bool
    challenger_net: Decimal


@dataclass(frozen=True)
class Comparison:
    """Nets count only the trades a model allowed; difference is challenger minus champion."""

    verdict: str
    days: int
    pairs: int
    disagreements: int
    champion_net: Decimal
    challenger_net: Decimal
    difference: Decimal


def compare(pairs: Sequence[Pair], now: datetime) -> Comparison:
    champion_net = sum((p.champion_net for p in pairs if p.champion_allow), _ZERO)
    challenger_net = sum((p.challenger_net for p in pairs if p.challenger_allow), _ZERO)
    gains = [
        p.challenger_net if p.challenger_allow else -p.champion_net
        for p in pairs
        if p.champion_allow != p.challenger_allow
    ]
    days = (now - min(p.decision_time for p in pairs)).days if pairs else 0
    enough = days >= MIN_DAYS and len(gains) >= MIN_DISAGREEMENTS
    return Comparison(
        verdict=_verdict(gains) if enough else NOT_ENOUGH_DATA,
        days=days,
        pairs=len(pairs),
        disagreements=len(gains),
        champion_net=champion_net,
        challenger_net=challenger_net,
        difference=challenger_net - champion_net,
    )


def _verdict(gains: Sequence[Decimal]) -> str:
    average = float(mean(gains))
    standard_error = float(stdev(gains)) / sqrt(len(gains))
    if abs(average) <= MIN_STANDARD_ERRORS * standard_error:
        return NO_CLEAR_DIFFERENCE
    return CHALLENGER_BETTER if average > 0 else CHAMPION_BETTER
