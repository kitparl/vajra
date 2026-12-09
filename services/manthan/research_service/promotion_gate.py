"""Promotion gate: deterministic checks on a shadow model's evidence before `shadow -> paper`.

Pure function, no ML and no I/O. The evidence is signal-service's shadow summary (fetched over HTTP, never read from
its tables). The gate only reports; the status change is a separate, explicit human action.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

MIN_TRADES_PER_GROUP = 30
MIN_SHADOW_DAYS = 14
MIN_ALLOWED_NET_PNL = Decimal(0)
MAX_ERROR_RATE = Decimal("0.05")
_NO_DATA = "no data"


@dataclass(frozen=True)
class GateCheck:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class GateReport:
    passed: bool
    checks: list[GateCheck]


def _group(summary: dict[str, Any], name: str) -> tuple[int, Decimal]:
    group = summary.get(name) or {}
    return int(group.get("trades", 0)), Decimal(str(group.get("net_pnl", "0")))


def _per_trade(trades: int, net: Decimal) -> Decimal | None:
    return net / trades if trades else None


def _allowed_beats_blocked(allowed: tuple[int, Decimal], blocked: tuple[int, Decimal]) -> GateCheck:
    allowed_avg, blocked_avg = _per_trade(*allowed), _per_trade(*blocked)
    name = "allowed_beats_blocked"
    if allowed_avg is None or blocked_avg is None:
        return GateCheck(name, False, _NO_DATA)
    return GateCheck(
        name, allowed_avg > blocked_avg, f"allowed {allowed_avg:.4f}/trade vs blocked {blocked_avg:.4f}/trade"
    )


def evaluate(summary: dict[str, Any], model_name: str, model_version: int) -> GateReport:
    """Check the shadow summary against the fixed criteria for registry model `model_name` v`model_version`."""
    model = summary.get("model") or {}
    allowed, blocked = _group(summary, "allowed"), _group(summary, "blocked")
    counts = summary.get("counts") or {}
    decisions, errors = int(counts.get("decisions", 0)), int(counts.get("error", 0))
    error_rate = Decimal(errors) / decisions if decisions else Decimal(0)
    days = int(summary.get("days_observed", 0))
    enough_trades = min(allowed[0], blocked[0]) >= MIN_TRADES_PER_GROUP

    checks = [
        GateCheck("model_loaded", bool(model.get("loaded")), "shadow model loaded in signal-service"),
        GateCheck(
            "version_matches",
            model.get("name") == model_name and model.get("version") == model_version,
            f"evidence is for {model.get('name')} v{model.get('version')}, promoting {model_name} v{model_version}",
        ),
        GateCheck(
            "enough_trades",
            enough_trades,
            f"allowed {allowed[0]}, blocked {blocked[0]} trades (need {MIN_TRADES_PER_GROUP} each)",
        ),
        GateCheck("enough_days", days >= MIN_SHADOW_DAYS, f"{days} days observed (need {MIN_SHADOW_DAYS})"),
        GateCheck(
            "allowed_not_negative",
            allowed[0] > 0 and allowed[1] >= MIN_ALLOWED_NET_PNL,
            f"allowed net P&L {allowed[1]}" if allowed[0] else _NO_DATA,
        ),
        _allowed_beats_blocked(allowed, blocked),
        GateCheck("error_rate_ok", error_rate <= MAX_ERROR_RATE, f"{errors} errors in {decisions} decisions"),
    ]
    return GateReport(passed=all(c.passed for c in checks), checks=checks)
