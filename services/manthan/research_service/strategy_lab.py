"""Strategy Lab: judge a fixed list of strategies on production history by rules set before any result (0051).

Run inside the container:
  python -m research_service.strategy_lab develop
  python -m research_service.strategy_lab open-locked <strategy> <mode>
"""

import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from math import sqrt
from statistics import fmean, stdev

from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle
from vajra_strategies.targets import Breakout, MeanReversion, Momentum, SmaBaseline, TargetStrategy

from research_service.bars import to_bars
from research_service.delta_history import SYMBOLS
from research_service.history_store import HistoryStore
from research_service.lab_store import LabStore, StrategyRun
from research_service.model_registry import code_hash
from research_service.target_backtest import Costs, LabResult, MissingFunding, run_targets

Period = tuple[datetime, datetime]
DEVELOPMENT: Period = (datetime(2024, 9, 1, tzinfo=UTC), datetime(2026, 6, 25, tzinfo=UTC))
LOCKED: Period = (datetime(2026, 6, 25, tzinfo=UTC), datetime(2026, 12, 25, tzinfo=UTC))
PARTS = 4
MIN_GOOD_PARTS = 3
MIN_STANDARD_ERRORS = 2


class LabRefused(Exception):
    """The run would break a rule of the lab."""


@dataclass(frozen=True)
class Check:
    rule: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Judgement:
    checks: list[Check]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)


Results = Mapping[str, LabResult]


def candidates() -> list[TargetStrategy]:
    """The complete list; a new idea is a new entry and a new recorded try."""
    return [SmaBaseline(), *(kind(short) for kind in (Breakout, Momentum, MeanReversion) for short in (False, True))]


def _together(results: Results) -> list[float]:
    """Daily net of half the money in each symbol, in date order."""
    days: list[date] = sorted({day for result in results.values() for day in result.daily})
    return [fmean(result.daily.get(day, 0.0) for result in results.values()) for day in days]


def _parts(daily: Sequence[float]) -> list[float]:
    size = len(daily) / PARTS
    return [sum(daily[round(i * size) : round((i + 1) * size)]) for i in range(PARTS)]


def _standard_errors(daily: Sequence[float]) -> float:
    """How many standard errors the average day is away from zero; 0 when it cannot be calculated."""
    if len(daily) < 2:
        return 0.0
    error = stdev(daily) / sqrt(len(daily))
    return fmean(daily) / error if error else 0.0


def judge_development(normal: Results, doubled: Results) -> Judgement:
    daily = _together(normal)
    parts, errors, doubled_net = _parts(daily), _standard_errors(daily), sum(_together(doubled))
    return Judgement(
        [
            Check(
                "every symbol earns",
                all(r.net > 0 for r in normal.values()),
                ", ".join(f"{symbol} {r.net:+.1%}" for symbol, r in normal.items()),
            ),
            Check(
                f"{MIN_GOOD_PARTS} of {PARTS} parts earn",
                sum(part > 0 for part in parts) >= MIN_GOOD_PARTS,
                ", ".join(f"{part:+.1%}" for part in parts),
            ),
            Check(
                f"at least {MIN_STANDARD_ERRORS} standard errors",
                errors >= MIN_STANDARD_ERRORS,
                f"{errors:.2f}",
            ),
            Check("earns with doubled costs", doubled_net > 0, f"{doubled_net:+.1%}"),
        ]
    )


def judge_locked(normal: Results, doubled: Results) -> Judgement:
    net, doubled_net = sum(_together(normal)), sum(_together(doubled))
    return Judgement(
        [
            Check("earns", net > 0, f"{net:+.1%}"),
            Check("earns with doubled costs", doubled_net > 0, f"{doubled_net:+.1%}"),
        ]
    )


def develop(history: HistoryStore, store: LabStore, code: str) -> list[StrategyRun]:
    """Judge every candidate on the development period and record each try."""
    _require_history(history, DEVELOPMENT)
    return [_run(history, store, strategy, "development", code) for strategy in candidates()]


