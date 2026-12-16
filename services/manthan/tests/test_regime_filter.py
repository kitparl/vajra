"""Regime filter core: samples, walk-forward folds, filtered evaluation, final model.

Synthetic candles: 10-minute blocks, fast=2 slow=3, fee 0, slippage 0, contract value 1.
Each block decides BUY on its 5th candle (minute 4) and sells soon after:
  win block  b,b,b,b,b+1,b+4,b+4,b+3,b+3,b+3 -> fill b+1, SELL decided minute 7, exit b+3: pnl +2
  lose block b,b,b,b,b+1,b-2,b-2,b-2,b-2,b-2 -> fill b+1, SELL decided minute 5, exit b-2: pnl -3
Blocks deciding in UTC hours 0-11 win, hours 12-23 lose, so every day has 72 winners and 72 losers,
and the label is learnable from `hour_utc` at decision time. Decisions before candle 240 have no features.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
import research_service.regime_filter as regime_filter
from research_service.backtester import run_backtest
from research_service.regime_filter import (
    Fold,
    OosPrediction,
    RegimeFilterParams,
    Sample,
    WalkForwardResult,
    build_samples,
    evaluate,
    run_experiment,
    train_final,
    walk_forward,
)
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import FEATURE_NAMES, entry_features

T0 = datetime(2026, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)
MIN = timedelta(minutes=1)
D = Decimal

WIN = (0, 0, 0, 0, 1, 4, 4, 3, 3, 3)
LOSE = (0, 0, 0, 0, 1, -2, -2, -2, -2, -2)
# BUY decided at minute 4; fast == slow at minute 6 (no SELL), so minute 7 is a second BUY cross that only
# a flat run takes; SELL decided at minute 8. Baseline enters at 4 only; with 4 blocked, the entry is at 7.
DOUBLE = (0, 0, 0, 0, 1, 1, 1, 2, -1, -1)


def _params(**overrides: object) -> RegimeFilterParams:
    values: dict[str, object] = {
        "fast": 2,
        "slow": 3,
        "slippage_bps": D(0),
        "fee_rate": D(0),
        "contract_value": D(1),
        "train_days": 1,
        "test_days": 1,
    }
    values.update(overrides)
    return RegimeFilterParams(**values)  # type: ignore[arg-type]


def _hourly(start: datetime) -> tuple[int, ...]:
    return WIN if start.hour < 12 else LOSE


def _blocks(
    minutes: int, skip: range = range(0), pattern: Callable[[datetime], tuple[int, ...]] = _hourly
) -> list[Candle]:
    """Block series of `minutes` candles from T0; minutes in `skip` are left out (a data gap)."""
    candles: list[Candle] = []
    base = D(1000)
    prev = base
    for start in range(0, minutes, 10):
        offsets = pattern(T0 + start * MIN)
        for k, offset in enumerate(offsets):
            minute = start + k
            close = base + offset
            if minute < minutes and minute not in skip:
                candles.append(Candle(T0 + minute * MIN, prev, max(prev, close), min(prev, close), close, D(1)))
            prev = close
        base += offsets[-1]
    return candles


def _sample(minute: int, label: int, exit_after: int = 5, closed_at_end: bool = False) -> Sample:
    decision = T0 + minute * MIN
    return Sample(decision, [float(label)] * len(FEATURE_NAMES), label, decision + exit_after * MIN, closed_at_end)


def _day_samples(day: int, count: int, label: int | None = None) -> list[Sample]:
    """`count` samples spread over `day`, labels alternating unless fixed."""
    return [_sample(day * 1440 + i, i % 2 if label is None else label) for i in range(count)]


class _FakeModel:
    def __init__(self, prob: float) -> None:
        self.prob = prob
        self.rows: list[list[float]] = []

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        self.rows.extend(x.tolist())
        return np.array([[1 - self.prob, self.prob]] * len(x))


class _Alternating(_FakeModel):
    """Rejects the 1st, 3rd, ... entry it is asked about and allows the 2nd, 4th, ..."""

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        self.prob = 0.0 if len(self.rows) % 2 == 0 else 1.0
        return super().predict_proba(x)


def _features(candles: list[Candle], minute: int) -> list[float]:
    index = next(i for i, c in enumerate(candles) if c.open_time == T0 + minute * MIN)
    values = entry_features(candles[: index + 1], 2, 3)
    assert values is not None
    return [values[name] for name in FEATURE_NAMES]


def _fold(day: int, model: object | None, skipped: str | None = None) -> Fold:
    return Fold(T0 + (day - 1) * DAY, T0 + day * DAY, T0 + (day + 1) * DAY, 0, 0, skipped, model)


# --- samples -------------------------------------------------------------------------------------


def test_samples_are_flat_buy_decisions_with_net_pnl_labels() -> None:
    candles = _blocks(2 * 1440)
    params = _params()

    samples = build_samples(candles, params)

    baseline = run_backtest(candles, SmaCross(2, 3), D(1), D(0), D(0))
    assert len(baseline.trades) == 288
    # decisions at minutes 4, 14, ..., 234 have fewer than 241 candles: no features, not samples
    assert len(samples) == 288 - 24
    assert [s.decision_time for s in samples] == [T0 + (m + 4) * MIN for m in range(240, 2 * 1440, 10)]
    for sample, trade in zip(samples, baseline.trades[24:], strict=True):
        assert sample.decision_time == trade.decision_time
        assert sample.exit_time == trade.exit_time
        assert sample.label == (1 if sample.decision_time.hour < 12 else 0)
        assert sample.label == (1 if trade.pnl > 0 else 0)
        index = next(i for i, c in enumerate(candles) if c.open_time == sample.decision_time)
        expected = entry_features(candles[: index + 1], 2, 3)
        assert expected is not None
        assert sample.features == [expected[name] for name in FEATURE_NAMES]
        assert sample.closed_at_end is False


def test_label_is_net_of_fees() -> None:
    candles = _blocks(250)  # one featured decision at minute 244, a win block (+2 gross at price ~1000)

    [cheap] = build_samples(candles, _params(fee_rate=D("0.0001")))  # fees ~0.2 -> net > 0
    [dear] = build_samples(candles, _params(fee_rate=D("0.001")))  # fees 1.001 + 1.003 > 2 -> net < 0

    assert cheap.label == 1
    assert dear.label == 0


def test_open_trade_at_end_is_marked_closed_at_end() -> None:
    candles = _blocks(1446)  # last block decides at minute 1444, fills at 1445, data ends before the SELL

    samples = build_samples(candles, _params())

    assert samples[-1].decision_time == T0 + 1444 * MIN
    assert samples[-1].closed_at_end is True
    assert not any(s.closed_at_end for s in samples[:-1])


# --- walk-forward ----------------------------------------------------------------------------------


def test_fold_layout_rolls_weekly_with_partial_tail_of_at_least_one_day() -> None:
    params = _params(train_days=30, test_days=7)

    long = walk_forward([], params, T0, T0 + 40 * DAY)
    short_tail = walk_forward([], params, T0, T0 + 37 * DAY + timedelta(hours=12))

    assert [(f.test_start, f.test_end) for f in long.folds] == [
        (T0 + 30 * DAY, T0 + 37 * DAY),
        (T0 + 37 * DAY, T0 + 40 * DAY),
    ]
    assert [f.train_start for f in long.folds] == [T0, T0 + 7 * DAY]
    assert [(f.test_start, f.test_end) for f in short_tail.folds] == [(T0 + 30 * DAY, T0 + 37 * DAY)]


def test_fold_skipped_below_100_or_single_class() -> None:
    params = _params()
    samples = _day_samples(0, 99) + _day_samples(1, 100) + _day_samples(2, 150, label=0) + _day_samples(3, 10)

    wf = walk_forward(samples, params, T0, T0 + 4 * DAY)

    assert [(f.n_train, f.n_test, f.skipped) for f in wf.folds] == [
        (99, 100, "too_few_samples"),
        (100, 150, None),
        (150, 10, "single_class"),
    ]
    assert [f.model is not None for f in wf.folds] == [False, True, False]
    # out-of-sample predictions only for the fold with a model, for its own test window
    assert [p.decision_time for p in wf.oos] == [s.decision_time for s in samples[199:349]]
    assert all(0.0 <= p.probability <= 1.0 for p in wf.oos)


def test_purge_drops_trades_overlapping_test_window() -> None:
    params = _params()
    train = _day_samples(0, 120)
    # decided inside the training window but exiting at or after the test start: their labels see the test window
    straddling = [_sample(1439, 1, exit_after=1), _sample(1438, 0, exit_after=3), _sample(1430, 1, exit_after=60)]
    nearly = [_sample(1437, 0, exit_after=2)]  # exits at 23:59, before the test window: kept

    wf = walk_forward(train + straddling + nearly + _day_samples(1, 5), params, T0, T0 + 2 * DAY)

    [fold] = wf.folds
    assert fold.n_train == 121
    assert fold.n_test == 5


def test_closed_at_end_excluded_from_training() -> None:
    params = _params()
    truncated = [_sample(500 + i, 1, closed_at_end=True) for i in range(30)]

    wf = walk_forward(_day_samples(0, 99) + truncated + _day_samples(1, 5), params, T0, T0 + 2 * DAY)
    assert [(f.n_train, f.skipped) for f in wf.folds] == [(99, "too_few_samples")]

    # final model: last train_days before range end, closed_at_end excluded, no purge needed
    end = T0 + 2 * DAY
    assert (
        train_final(
            _day_samples(1, 99) + [_sample(1440 + 900 + i, 1, closed_at_end=True) for i in range(30)], params, end
        )
        is None
    )
    assert train_final(_day_samples(1, 100), params, end) is not None
    assert train_final(_day_samples(1, 150, label=1), params, end) is None
    assert train_final(_day_samples(0, 150), params, end) is None  # older than the final training window


# --- filtered evaluation ---------------------------------------------------------------------------


def test_filtered_only_entry_uses_fold_model() -> None:
    candles = _blocks(3 * 1440)
    params = _params()
    rejecting, accepting = _FakeModel(0.49), _FakeModel(0.5)  # threshold 0.5: >= allows
    wf = WalkForwardResult([_fold(1, rejecting), _fold(2, accepting)], [])

    result = evaluate(candles, params, wf, T0 + DAY)

    # each model was asked exactly once per entry in its own test window, with that entry's features
    def features_for_day(day: int) -> list[list[float]]:
        rows = []
        for i, c in enumerate(candles):
            if day * 1440 <= (c.open_time - T0) // MIN < (day + 1) * 1440 and (c.open_time - T0) // MIN % 10 == 4:
                feats = entry_features(candles[: i + 1], 2, 3)
                assert feats is not None
                rows.append([feats[name] for name in FEATURE_NAMES])
        return rows

    assert rejecting.rows == features_for_day(1)
    assert accepting.rows == features_for_day(2)
    assert result.filtered["blocked"] == 144
    assert result.filtered["allowed_no_model"] == 0
    assert result.filtered["trades"] == 144  # day 2 only
    assert result.baseline["trades"] == 288


def test_no_model_entries_allowed_and_counted() -> None:
    gap = range(1500, 1510)  # day 1: the next 240 minutes of decisions have no features (window spans the gap)
    candles = _blocks(3 * 1440, skip=gap)
    params = _params()
    rejecting = _FakeModel(0.0)
    wf = WalkForwardResult([_fold(1, rejecting), _fold(2, None, "single_class")], [])

    result = evaluate(candles, params, wf, T0 + DAY)

    baseline = run_backtest(candles, SmaCross(2, 3), D(1), D(0), D(0))
    day1 = [t for t in baseline.trades if T0 + DAY <= t.decision_time < T0 + 2 * DAY]
    featureless = 0
    for trade in day1:
        index = next(i for i, c in enumerate(candles) if c.open_time == trade.decision_time)
        featureless += entry_features(candles[: index + 1], 2, 3) is None
    assert featureless == 24  # decisions at 1514 .. 1744
    assert len(rejecting.rows) == len(day1) - featureless
    assert result.filtered["blocked"] == len(day1) - featureless
    assert result.filtered["allowed_no_model"] == featureless + 144  # featureless in fold 1, all of day 2 (no model)
    assert result.filtered["trades"] == featureless + 144


def test_metrics_only_for_decisions_in_eval_period() -> None:
    candles = _blocks(3 * 1440)
    wf = WalkForwardResult([_fold(1, None, "too_few_samples"), _fold(2, None, "too_few_samples")], [])

    result = evaluate(candles, _params(), wf, T0 + DAY)

    # days 1-2 only: 144 winners (+2) and 144 losers (-3); day 0 trades are excluded
    assert result.baseline == {
        "trades": 288,
        "gross_pnl": "-144",
        "fees": "0",
        "net_pnl": "-144",
        # cumulative net: day 1 peaks at +144 then ends -72; day 2 climbs to +72 then ends -144 -> 144 - (-144)
        "max_drawdown_closed": "288",
        "win_rate": "0.5",
        "blocked": 0,
        "allowed_no_model": 0,
    }
    assert result.filtered == {**result.baseline, "allowed_no_model": 288}
    assert result.classifier == {"n": 0, "base_rate": None, "roc_auc": None, "precision": None, "recall": None}


def test_classifier_metrics_from_out_of_sample_predictions() -> None:
    oos = [
        OosPrediction(T0 + DAY + i * MIN, label, prob)
        for i, (label, prob) in enumerate([(1, 0.9), (1, 0.4), (0, 0.6), (0, 0.1)])
    ]
    wf = WalkForwardResult([_fold(1, None, "too_few_samples")], oos)

    result = evaluate(_blocks(2 * 1440), _params(), wf, T0 + DAY)

    # at 0.5: predicted positive 0.9 (tp), 0.6 (fp); missed 0.4 (fn). AUC: 3 of 4 positive/negative pairs ordered
    assert result.classifier == {"n": 4, "base_rate": 0.5, "roc_auc": 0.75, "precision": 0.5, "recall": 0.5}


# --- experiment ------------------------------------------------------------------------------------


def test_experiment_ok_learns_and_reports_out_of_sample() -> None:
    candles = _blocks(3 * 1440)

    result = run_experiment(candles, _params(), T0, T0 + 3 * DAY)

    assert result.status == "ok"
    assert result.reason is None
    assert result.final_model is not None
    metrics = result.metrics
    assert metrics["samples"] == {"total": 3 * 144 - 24, "no_features": 24, "closed_at_end": 0}
    assert [(f["n_train"], f["n_test"], f["skipped"]) for f in metrics["folds"]] == [(120, 144, None), (144, 144, None)]
    assert metrics["eval_start"] == (T0 + DAY).isoformat()
    assert metrics["final_model"] == {
        "train_start": (T0 + 2 * DAY).isoformat(),
        "train_end": (T0 + 3 * DAY).isoformat(),
        "n_train": 144,
        "skipped": None,
    }
    assert metrics["classifier"]["n"] == 288
    assert metrics["classifier"]["roc_auc"] > 0.8  # the hour rule is learnable out of sample (fold 1 misreads 08-11h)
    assert metrics["baseline"]["trades"] == 288
    assert D(metrics["filtered"]["net_pnl"]) > D(metrics["baseline"]["net_pnl"])


def test_run_experiment_result_carries_reference_for_every_feature() -> None:
    candles = _blocks(3 * 1440)

    result = run_experiment(candles, _params(), T0, T0 + 3 * DAY)

    assert result.drift_reference is not None
    assert list(result.drift_reference) == list(FEATURE_NAMES)


def test_no_final_model_gives_no_reference() -> None:
    candles = _blocks(4 * 1440, skip=range(3 * 1440 + 660, 4 * 1440))

    result = run_experiment(candles, _params(), T0, T0 + 4 * DAY)

    assert result.final_model is None
    assert result.drift_reference is None


def test_deterministic_with_fixed_random_state() -> None:
    candles = _blocks(3 * 1440)

    first = run_experiment(candles, _params(), T0, T0 + 3 * DAY)
    second = run_experiment(candles, _params(), T0, T0 + 3 * DAY)

    assert first.metrics == second.metrics
    probe = np.array([[0.0] * len(FEATURE_NAMES), [1.0] * len(FEATURE_NAMES)])
    assert first.final_model is not None and second.final_model is not None
    assert first.final_model.predict_proba(probe).tolist() == second.final_model.predict_proba(probe).tolist()


def test_all_folds_skipped_gives_failed_insufficient_data() -> None:
    candles = _blocks(3 * 1440)

    result = run_experiment(candles, _params(fee_rate=D("0.01")), T0, T0 + 3 * DAY)  # fees ~20/trade: all losers

    assert result.status == "failed"
    assert result.reason == "insufficient_data"
    assert result.final_model is None
    assert [f["skipped"] for f in result.metrics["folds"]] == ["single_class", "single_class"]


def test_no_fold_fits_in_range_gives_failed_insufficient_data() -> None:
    candles = _blocks(1440 + 720)  # test window would be half a day: below the 1-day minimum

    result = run_experiment(candles, _params(), T0, T0 + DAY + timedelta(hours=12))

    assert result.status == "failed"
    assert result.reason == "insufficient_data"
    assert result.metrics["folds"] == []


def test_ok_experiment_without_final_model_reports_reason() -> None:
    # 4 days, but the last day has a 13-hour data gap: folds 1-2 train fine, the final window has too few samples
    candles = _blocks(4 * 1440, skip=range(3 * 1440 + 660, 4 * 1440))

    result = run_experiment(candles, _params(), T0, T0 + 4 * DAY)

    assert result.status == "ok"
    assert result.final_model is None
    assert result.metrics["final_model"]["skipped"] == "too_few_samples"


# --- fix round 1 -----------------------------------------------------------------------------------


def test_filtered_only_entry_gets_prediction_from_its_fold_model() -> None:
    candles = _blocks(3 * 1440, pattern=lambda _: DOUBLE)
    day1, day2 = _Alternating(0.0), _FakeModel(1.0)
    wf = WalkForwardResult([_fold(1, day1), _fold(2, day2)], [])

    result = evaluate(candles, _params(), wf, T0 + DAY)

    baseline = run_backtest(candles, SmaCross(2, 3), D(1), D(0), D(0))
    baseline_decisions = {t.decision_time for t in baseline.trades}
    assert {(t.decision_time - T0) // MIN % 10 for t in baseline.trades} == {4}
    # day 1: each block's minute-4 entry is blocked, then the minute-7 cross (absent from the baseline) is asked
    assert day1.rows == [_features(candles, m + k) for m in range(1440, 2880, 10) for k in (4, 7)]
    assert all(T0 + (m + 7) * MIN not in baseline_decisions for m in range(1440, 2880, 10))
    assert day2.rows == [_features(candles, m + 4) for m in range(2880, 4320, 10)]
    assert result.filtered["blocked"] == 144
    assert result.filtered["trades"] == 288
    assert result.filtered["allowed_no_model"] == 0


def test_decision_on_fold_boundary_belongs_to_next_fold() -> None:
    boundary = T0 + 1444 * MIN  # a decision time
    samples = [_sample(1444, 1), *[_sample(4 + i, i % 2) for i in range(120)]]
    params = _params()
    folds = walk_forward(samples, params, T0 + 1444 * MIN - DAY, T0 + 1444 * MIN + 2 * DAY).folds
    assert [(f.test_start, f.n_test) for f in folds] == [(boundary, 1), (boundary + DAY, 0)]
    assert folds[0].n_train == 120  # decided at the boundary: test sample of fold 0, never its training sample

    candles = _blocks(3 * 1440)
    before, after = _FakeModel(0.0), _FakeModel(1.0)
    wf = WalkForwardResult(
        [
            Fold(boundary - 2 * DAY, boundary - DAY, boundary, 0, 0, None, before),
            Fold(boundary - DAY, boundary, boundary + DAY, 0, 0, None, after),
        ],
        [],
    )
    evaluate(candles, params, wf, T0 + DAY)
    assert after.rows[0] == _features(candles, 1444)
    assert _features(candles, 1444) not in before.rows
    assert before.rows[-1] == _features(candles, 1434)


def test_features_use_tail_slice_identical_to_full_history(monkeypatch: pytest.MonkeyPatch) -> None:
    candles = _blocks(2 * 1440)
    lengths: list[int] = []
    real = regime_filter.entry_features

    def spy(closed, fast, slow):  # type: ignore[no-untyped-def]
        lengths.append(len(closed))
        return real(closed, fast, slow)

    monkeypatch.setattr(regime_filter, "entry_features", spy)
    samples = build_samples(candles, _params())

    assert max(lengths) == max(240, 3 + 15) + 1
    for sample in samples:
        assert sample.features == _features(candles, (sample.decision_time - T0) // MIN)


def test_candles_not_strictly_increasing_fail_as_bad_candles() -> None:
    candles = _blocks(3 * 1440)
    duplicated = candles[:2000] + [candles[1999]] + candles[2000:]
    swapped = candles[:2000] + [candles[2001], candles[2000]] + candles[2002:]

    for bad in (duplicated, swapped):
        result = run_experiment(bad, _params(), T0, T0 + 3 * DAY)
        assert (result.status, result.reason, result.final_model) == ("failed", "bad_candles", None)
