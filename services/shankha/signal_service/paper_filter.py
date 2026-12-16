"""Entry eligibility for a frozen, operator-pinned paper model."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import entry_features

from signal_service.shadow_model import ShadowModel


@dataclass(frozen=True)
class PaperState:
    enabled: bool = False
    model: ShadowModel | None = None
    pin: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class PaperDecision:
    verdict: str
    reason: str | None = None
    features: dict[str, float] | None = None
    probability: float | None = None


def evaluate(model: ShadowModel, strategy: SmaCross, closed: Sequence[Candle]) -> PaperDecision:
    features = entry_features(closed, strategy.fast, strategy.slow)
    if features is None or not all(math.isfinite(value) for value in features.values()):
        return PaperDecision("no_features", "missing or invalid entry features")
    try:
        probability = model.probability(features)
    except Exception as error:
        return PaperDecision("error", f"inference failed: {type(error).__name__}", features)
    if not 0 <= probability <= 1:
        return PaperDecision("error", "invalid probability", features)
    verdict = "allow" if probability >= model.threshold else "block"
    return PaperDecision(verdict, features=features, probability=probability)
