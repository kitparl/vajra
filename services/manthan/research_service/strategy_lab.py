"""Strategy Lab: judge a fixed list of strategies on production history by rules set before any result (0051 to 0053).

Run inside the container:
  python -m research_service.strategy_lab develop
  python -m research_service.strategy_lab long-history
  python -m research_service.strategy_lab open-locked <strategy> <mode>
  python -m research_service.strategy_lab forward
"""

import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from math import sqrt
from statistics import fmean, stdev
from typing import Any

from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle
from vajra_strategies.targets import Breakout, MeanReversion, Momentum, SmaBaseline, TargetStrategy

from research_service.bars import to_bars
from research_service.delta_history import SYMBOLS
from research_service.history_store import HistoryStore
from research_service.lab_store import LabStore, StrategyRun
from research_service.long_history import FIRST_RATE, FUNDING_STEP, LONG_HISTORY, WARM_UP_START
from research_service.model_registry import code_hash
from research_service.signal_client import SignalClient, SignalUnavailable
from research_service.target_backtest import Costs, LabResult, MissingFunding, run_targets

Period = tuple[datetime, datetime]
DEVELOPMENT: Period = (datetime(2024, 9, 1, tzinfo=UTC), datetime(2026, 6, 25, tzinfo=UTC))
LOCKED: Period = (datetime(2026, 6, 25, tzinfo=UTC), datetime(2026, 12, 25, tzinfo=UTC))
FORWARD: Period = (datetime(2026, 12, 25, tzinfo=UTC), datetime(2027, 6, 25, tzinfo=UTC))
TRIAL_SYMBOL = "ETHUSD"  # the one momentum trades on paper
MIN_EQUAL_TARGETS = 0.95
OPENING_PHASES = ("development", "long_history")  # the newest run of either must have passed
PARTS = 4
MIN_GOOD_PARTS = 3
MIN_STANDARD_ERRORS = 2
ASSUMED_FUNDING = Decimal("0.01")  # percent per 8 hours, for longs before the first real rate
_HOUR = timedelta(hours=1)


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
    return _average({symbol: result.daily for symbol, result in results.items()})


def _average(daily: Mapping[str, Mapping[date, float]]) -> list[float]:
    days = sorted({day for values in daily.values() for day in values})
    return [fmean(values.get(day, 0.0) for values in daily.values()) for day in days]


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


def judge_long_history(normal: Results, doubled: Results, benchmark: Mapping[str, Mapping[date, float]]) -> Judgement:
    """The development rules, and better for its swings than always being long: prices rose a lot in those years."""
    score, always = _standard_errors(_together(normal)), _standard_errors(_average(benchmark))
    better = Check("better score than always long", score > always, f"{score:.2f} against {always:.2f}")
    return Judgement([*judge_development(normal, doubled).checks, better])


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


def long_history(history: HistoryStore, store: LabStore, code: str) -> list[StrategyRun]:
    """Judge momentum, unchanged, on the years before Delta's history and record both tries."""
    start, end = LONG_HISTORY
    bars, rates = {}, {}
    for symbol in SYMBOLS:
        bars[symbol] = list(history.daily(symbol, WARM_UP_START, end))
        rates[symbol] = history.funding_8h(symbol, start, end)
        expected_rates = (end - FIRST_RATE[symbol]) // FUNDING_STEP + 1
        if len(bars[symbol]) != (end - WARM_UP_START).days or len(rates[symbol]) != expected_rates:
            raise LabRefused(f"{symbol} long history is incomplete: run research_service.long_history first")
    return [_run_long_history(store, s, bars, rates, code) for s in candidates() if isinstance(s, Momentum)]