def open_locked(history: HistoryStore, store: LabStore, name: str, mode: str, code: str) -> StrategyRun:
    """The only look at the locked period this strategy ever gets."""
    strategy = next((s for s in candidates() if (s.name, s.mode) == (name, mode)), None)
    if strategy is None:
        raise LabRefused(f"unknown strategy: {name} {mode}")
    if store.latest(name, mode, "locked") is not None:
        raise LabRefused(f"{name} {mode} has already opened the locked period")
    found = store.latest(name, mode, "development")
    if found is None:
        raise LabRefused(f"{name} {mode} has no development run")
    if not found.passed:
        raise LabRefused(f"{name} {mode} did not pass development")
    if found.code_hash != code:
        raise LabRefused("the code has changed since the development run: run develop again")
    _require_history(history, LOCKED)
    return _run(history, store, strategy, "locked", code)


def _require_history(history: HistoryStore, period: Period) -> None:
    for symbol in SYMBOLS:
        found = history.coverage(symbol)
        if found.last is None or found.last < period[1] - timedelta(minutes=1) or found.missing_minutes:
            raise LabRefused(f"{symbol} history is incomplete: run research_service.history_sync first")


def _run(history: HistoryStore, store: LabStore, strategy: TargetStrategy, phase: str, code: str) -> StrategyRun:
    period, judge = (LOCKED, judge_locked) if phase == "locked" else (DEVELOPMENT, judge_development)
    start, end = period
    normal, doubled, market = {}, {}, {}
    for symbol in SYMBOLS:
        warm_up = (strategy.history + 1) * strategy.bar
        bars = to_bars(history.candles(symbol, start - warm_up, end), strategy.bar)
        funding = history.funding(symbol, start, end)
        normal[symbol] = run_targets(bars, strategy, funding, Costs(), start, end)
        doubled[symbol] = run_targets(bars, strategy, funding, Costs().doubled(), start, end)
        market[symbol] = _buy_and_hold([b for b in bars if b.open_time >= start])
    judgement = judge(normal, doubled)
    metrics = {
        "symbols": {s: {k: v for k, v in asdict(r).items() if k != "daily"} for s, r in normal.items()},
        "doubled_costs_net": {s: r.net for s, r in doubled.items()},
        "buy_and_hold": market,
        "standard_errors": _standard_errors(_together(normal)),
        "checks": [asdict(check) for check in judgement.checks],
    }
    params = {"bar_hours": strategy.bar // timedelta(hours=1), "history": strategy.history}
    return store.record(strategy.name, strategy.mode, phase, period, params, metrics, judgement.passed, code)


def _buy_and_hold(bars: Sequence[Candle]) -> float:
    """Price change only, for comparison."""
    return float(bars[-1].close / bars[0].open - 1) if bars else 0.0


def _print(runs: Sequence[StrategyRun]) -> None:
    for run in runs:
        print(f"\n{run.strategy} {run.mode} [{run.phase}]: {'PASSED' if run.passed else 'failed'}")
        for symbol, r in run.metrics["symbols"].items():
            print(
                f"  {symbol}: net {r['net']:+.1%} = gross {r['gross']:+.1%} - fees {r['fees']:.1%} - slippage "
                f"{r['slippage']:.1%} - funding {r['funding']:+.1%}; {r['trades']} trades; "
                f"buy and hold {run.metrics['buy_and_hold'][symbol]:+.1%}"
            )
        for check in run.metrics["checks"]:
            print(f"  {'ok  ' if check['passed'] else 'FAIL'} {check['rule']}: {check['detail']}")


def main(args: Sequence[str]) -> int:
    engine = create_engine_from(DatabaseSettings())
    history, store = HistoryStore(engine), LabStore(engine)
    sources = code_hash()
    code = f"{sources['strategies']}:{sources['research']}"
    try:
        match list(args):
            case ["develop"]:
                _print(develop(history, store, code))
            case ["open-locked", name, mode]:
                _print([open_locked(history, store, name, mode, code)])
            case _:
                print(__doc__, file=sys.stderr)
                return 2
    except (LabRefused, MissingFunding) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
