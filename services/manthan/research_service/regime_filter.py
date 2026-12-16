"""Regime filter for SMA entries, built by meta-labeling with walk-forward training (Phase 6 slice 1).

Pure: no DB, no I/O, no wall clock. Every SMA BUY taken while flat in a baseline backtest is one sample:
features from `entry_features` on the closed candles up to the decision candle, label 1 when that trade's
net P&L after fees is positive. Folds are defined in time; each fold's model is trained only on samples
whose trade had exited before its test window starts (purge), and is used only inside that test window.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from threadpoolctl import threadpool_limits
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import FEATURE_NAMES, entry_features, history_needed

from research_service.backtest_store import plain
from research_service.backtester import BacktestResult, NotEnoughCandles, Trade, run_backtest
from research_service.drift_reference import build_reference

MIN_TRAIN_SAMPLES = 100
MIN_TEST_WINDOW = timedelta(days=1)  # a final partial test window shorter than this is dropped
INSUFFICIENT_DATA = "insufficient_data"
BAD_CANDLES = "bad_candles"


class ProbabilityModel(Protocol):
    def predict_proba(self, x: np.ndarray) -> np.ndarray: ...


@dataclass(frozen=True, kw_only=True)
class RegimeFilterParams:
    slippage_bps: Decimal
    fee_rate: Decimal  # resolved (the instrument's taker fee when the caller gave none)
    contract_value: Decimal
    fast: int = 20
    slow: int = 60
    threshold: float = 0.5
    train_days: int = 30
    test_days: int = 7
    random_state: int = 7


@dataclass(frozen=True)
class Sample:
    decision_time: datetime  # open time of the decision candle
    features: list[float]  # in FEATURE_NAMES order
    label: int  # 1 when the trade's net P&L after fees is > 0
    exit_time: datetime
    closed_at_end: bool  # label truncated by the end of data: never trained on


@dataclass(frozen=True)
class Fold:
    train_start: datetime
    test_start: datetime
    test_end: datetime
    n_train: int
    n_test: int
    skipped: str | None  # "too_few_samples" | "single_class" | None when a model was fitted
    model: ProbabilityModel | None

    def contains(self, at: datetime) -> bool:
        return self.test_start <= at < self.test_end


@dataclass(frozen=True)
class OosPrediction:
    decision_time: datetime
    label: int
    probability: float


@dataclass(frozen=True)
class WalkForwardResult:
    folds: list[Fold]
    oos: list[OosPrediction]  # out-of-sample probabilities of baseline samples in folds with a model


@dataclass(frozen=True)
class Evaluation:
    baseline: dict[str, Any]
    filtered: dict[str, Any]
    classifier: dict[str, Any]


@dataclass(frozen=True)
class ExperimentResult:
    status: Literal["ok", "failed"]
    reason: str | None
    metrics: dict[str, Any] = field(default_factory=dict)
    final_model: HistGradientBoostingClassifier | None = None
    drift_reference: dict[str, Any] | None = None


def _baseline(candles: Sequence[Candle], params: RegimeFilterParams) -> BacktestResult:
    return _backtest(candles, params, None)


def _backtest(
    candles: Sequence[Candle],
    params: RegimeFilterParams,
    entry_filter: Callable[[Sequence[Candle], datetime], bool] | None,
) -> BacktestResult:
    strategy = SmaCross(params.fast, params.slow)
    return run_backtest(
        candles, strategy, params.contract_value, params.fee_rate, params.slippage_bps, entry_filter=entry_filter
    )


def _features_at(candles: Sequence[Candle], index: int, params: RegimeFilterParams) -> list[float] | None:
    """Features for a decision on `candles[index]`, from the candles closed at that point and nothing later.

    Only the tail `entry_features` reads is sliced: same values as the full history, without O(n) copies.
    """
    start = max(0, index + 1 - history_needed(params.slow))
    values = entry_features(candles[start : index + 1], params.fast, params.slow)
    return None if values is None else [values[name] for name in FEATURE_NAMES]


def _index_by_time(candles: Sequence[Candle]) -> dict[datetime, int]:
    return {c.open_time: i for i, c in enumerate(candles)}


def _label_trades(
    candles: Sequence[Candle], params: RegimeFilterParams, trades: list[Trade]
) -> tuple[list[Sample], int]:
    """Samples for the baseline trades, and how many trades had no features (too little or gappy history)."""
    index = _index_by_time(candles)
    samples: list[Sample] = []
    no_features = 0
    for trade in trades:
        assert trade.decision_time is not None  # always set by run_backtest; None only for old stored rows
        features = _features_at(candles, index[trade.decision_time], params)
        if features is None:
            no_features += 1
            continue
        samples.append(Sample(trade.decision_time, features, int(trade.pnl > 0), trade.exit_time, trade.closed_at_end))
    return samples, no_features


def build_samples(candles: Sequence[Candle], params: RegimeFilterParams) -> list[Sample]:
    """One sample per baseline trade (a BUY taken while flat), labelled by its net P&L after fees."""
    samples, _ = _label_trades(candles, params, _baseline(candles, params).trades)
    return samples


def _skip_reason(train: list[Sample]) -> str | None:
    if len(train) < MIN_TRAIN_SAMPLES:
        return "too_few_samples"
    if len({s.label for s in train}) < 2:
        return "single_class"
    return None


def _fit(train: list[Sample], params: RegimeFilterParams) -> HistGradientBoostingClassifier:
    model = HistGradientBoostingClassifier(class_weight="balanced", random_state=params.random_state)
    model.fit(np.array([s.features for s in train]), np.array([s.label for s in train]))
    return model


def _test_windows(
    range_start: datetime, range_end: datetime, params: RegimeFilterParams
) -> list[tuple[datetime, datetime]]:
    windows = []
    test_start = range_start + timedelta(days=params.train_days)
    while test_start < range_end:
        test_end = min(test_start + timedelta(days=params.test_days), range_end)
        if test_end - test_start < MIN_TEST_WINDOW:
            break
        windows.append((test_start, test_end))
        test_start = test_end
    return windows


def walk_forward(
    samples: list[Sample], params: RegimeFilterParams, range_start: datetime, range_end: datetime
) -> WalkForwardResult:
    """Train on the previous `train_days`, test on the next `test_days`, rolling by `test_days`.

    Training samples must have exited before the test window starts (purge), so no label knows the test
    window; `closed_at_end` samples (truncated labels) are never trained on.
    """
    folds: list[Fold] = []
    oos: list[OosPrediction] = []
    for test_start, test_end in _test_windows(range_start, range_end, params):
        train_start = test_start - timedelta(days=params.train_days)
        train = [
            s
            for s in samples
            if train_start <= s.decision_time < test_start and s.exit_time < test_start and not s.closed_at_end
        ]
        test = [s for s in samples if test_start <= s.decision_time < test_end]
        skipped = _skip_reason(train)
        model = None if skipped else _fit(train, params)
        folds.append(Fold(train_start, test_start, test_end, len(train), len(test), skipped, model))
        if model is not None and test:
            probabilities = model.predict_proba(np.array([s.features for s in test]))[:, 1]
            oos.extend(
                OosPrediction(s.decision_time, s.label, float(p)) for s, p in zip(test, probabilities, strict=True)
            )
    return WalkForwardResult(folds, oos)


def _final_training_set(samples: list[Sample], params: RegimeFilterParams, range_end: datetime) -> list[Sample]:
    train_start = range_end - timedelta(days=params.train_days)
    return [s for s in samples if train_start <= s.decision_time < range_end and not s.closed_at_end]


def train_final(
    samples: list[Sample], params: RegimeFilterParams, range_end: datetime
) -> HistGradientBoostingClassifier | None:
    """The registry candidate: trained on the last `train_days` of the range. None if that data is too thin."""
    train = _final_training_set(samples, params, range_end)
    return None if _skip_reason(train) else _fit(train, params)


def _trade_metrics(trades: list[Trade]) -> dict[str, Any]:
    net = sum((t.pnl for t in trades), Decimal(0))
    fees = sum((t.fees for t in trades), Decimal(0))
    cumulative = peak = max_drawdown = Decimal(0)
    for trade in trades:
        cumulative += trade.pnl
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    wins = sum(1 for t in trades if t.pnl > 0)
    return {
        "trades": len(trades),
        "gross_pnl": plain(net + fees),
        "fees": plain(fees),
        "net_pnl": plain(net),
        # Drawdown of cumulative closed-trade net P&L, not the backtester's mark-to-market `max_drawdown`.
        "max_drawdown_closed": plain(max_drawdown),
        "win_rate": plain(Decimal(wins) / Decimal(len(trades))) if trades else None,
    }


def _in_eval(trades: list[Trade], eval_start: datetime) -> list[Trade]:
    return [t for t in trades if t.decision_time is not None and t.decision_time >= eval_start]


def _classifier_metrics(oos: list[OosPrediction], threshold: float) -> dict[str, Any]:
    labels = [p.label for p in oos]
    probabilities = [p.probability for p in oos]
    predicted = [p >= threshold for p in probabilities]
    true_positives = sum(1 for y, hit in zip(labels, predicted, strict=True) if hit and y == 1)
    positives = sum(labels)
    return {
        "n": len(oos),
        "base_rate": positives / len(oos) if oos else None,
        "roc_auc": float(roc_auc_score(labels, probabilities)) if len(set(labels)) == 2 else None,
        "precision": true_positives / sum(predicted) if any(predicted) else None,
        "recall": true_positives / positives if positives else None,
    }


def evaluate(
    candles: Sequence[Candle], params: RegimeFilterParams, wf: WalkForwardResult, eval_start: datetime
) -> Evaluation:
    """Baseline vs filtered backtest over the full candles; metrics only for decisions at or after `eval_start`.

    The filtered run asks, at each flat BUY, the model of the fold whose test window holds that decision, so
    entries that exist only in the filtered run still get an out-of-sample prediction. Entries with no fold
    model or no features are allowed and counted as `allowed_no_model`. Exits are never blocked.
    """
    index = _index_by_time(candles)
    counts = {"blocked": 0, "allowed_no_model": 0}

    def count(key: str, decision_time: datetime) -> None:
        if decision_time >= eval_start:
            counts[key] += 1

    def entry_filter(_closed: Sequence[Candle], decision_time: datetime) -> bool:
        # The backtester hands over only the `slow + 1` candles `decide` reads; features need a longer
        # history, so rebuild the closed candles at `decision_time` exactly as the samples were built.
        fold = next((f for f in wf.folds if f.contains(decision_time)), None)
        features = _features_at(candles, index[decision_time], params) if fold and fold.model else None
        if fold is None or fold.model is None or features is None:
            count("allowed_no_model", decision_time)
            return True
        allowed = float(fold.model.predict_proba(np.array([features]))[0, 1]) >= params.threshold
        if not allowed:
            count("blocked", decision_time)
        return allowed

    baseline = _baseline(candles, params)
    # one-row predictions: OpenMP thread start-up costs ~30x the prediction itself
    with threadpool_limits(limits=1, user_api="openmp"):
        filtered = _backtest(candles, params, entry_filter)
    return Evaluation(
        baseline={**_trade_metrics(_in_eval(baseline.trades, eval_start)), "blocked": 0, "allowed_no_model": 0},
        filtered={**_trade_metrics(_in_eval(filtered.trades, eval_start)), **counts},
        classifier=_classifier_metrics(wf.oos, params.threshold),
    )


def _fold_json(fold: Fold) -> dict[str, Any]:
    return {
        "train_start": fold.train_start.isoformat(),
        "test_start": fold.test_start.isoformat(),
        "test_end": fold.test_end.isoformat(),
        "n_train": fold.n_train,
        "n_test": fold.n_test,
        "skipped": fold.skipped,
    }


def run_experiment(
    candles: Sequence[Candle], params: RegimeFilterParams, range_start: datetime, range_end: datetime
) -> ExperimentResult:
    """Samples, walk-forward folds, out-of-sample evaluation and the final model for one range.

    Folds start at the first candle (or `range_start` if later), so missing leading data does not eat
    into the first training window. `failed` / `insufficient_data` when no fold could fit a model.
    """
    if any(a.open_time >= b.open_time for a, b in zip(candles, candles[1:], strict=False)):
        # a repeated open_time would map a decision to a later index: features from the future
        return ExperimentResult("failed", BAD_CANDLES, {"folds": []})
    try:
        baseline = _baseline(candles, params)
    except NotEnoughCandles:
        return ExperimentResult("failed", INSUFFICIENT_DATA, {"folds": []})
    samples, no_features = _label_trades(candles, params, baseline.trades)
    origin = max(range_start, candles[0].open_time)
    wf = walk_forward(samples, params, origin, range_end)
    metrics: dict[str, Any] = {
        "folds": [_fold_json(f) for f in wf.folds],
        "samples": {
            "total": len(samples),
            "no_features": no_features,
            "closed_at_end": sum(1 for s in samples if s.closed_at_end),
        },
    }
    if all(f.model is None for f in wf.folds):
        return ExperimentResult("failed", INSUFFICIENT_DATA, metrics)

    eval_start = origin + timedelta(days=params.train_days)
    evaluation = evaluate(candles, params, wf, eval_start)
    final_train = _final_training_set(samples, params, range_end)
    final_skipped = _skip_reason(final_train)
    metrics |= {
        "eval_start": eval_start.isoformat(),
        "baseline": evaluation.baseline,
        "filtered": evaluation.filtered,
        "classifier": evaluation.classifier,
        "final_model": {
            "train_start": (range_end - timedelta(days=params.train_days)).isoformat(),
            "train_end": range_end.isoformat(),
            "n_train": len(final_train),
            "skipped": final_skipped,
        },
    }
    if final_skipped:
        return ExperimentResult("ok", None, metrics)
    reference = build_reference([s.features for s in final_train], FEATURE_NAMES)
    return ExperimentResult("ok", None, metrics, _fit(final_train, params), reference)
