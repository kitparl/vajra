"""Does SMA on paper do what its backtest says, and is it fit for real money? Read-only; every report is stored (0056).

Run inside the container:
  python -m research_service.paper_report [days]

It covers the last `days` full UTC days, 1 to 180, 28 without an argument.
"""

import os
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx2
from vajra_common.core_client import CoreClient, CoreUnavailable, InstrumentInfo
from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings
from vajra_strategies import SmaCross

from research_service.backtester import NotEnoughCandles, run_backtest
from research_service.lab_store import LabStore, StrategyRun
from research_service.model_registry import code_hash
from research_service.paper_match import MAX_FILL_COST_BPS, MIN_DAYS, judge, match
from research_service.signal_client import SignalClient, SignalUnavailable
from research_service.strategy_lab import Period

SYMBOL = "BTCUSD"
MODE = "long_only"
PHASE = "paper_report"
MAX_DAYS = 180


class ReportRefused(Exception):
    """The report cannot be made; nothing is stored."""


def last_days(now: datetime, days: int) -> Period:
    """The newest `days` full UTC days. Only their number can be chosen, so nobody can look for a good month."""
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return end - timedelta(days=days), end


def report(core: CoreClient, signals: SignalClient, store: LabStore, period: Period, code: str) -> StrategyRun:
    start, end = period
    days = (end - start).days
    try:
        history = signals.signals(SmaCross.name, SYMBOL, start, end)
        crossings = signals.crossings(SYMBOL, start, end)
        info = _instrument(core)
        candles = core.candles(SYMBOL, start - timedelta(minutes=history.slow), end)
        orders = core.signal_orders([signal.signal_id for signal in history.signals])
        strategy = SmaCross(history.fast, history.slow)
        result = run_backtest(candles, strategy, info.contract_value, info.taker_fee, MAX_FILL_COST_BPS)
    except (CoreUnavailable, SignalUnavailable, httpx2.HTTPStatusError, NotEnoughCandles) as error:
        raise ReportRefused(str(error).splitlines()[0]) from error
    found = match(candles, period, result, history.signals, orders, crossings, info.contract_value)
    checks = judge(days, found)
    params = {
        "symbol": SYMBOL,
        "fast": history.fast,
        "slow": history.slow,
        "slippage_bps": str(MAX_FILL_COST_BPS),
        "taker_fee": str(info.taker_fee),
        "contract_value": str(info.contract_value),
    }
    numbers = {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(found).items()}
    metrics = {"days": days, **numbers, "checks": [asdict(check) for check in checks]}
    return store.record(
        SmaCross.name, MODE, PHASE, period, params, metrics, all(check.passed for check in checks), code
    )


def _instrument(core: CoreClient) -> InstrumentInfo:
    try:
        return core.instrument(SYMBOL)
    except KeyError as error:
        raise ReportRefused(f"core does not know {SYMBOL}") from error


def _print(run: StrategyRun, period: Period) -> None:
    m, p = run.metrics, run.params
    cost = "no fills" if m["fill_cost_bps"] is None else f"{Decimal(m['fill_cost_bps']):+.2f} bps against the next open"
    print(f"{run.strategy} {p['fast']}/{p['slow']} on {p['symbol']}, PAPER, {_dates(period)} ({m['days']} days)")
    print(f"\nWhat paper did with the {m['backtest_trades']} trades of the backtest:")
    for outcome, count in m["outcomes"].items():
        print(f"  {count:5} {outcome}")
    print(f"\n  captured: {m['captured_share']:.1%}")
    print(f"  fill cost: {cost}")
    print(f"  matched trades: paper {_usd(m, 'matched_paper_net')}, backtest {_usd(m, 'matched_backtest_net')} USD")
    print(
        f"  all closed trades: paper {_usd(m, 'paper_net')} ({m['paper_trades']}), "
        f"backtest {_usd(m, 'backtest_net')} USD ({m['backtest_trades']})"
    )
    print(f"  only on paper: {m['only_paper']} trades; fills without a partner: {m['unpaired_fills']}")
    print("  money is after fees, per contract\n")
    for check in m["checks"]:
        print(f"  {'ok  ' if check['passed'] else 'FAIL'} {check['rule']}: {check['detail']}")
    print(f"\nfit for real money: {'YES' if run.passed else 'NO'}. A YES turns nothing on.")


def _dates(period: Period) -> str:
    return f"{period[0].date()} to {(period[1] - timedelta(days=1)).date()}"


def _usd(metrics: dict[str, Any], name: str) -> str:
    return f"{Decimal(metrics[name]):+.3f}"


def _address(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ReportRefused(f"{name} is not set")
    return value


def _days(args: Sequence[str]) -> int | None:
    """None when the arguments are wrong."""
    if not args:
        return MIN_DAYS
    if len(args) > 1 or not args[0].isdecimal():
        return None
    days = int(args[0])
    return days if 1 <= days <= MAX_DAYS else None


def main(args: Sequence[str]) -> int:
    days = _days(args)
    if days is None:
        print(__doc__, file=sys.stderr)
        return 2
    period = last_days(datetime.now(UTC), days)
    sources = code_hash()
    engine = create_engine_from(DatabaseSettings())
    try:
        core_url, signal_url = _address("CORE_BASE_URL"), _address("SIGNAL_BASE_URL")
        with closing(CoreClient(core_url)) as core, closing(SignalClient(signal_url)) as signals:
            run = report(core, signals, LabStore(engine), period, f"{sources['strategies']}:{sources['research']}")
        _print(run, period)
    except ReportRefused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
