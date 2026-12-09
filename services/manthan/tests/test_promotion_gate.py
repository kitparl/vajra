from typing import Any

import pytest
from research_service.promotion_gate import (
    MAX_ERROR_RATE,
    MIN_SHADOW_DAYS,
    MIN_TRADES_PER_GROUP,
    GateReport,
    evaluate,
)

NAME, VERSION = "sma_regime_filter", 2
CHECK_ORDER = [
    "model_loaded",
    "version_matches",
    "enough_trades",
    "enough_days",
    "allowed_not_negative",
    "allowed_beats_blocked",
    "error_rate_ok",
]


def make_summary(**overrides: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "model": {"name": NAME, "version": VERSION, "loaded": True, "reason": None},
        "enabled": True,
        "since": "2026-11-01T00:00:00+00:00",
        "days_observed": 20,
        "counts": {
            "decisions": 100,
            "allowed": 60,
            "blocked": 40,
            "open": 0,
            "no_features": 0,
            "error": 1,
            "model_replaced": 0,
        },
        "allowed": {"trades": 30, "net_pnl": "12.5", "fees": "3", "win_rate": "0.5"},
        "blocked": {"trades": 30, "net_pnl": "-8", "fees": "3", "win_rate": "0.4"},
        "all": {"trades": 60, "net_pnl": "4.5", "fees": "6", "win_rate": "0.45"},
    }
    summary.update(overrides)
    return summary


def failed(report: GateReport) -> list[str]:
    return [c.name for c in report.checks if not c.passed]


def test_passing_summary_passes_with_checks_in_order() -> None:
    report = evaluate(make_summary(), NAME, VERSION)

    assert report.passed is True
    assert [c.name for c in report.checks] == CHECK_ORDER


@pytest.mark.parametrize(
    ("overrides", "expected_failed"),
    [
        ({"model": {"name": NAME, "version": VERSION, "loaded": False, "reason": "sha"}}, "model_loaded"),
        ({"model": {"name": NAME, "version": VERSION + 1, "loaded": True, "reason": None}}, "version_matches"),
        (
            {"allowed": {"trades": MIN_TRADES_PER_GROUP - 1, "net_pnl": "12.5", "fees": "3", "win_rate": "0.5"}},
            "enough_trades",
        ),
        (
            {"blocked": {"trades": MIN_TRADES_PER_GROUP - 1, "net_pnl": "-8", "fees": "3", "win_rate": "0.4"}},
            "enough_trades",
        ),
        ({"days_observed": MIN_SHADOW_DAYS - 1}, "enough_days"),
        (
            {"allowed": {"trades": 30, "net_pnl": "-0.01", "fees": "3", "win_rate": "0.5"}},
            "allowed_not_negative",
        ),
        (
            {"blocked": {"trades": 30, "net_pnl": "20", "fees": "3", "win_rate": "0.4"}},
            "allowed_beats_blocked",
        ),
    ],
)
def test_each_check_fails_alone(overrides: dict[str, Any], expected_failed: str) -> None:
    report = evaluate(make_summary(**overrides), NAME, VERSION)

    assert report.passed is False
    only = {expected_failed} | ({"allowed_beats_blocked"} if expected_failed == "allowed_not_negative" else set())
    assert set(failed(report)) <= only
    assert expected_failed in failed(report)


def test_error_rate_above_limit_fails() -> None:
    errors = int(100 * MAX_ERROR_RATE) + 1
    counts = {**make_summary()["counts"], "error": errors}

    report = evaluate(make_summary(counts=counts), NAME, VERSION)

    assert failed(report) == ["error_rate_ok"]


def test_zero_trades_fails_without_dividing_by_zero() -> None:
    empty = {"trades": 0, "net_pnl": "0", "fees": "0", "win_rate": None}
    counts = {**make_summary()["counts"], "decisions": 0, "error": 0}

    report = evaluate(make_summary(allowed=empty, blocked=empty, counts=counts, days_observed=0), NAME, VERSION)

    assert report.passed is False
    assert "enough_trades" in failed(report)


def test_not_loaded_does_not_raise_on_missing_numbers() -> None:
    summary = make_summary(model={"name": None, "version": None, "loaded": False, "reason": "off"})

    report = evaluate(summary, NAME, VERSION)

    assert report.passed is False
    assert "model_loaded" in failed(report)


def test_per_trade_comparison_not_totals() -> None:
    # allowed total is positive (30 over 30 trades = 1.00/trade) but blocked earns 1.50/trade over 60 trades
    allowed = {"trades": 30, "net_pnl": "30", "fees": "3", "win_rate": "0.5"}
    blocked = {"trades": 60, "net_pnl": "90", "fees": "3", "win_rate": "0.5"}

    report = evaluate(make_summary(allowed=allowed, blocked=blocked), NAME, VERSION)

    assert failed(report) == ["allowed_beats_blocked"]
