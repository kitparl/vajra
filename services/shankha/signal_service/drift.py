"""Feature drift of the shadow model: do live features still look like its training data? Monitoring only.

The reference comes from the model bundle (research-service, `drift_reference`): per feature, 9 bin edges and the
training proportion of each of the 10 bins. Bins are right-open (`value < edge` falls in the lower bin), the same
rule research-service used to build the reference. Nothing here blocks or changes a signal, order or limit.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

BINS = 10
DRIFT_WINDOW = 200
# PSI noise on unchanged data is about chi2(9)/n per feature: ~0.18 at n=50, so a smaller window alerts falsely
DRIFT_MIN_SAMPLES = DRIFT_WINDOW
PSI_WARN = 0.1  # conventional PSI bands; first guesses, not tuned
PSI_ALERT = 0.25
_FLOOR = 1e-4  # an empty bin must not divide by zero or take ln(0)

NO_REFERENCE = "no_reference"
INSUFFICIENT_DATA = "insufficient_data"
OK = "ok"
WARN = "warn"
ALERT = "alert"
_SEVERITY = (OK, WARN, ALERT)


@dataclass(frozen=True)
class FeatureDrift:
    name: str
    psi: float
    status: str


@dataclass(frozen=True)
class DriftReport:
    status: str
    samples: int
    features: list[FeatureDrift]


def psi(edges: Sequence[float], expected: Sequence[float], values: Sequence[float]) -> float:
    """Population Stability Index of `values` against the reference bins."""
    counts = np.bincount(np.searchsorted(edges, values, side="right"), minlength=BINS)
    actual = np.maximum(counts / len(values), _FLOOR)
    reference = np.maximum(np.asarray(expected, dtype=float), _FLOOR)
    return float(np.sum((actual - reference) * np.log(actual / reference)))


def _status(value: float) -> str:
    if value > PSI_ALERT:
        return ALERT
    return WARN if value >= PSI_WARN else OK


def drift_report(reference: dict[str, Any] | None, rows: Sequence[dict[str, float]]) -> DriftReport:
    if reference is None:
        return DriftReport(NO_REFERENCE, len(rows), [])
    if len(rows) < DRIFT_MIN_SAMPLES:
        return DriftReport(INSUFFICIENT_DATA, len(rows), [])
    features = []
    for name, bins in reference.items():
        value = psi(bins["edges"], bins["expected"], [row[name] for row in rows])
        features.append(FeatureDrift(name, value, _status(value)))
    worst = max((f.status for f in features), key=_SEVERITY.index, default=OK)
    return DriftReport(worst, len(rows), features)
