from typing import Any

import numpy as np
import pytest
from signal_service.drift import PSI_ALERT, drift_report, psi
from vajra_strategies.features import FEATURE_NAMES

EDGES = [0.1 * i for i in range(1, 10)]
EXPECTED = [0.1] * 10


def _reference(*names: str) -> dict[str, Any]:
    return {name: {"edges": EDGES, "expected": EXPECTED} for name in names}


def _spread(count: int) -> list[float]:
    """Evenly over [0, 1): the same proportion in every bin as EXPECTED when count is a multiple of 10."""
    return [(i + 0.5) / count for i in range(count)]


def test_psi_identical_distribution_is_zero() -> None:
    assert psi(EDGES, EXPECTED, _spread(100)) < 1e-9


def test_psi_all_values_in_one_bin_is_above_alert() -> None:
    assert psi(EDGES, EXPECTED, [0.05] * 100) > PSI_ALERT


def test_psi_empty_bins_are_floored_not_raising() -> None:
    expected = [1.0] + [0.0] * 9  # a constant training feature

    assert psi(EDGES, expected, [0.05] * 10) < 1e-9
    assert 0 < psi(EDGES, expected, [0.95] * 10) < float("inf")


def test_value_on_edge_goes_to_upper_bin() -> None:
    expected = [0.0] * 9 + [1.0]  # all training mass in the top bin (value >= 0.9)

    assert psi(EDGES, expected, [0.9] * 10) < 1e-9


def test_no_reference() -> None:
    report = drift_report(None, [{"a": 0.5}] * 60)

    assert (report.status, report.samples, report.features) == ("no_reference", 60, [])


def test_insufficient_data() -> None:
    report = drift_report(_reference("a"), [{"a": v} for v in _spread(199)])

    assert (report.status, report.samples, report.features) == ("insufficient_data", 199, [])


def test_rows_from_reference_distribution_are_ok() -> None:
    report = drift_report(_reference("a", "b"), [{"a": v, "b": v} for v in _spread(200)])

    assert report.status == "ok"
    assert report.samples == 200
    assert [(f.name, f.status) for f in report.features] == [("a", "ok"), ("b", "ok")]


def test_one_shifted_feature_makes_overall_alert() -> None:
    report = drift_report(_reference("a", "b"), [{"a": v, "b": 5.0} for v in _spread(200)])

    assert report.status == "alert"
    assert {f.name: f.status for f in report.features} == {"a": "ok", "b": "alert"}


def test_overall_is_worst_feature_status() -> None:
    # 'b' moves a little mass: warn but not alert
    rows = [{"a": v, "b": v if i % 5 else 0.05} for i, v in enumerate(_spread(200))]

    report = drift_report(_reference("a", "b"), rows)

    by_name = {f.name: f for f in report.features}
    assert by_name["b"].status == "warn", by_name["b"].psi
    assert report.status == "warn"


def _random_reference_rows(count: int, seed: int) -> list[dict[str, float]]:
    """Undrifted live data: uniform on [0, 1), the distribution EDGES/EXPECTED describe."""
    rng = np.random.default_rng(seed)
    return [{name: float(rng.random()) for name in FEATURE_NAMES} for _ in range(count)]


@pytest.mark.parametrize("count", [50, 100, 199])
def test_undrifted_small_window_never_alerts(count: int) -> None:
    # PSI noise is about chi2(9)/n per feature: below the full window it alerts on unchanged data
    alerts = sum(
        drift_report(_reference(*FEATURE_NAMES), _random_reference_rows(count, s)).status == "alert" for s in range(20)
    )

    assert alerts == 0


def test_undrifted_full_window_never_alerts() -> None:
    alerts = sum(
        drift_report(_reference(*FEATURE_NAMES), _random_reference_rows(200, s)).status == "alert" for s in range(20)
    )

    assert alerts == 0
