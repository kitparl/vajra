"""Per-feature reference distribution of a model's training set, for drift monitoring in signal-service.

Each feature gets the 9 interior deciles of its training values as bin edges and the training proportion of
each of the 10 bins. Bins are right-open (`value < edge` falls in the lower bin); signal-service's `psi` uses
the same rule, so the reference and the live values are binned identically.
"""

from collections.abc import Sequence

import numpy as np

BINS = 10


def bin_index(value: float, edges: Sequence[float]) -> int:
    return int(np.searchsorted(edges, value, side="right"))


def build_reference(rows: Sequence[Sequence[float]], feature_names: Sequence[str]) -> dict[str, dict[str, list[float]]]:
    matrix = np.asarray(rows, dtype=float)
    reference: dict[str, dict[str, list[float]]] = {}
    for column, name in enumerate(feature_names):
        values = matrix[:, column]
        edges = np.quantile(values, np.linspace(0.1, 0.9, BINS - 1))
        counts = np.bincount(np.searchsorted(edges, values, side="right"), minlength=BINS)
        reference[name] = {"edges": edges.tolist(), "expected": (counts / len(values)).tolist()}
    return reference
