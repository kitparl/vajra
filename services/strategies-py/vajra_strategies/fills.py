"""Shared fill and fee rule: next-open fills with adverse slippage and a proportional fee per leg.

Used by the research backtester and the signal-service shadow book so both price trades identically.
"""

from dataclasses import dataclass
from decimal import Decimal

_BPS = Decimal(10_000)


@dataclass(frozen=True)
class TradePnl:
    gross: Decimal
    fees: Decimal  # entry + exit fee
    net: Decimal  # gross - fees


def entry_price(next_open: Decimal, slippage_bps: Decimal) -> Decimal:
    """Long entry fills above the open by the slippage."""
    return next_open * (1 + slippage_bps / _BPS)


def exit_price(next_open: Decimal, slippage_bps: Decimal) -> Decimal:
    """Long exit fills below the open by the slippage."""
    return next_open * (1 - slippage_bps / _BPS)


def leg_fee(price: Decimal, fee_rate: Decimal, contract_value: Decimal, size: int = 1) -> Decimal:
    return fee_rate * (size * contract_value) * price


def trade_pnl(entry: Decimal, exit: Decimal, fee_rate: Decimal, contract_value: Decimal, size: int = 1) -> TradePnl:
    gross = (exit - entry) * (size * contract_value)
    fees = leg_fee(entry, fee_rate, contract_value, size) + leg_fee(exit, fee_rate, contract_value, size)
    return TradePnl(gross, fees, gross - fees)