def _run_long_history(
    store: LabStore,
    strategy: TargetStrategy,
    bars: Mapping[str, Sequence[Candle]],
    rates: Mapping[str, Mapping[datetime, Decimal]],
    code: str,
) -> StrategyRun:
    start, end = LONG_HISTORY
    normal, doubled, market, benchmark = {}, {}, {}, {}
    for symbol in SYMBOLS:
        paid = hourly_funding(rates[symbol], start, end, ASSUMED_FUNDING)
        free = hourly_funding(rates[symbol], start, end, Decimal(0))
        in_range = [bar for bar in bars[symbol] if bar.open_time >= start]
        normal[symbol], doubled[symbol] = (
            _worse_days(*(run_targets(bars[symbol], strategy, funding, costs, start, end) for funding in (paid, free)))
            for costs in (Costs(), Costs().doubled())
        )
        market[symbol] = _buy_and_hold(in_range)
        benchmark[symbol] = always_long(in_range, paid)
    judgement = judge_long_history(normal, doubled, benchmark)
    metrics = _metrics(normal, doubled, market, judgement) | {
        "always_long_standard_errors": _standard_errors(_average(benchmark))
    }
    params = _params(strategy) | {"assumed_funding_pct_8h": str(ASSUMED_FUNDING)}
    return store.record(
        strategy.name, strategy.mode, "long_history", LONG_HISTORY, params, metrics, judgement.passed, code
    )


