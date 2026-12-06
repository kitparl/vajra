from decimal import Decimal

from vajra_strategies.fills import TradePnl, entry_price, exit_price, leg_fee, trade_pnl


def test_entry_and_exit_slippage() -> None:
    assert entry_price(Decimal("100"), Decimal("2")) == Decimal("100.02")
    assert exit_price(Decimal("100"), Decimal("2")) == Decimal("99.98")


def test_trade_pnl_matches_backtester_formula() -> None:
    p = trade_pnl(Decimal("100.02"), Decimal("101.0"), Decimal("0.0005"), Decimal("0.001"))
    assert isinstance(p, TradePnl)
    assert p.gross == (Decimal("101.0") - Decimal("100.02")) * Decimal("0.001")
    assert p.fees == Decimal("0.0005") * Decimal("0.001") * (Decimal("100.02") + Decimal("101.0"))
    assert p.net == p.gross - p.fees


def test_size_scales_notional() -> None:
    assert leg_fee(Decimal("100"), Decimal("0.0005"), Decimal("0.001"), 3) == Decimal("0.0005") * Decimal("0.003") * 100
    p = trade_pnl(Decimal("100"), Decimal("110"), Decimal("0"), Decimal("0.001"), 2)
    assert p.gross == Decimal("0.02")
    assert p.net == p.gross
