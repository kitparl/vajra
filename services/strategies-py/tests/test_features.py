import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from vajra_strategies import Candle
from vajra_strategies.features import FEATURE_NAMES, entry_features

START = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def candle(index: int, close: Decimal, high: Decimal | None = None, low: Decimal | None = None) -> Candle:
    return Candle(
        open_time=START + timedelta(minutes=index),
        open=close,
        high=close if high is None else high,
        low=close if low is None else low,
        close=close,
        volume=Decimal(1),
    )


def series(n: int = 300) -> list[Candle]:
    """Deterministic wiggly uptrend with distinct highs and lows."""
    out = []
    for i in range(n):
        close = Decimal(100) + Decimal(i) / 10 + Decimal((i * 7) % 5) / 10
        out.append(candle(i, close, high=close + Decimal("0.3"), low=close - Decimal("0.2")))
    return out


def log_returns(closes: list[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]


def pop_std(xs: list[float]) -> float:
    mean = sum(xs) / len(xs)
    return math.sqrt(sum((x - mean) ** 2 for x in xs) / len(xs))


def test_features_match_hand_computed_values() -> None:
    candles = series()
    fast, slow = 5, 20
    f = entry_features(candles, fast, slow)
    assert f is not None
    closes = [float(c.close) for c in candles]
    last = closes[-1]

    def ret(n: int) -> float:
        return math.log(last / closes[-1 - n])

    r60 = log_returns(closes[-61:])
    sma = lambda end, n: sum(closes[end - n : end]) / n  # noqa: E731
    total = len(closes)
    expected = {
        "ret_15": ret(15),
        "ret_60": ret(60),
        "ret_240": ret(240),
        "vol_15": pop_std(log_returns(closes[-16:])),
        "vol_60": pop_std(r60),
        "efficiency_60": abs(ret(60)) / sum(abs(r) for r in r60),
        "sma_gap": (sma(total, fast) - sma(total, slow)) / last,
        "slow_slope_15": (sma(total, slow) - sma(total - 15, slow)) / last,
        "range_60": (max(float(c.high) for c in candles[-61:]) - min(float(c.low) for c in candles[-61:])) / last,
        "hour_utc": float(candles[-1].open_time.hour),
    }
    assert set(f) == set(expected)
    for name, value in expected.items():
        assert f[name] == pytest.approx(value, abs=1e-9), name
        assert isinstance(f[name], float)


def with_close(candles: list[Candle], index: int, close: Decimal) -> list[Candle]:
    c = candles[index]
    out = candles[:]
    out[index] = Candle(c.open_time, c.open, max(c.high, close), min(c.low, close), close, c.volume)
    return out


def test_features_ignore_future_candles() -> None:
    candles = series(400)
    k = 300
    base = entry_features(candles[:k], 5, 20)
    assert base is not None
    # Append and rewrite everything after index k - 1 in a copy.
    tampered = candles[:k] + [candle(k + i, Decimal(1000 + i), Decimal(2000), Decimal(1)) for i in range(100)]
    assert entry_features(tampered[:k], 5, 20) == base
    assert entry_features(tampered, 5, 20) != base  # the harness can see a change when it matters


def test_features_ignore_candles_older_than_window() -> None:
    candles = series(400)
    base = entry_features(candles, 5, 20)
    assert base is not None
    # Window is the last 241 candles (slow + 15 = 35 is shorter), so index -242 and older are unread.
    assert entry_features(with_close(candles, len(candles) - 242, Decimal(5)), 5, 20) == base
    assert entry_features(with_close(candles, 0, Decimal(5000)), 5, 20) == base


def test_changing_candle_inside_window_changes_features() -> None:
    candles = series(400)
    base = entry_features(candles, 5, 20)
    for offset in (1, 16, 30, 61, 241):  # each is read by at least one feature
        changed = entry_features(with_close(candles, len(candles) - offset, Decimal(150)), 5, 20)
        assert changed is not None
        assert changed != base, offset


def test_geometric_series_literal_values() -> None:
    ratio = Decimal("1.001")
    candles = [candle(i, Decimal(100) * ratio**i) for i in range(300)]
    f = entry_features(candles, 5, 20)
    assert f is not None
    step = math.log(1.001)
    for n in (15, 60, 240):
        assert f[f"ret_{n}"] == pytest.approx(n * step, abs=1e-12)
    assert f["vol_15"] == pytest.approx(0.0, abs=1e-12)
    assert f["vol_60"] == pytest.approx(0.0, abs=1e-12)
    assert f["efficiency_60"] == pytest.approx(1.0, abs=1e-12)


def test_non_positive_close_in_window_returns_none() -> None:
    candles = series(300)
    for bad in (Decimal(0), Decimal(-1)):
        assert entry_features(with_close(candles, 299, bad), 5, 20) is None
        assert entry_features(with_close(candles, 150, bad), 5, 20) is None


def test_too_few_candles_returns_none() -> None:
    candles = series(300)
    assert entry_features(candles[:240], 5, 20) is None
    assert entry_features(candles[:241], 5, 20) is not None
    # slope needs the slow SMA 15 candles back: slow + 15 + 1 = 246 candles for slow = 230
    assert entry_features(series(245), 5, 230) is None
    assert entry_features(series(246), 5, 230) is not None


def shifted(candles: list[Candle], from_index: int, minutes: int) -> list[Candle]:
    """Shift every candle from `from_index` on later by `minutes`, i.e. open a gap of missing minutes."""
    return candles[:from_index] + [
        Candle(c.open_time + timedelta(minutes=minutes), c.open, c.high, c.low, c.close, c.volume)
        for c in candles[from_index:]
    ]


def test_gap_rule_returns_none() -> None:
    candles = series(300)
    # 241-candle window spans 240 minutes normally; 5 extra minutes (245) is still allowed, 6 is not
    assert entry_features(shifted(candles, 200, 5), 5, 20) is not None
    assert entry_features(shifted(candles, 200, 6), 5, 20) is None


def test_gap_outside_window_is_ignored() -> None:
    candles = series(300)
    candles[10] = candle(500, candles[10].close)
    assert entry_features(candles, 5, 20) is not None


def test_feature_names_stable_order() -> None:
    assert FEATURE_NAMES == (
        "ret_15", "ret_60", "ret_240", "vol_15", "vol_60",
        "efficiency_60", "sma_gap", "slow_slope_15", "range_60", "hour_utc",
    )  # fmt: skip
    f = entry_features(series(), 5, 20)
    assert f is not None
    assert tuple(f) == FEATURE_NAMES


def test_efficiency_is_between_zero_and_one() -> None:
    f = entry_features(series(), 5, 20)
    assert f is not None
    assert 0.0 <= f["efficiency_60"] <= 1.0
    flat = [candle(i, Decimal(100)) for i in range(300)]
    flat_f = entry_features(flat, 5, 20)
    assert flat_f is not None
    assert flat_f["efficiency_60"] == 0.0
    straight = [candle(i, Decimal(100) * Decimal("1.001") ** i) for i in range(300)]
    straight_f = entry_features(straight, 5, 20)
    assert straight_f is not None
    assert straight_f["efficiency_60"] == pytest.approx(1.0, abs=1e-9)