def hourly_funding(
    rates: Mapping[datetime, Decimal], start: datetime, end: datetime, assumed: Decimal
) -> dict[datetime, Decimal]:
    """Rate of every hour in [start, end); a rate covers the 8 hours before its time.

    Hours before the first rate get `assumed`. A hole after it stays a hole, so a run over it stops.
    """
    if not rates:
        return {}
    hours = {}
    at, first_covered = start, min(rates) - FUNDING_STEP
    while at < min(first_covered, end):
        hours[at] = assumed
        at += _HOUR
    for paid_at, rate in rates.items():
        for back in range(1, FUNDING_STEP // _HOUR + 1):
            if start <= paid_at - back * _HOUR < end:
                hours[paid_at - back * _HOUR] = rate
    return hours


def _worse_days(first: LabResult, second: LabResult) -> LabResult:
    """The lower result of every day of two runs that differ in assumed funding only: longs pay, shorts get nothing.

    Works for daily bars, where one position is held all day.
    """
    daily = {day: min(net, second.daily[day]) for day, net in first.daily.items()}
    net = sum(daily.values())
    return replace(first, daily=daily, net=net, funding=first.gross - first.fees - first.slippage - net)


def always_long(bars: Sequence[Candle], funding: Mapping[datetime, Decimal]) -> dict[date, float]:
    """Daily net of the same fixed size long every day: pays funding, but no trading costs."""
    daily = {}
    for bar in bars:
        hours = [bar.open_time + h * _HOUR for h in range(24)]
        if missing := [at for at in hours if at not in funding]:
            raise MissingFunding(f"no funding rate for {missing[0].isoformat()}")
        paid = float(sum(funding[at] for at in hours)) / 100 / (FUNDING_STEP // _HOUR)
        daily[bar.open_time.date()] = float(bar.close / bar.open - 1) - paid
    return daily


def open_locked(history: HistoryStore, store: LabStore, name: str, mode: str, code: str) -> StrategyRun:
    """The only look at the locked period this strategy ever gets."""
    strategy = next((s for s in candidates() if (s.name, s.mode) == (name, mode)), None)
    if strategy is None:
        raise LabRefused(f"unknown strategy: {name} {mode}")
    if store.latest(name, mode, "locked") is not None:
        raise LabRefused(f"{name} {mode} has already opened the locked period")
    found = [run for phase in OPENING_PHASES if (run := store.latest(name, mode, phase)) is not None]
    if not found:
        raise LabRefused(f"{name} {mode} has no development run")
    passed = [run for run in found if run.passed]
    if not passed:
        raise LabRefused(f"{name} {mode} did not pass: {', '.join(run.phase for run in found)}")
    if code not in {run.code_hash for run in passed}:
        raise LabRefused(f"the code has changed since the {passed[0].phase} run: run it again")
    _require_history(history, LOCKED)
    return _run(history, store, strategy, "locked", code)


def _require_history(history: HistoryStore, period: Period) -> None:
    for symbol in SYMBOLS:
        found = history.coverage(symbol)
        if found.last is None or found.last < period[1] - timedelta(minutes=1) or found.missing_minutes:
            raise LabRefused(f"{symbol} history is incomplete: run research_service.history_sync first")


@dataclass(frozen=True)
class Agreement:
    """Targets of the paper trial against those on production prices, for days that have a paper decision."""

    same: int
    days: int
    missing: list[date]

    @property
    def share(self) -> float:
        return self.same / self.days if self.days else 0.0


@dataclass(frozen=True)
class ForwardReport:
    end: datetime
    metrics: dict[str, Any]
    agreement: Agreement | None  # None: signal-service could not be asked
    run: StrategyRun | None  # the recorded verdict, only after the whole period


def forward(
    history: HistoryStore, store: LabStore, decisions: Sequence[Mapping[str, Any]] | None, code: str
) -> ForwardReport:
    """Score of the momentum paper trial so far; after the whole period the verdict, recorded once."""
    strategy = Momentum(allow_short=False)
    if store.latest(strategy.name, strategy.mode, "forward") is not None:
        raise LabRefused("the forward verdict is already recorded")
    start, end = FORWARD
    for symbol in SYMBOLS:
        last = history.coverage(symbol).last
        full_days = (last + timedelta(minutes=1) - start).days if last is not None else 0
        end = min(end, start + timedelta(days=full_days))
    if end <= start:
        raise LabRefused("no full day of the forward period is stored yet: run research_service.history_sync first")
    period = (start, end)
    _require_history(history, period)
    normal, doubled, market = _measure(history, strategy, period)
    agreement = None if decisions is None else _agreement(history, strategy, period, decisions)
    checks = judge_locked(normal, doubled).checks
    if agreement is not None:
        equal = Check(
            f"{MIN_EQUAL_TARGETS:.0%} of the paper targets equal",
            agreement.share >= MIN_EQUAL_TARGETS,
            f"{agreement.same} of {agreement.days}",
        )
        checks = [*checks, equal]
    judgement = Judgement(checks)
    metrics = _metrics(normal, doubled, market, judgement)
    run = None
    if end == FORWARD[1] and agreement is not None and agreement.days:
        metrics["days_without_paper_decision"] = [str(day) for day in agreement.missing]
        run = store.record(
            strategy.name, strategy.mode, "forward", period, _params(strategy), metrics, judgement.passed, code
        )
    return ForwardReport(end, metrics, agreement, run)


def _agreement(
    history: HistoryStore, strategy: TargetStrategy, period: Period, decisions: Sequence[Mapping[str, Any]]
) -> Agreement:
    start, end = period
    paper = {date.fromisoformat(row["day"]): row["target"] for row in decisions}
    bars = to_bars(history.candles(TRIAL_SYMBOL, start - (strategy.history + 1) * strategy.bar, end), strategy.bar)
    position, same, days, missing = 0, 0, 0, []
    for i, bar in enumerate(bars):
        if bar.open_time < start:
            continue
        position = strategy.target(bars[max(0, i - strategy.history) : i], position)
        decided_on = (bar.open_time - timedelta(days=1)).date()
        if decided_on not in paper:
            missing.append(decided_on)
            continue
        days += 1
        same += paper[decided_on] == position
    return Agreement(same, days, missing)


def _run(history: HistoryStore, store: LabStore, strategy: TargetStrategy, phase: str, code: str) -> StrategyRun:
    period, judge = (LOCKED, judge_locked) if phase == "locked" else (DEVELOPMENT, judge_development)
    normal, doubled, market = _measure(history, strategy, period)
    judgement = judge(normal, doubled)
    metrics = _metrics(normal, doubled, market, judgement)
    return store.record(strategy.name, strategy.mode, phase, period, _params(strategy), metrics, judgement.passed, code)


def _measure(
    history: HistoryStore, strategy: TargetStrategy, period: Period
) -> tuple[dict[str, LabResult], dict[str, LabResult], dict[str, float]]:
    """Results with normal and with doubled costs, and buy and hold, per symbol."""
    start, end = period
    normal, doubled, market = {}, {}, {}
    for symbol in SYMBOLS:
        warm_up = (strategy.history + 1) * strategy.bar
        bars = to_bars(history.candles(symbol, start - warm_up, end), strategy.bar)
        funding = history.funding(symbol, start, end)
        normal[symbol] = run_targets(bars, strategy, funding, Costs(), start, end)
        doubled[symbol] = run_targets(bars, strategy, funding, Costs().doubled(), start, end)
        market[symbol] = _buy_and_hold([b for b in bars if b.open_time >= start])
    return normal, doubled, market


def _params(strategy: TargetStrategy) -> dict[str, Any]:
    return {"bar_hours": strategy.bar // _HOUR, "history": strategy.history}


def _metrics(normal: Results, doubled: Results, market: Mapping[str, float], judgement: Judgement) -> dict[str, Any]:
    return {
        "symbols": {s: {k: v for k, v in asdict(r).items() if k != "daily"} for s, r in normal.items()},
        "doubled_costs_net": {s: r.net for s, r in doubled.items()},
        "buy_and_hold": dict(market),
        "standard_errors": _standard_errors(_together(normal)),
        "checks": [asdict(check) for check in judgement.checks],
    }


def _buy_and_hold(bars: Sequence[Candle]) -> float:
    """Price change only, for comparison."""
    return float(bars[-1].close / bars[0].open - 1) if bars else 0.0


def _print(runs: Sequence[StrategyRun]) -> None:
    for run in runs:
        print(f"\n{run.strategy} {run.mode} [{run.phase}]: {'PASSED' if run.passed else 'failed'}")
        _print_symbols(run.metrics)
        for check in run.metrics["checks"]:
            print(f"  {'ok  ' if check['passed'] else 'FAIL'} {check['rule']}: {check['detail']}")


def _print_symbols(metrics: Mapping[str, Any]) -> None:
    for symbol, r in metrics["symbols"].items():
        print(
            f"  {symbol}: net {r['net']:+.1%} = gross {r['gross']:+.1%} - fees {r['fees']:.1%} - slippage "
            f"{r['slippage']:.1%} - funding {r['funding']:+.1%}; {r['trades']} trades; "
            f"buy and hold {metrics['buy_and_hold'][symbol]:+.1%}"
        )


def _print_forward(report: ForwardReport) -> None:
    if report.run is not None:
        _print([report.run])
    else:
        state = "in progress" if report.end < FORWARD[1] else "ended, but there are no paper decisions to compare"
        print(f"\nmomentum long_only [forward] {FORWARD[0].date()} to {report.end.date()}: {state}, no verdict")
        _print_symbols(report.metrics)
        doubled = ", ".join(f"{s} {net:+.1%}" for s, net in report.metrics["doubled_costs_net"].items())
        print(f"  with doubled costs: {doubled}")
    found = report.agreement
    if found is None:
        print("  paper decisions: signal-service could not be asked")
        return
    print(f"  paper targets equal to production: {found.same} of {found.days} days")
    if found.missing:
        print(f"  days without a paper decision: {', '.join(str(day) for day in found.missing)}")


def _paper_decisions() -> list[dict[str, Any]] | None:
    base_url = os.environ.get("SIGNAL_BASE_URL")
    if not base_url:
        return None
    client = SignalClient(base_url)
    try:
        return client.momentum_decisions(TRIAL_SYMBOL)
    except SignalUnavailable as error:
        print(f"{error}", file=sys.stderr)
        return None
    finally:
        client.close()


def main(args: Sequence[str]) -> int:
    engine = create_engine_from(DatabaseSettings())
    history, store = HistoryStore(engine), LabStore(engine)
    sources = code_hash()
    code = f"{sources['strategies']}:{sources['research']}"
    try:
        match list(args):
            case ["develop"]:
                _print(develop(history, store, code))
            case ["long-history"]:
                _print(long_history(history, store, code))
            case ["open-locked", name, mode]:
                _print([open_locked(history, store, name, mode, code)])
            case ["forward"]:
                _print_forward(forward(history, store, _paper_decisions(), code))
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
