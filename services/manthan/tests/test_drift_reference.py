import numpy as np
from research_service.drift_reference import BINS, bin_index, build_reference


def test_reference_has_ten_bins_per_feature_and_sums_to_one() -> None:
    rows = np.random.default_rng(0).normal(size=(500, 2)).tolist()

    reference = build_reference(rows, ["a", "b"])

    assert set(reference) == {"a", "b"}
    for feature in reference.values():
        edges, expected = feature["edges"], feature["expected"]
        assert len(edges) == BINS - 1
        assert edges == sorted(edges)
        assert len(expected) == BINS
        assert abs(sum(expected) - 1) < 1e-9
        assert all(abs(p - 0.1) < 0.02 for p in expected)


def test_constant_feature_does_not_raise() -> None:
    reference = build_reference([[5.0]] * 50, ["c"])

    expected = reference["c"]["expected"]
    assert len(reference["c"]["edges"]) == BINS - 1
    assert len(expected) == BINS
    assert abs(sum(expected) - 1) < 1e-9
    assert max(expected) == 1.0


def test_bin_index_right_open() -> None:
    edges = [1.0, 2.0]

    assert [bin_index(v, edges) for v in (0.5, 1.0, 1.5, 2.0, 3.0)] == [0, 1, 1, 2, 2]
