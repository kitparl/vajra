import math
import statistics
from collections.abc import Sequence
from datetime import UTC, timedelta

from vajra_strategies.candle import Candle
from vajra_strategies.sma_cross import _sma

FEATURE_NAMES: tuple[str, ...] = (
    "ret_15",
    "ret_60",
    "ret_240",
    "vol_15",
    "vol_60",
    "efficiency_60",
    "sma_gap",
    "slow_slope_15",
    "range_60",
    "hour_utc",
)

_LOOKBACK = 240
_SLOPE_LAG = 15
_MAX_SPAN = timedelta(minutes=_LOOKBACK + 5)


def _log_returns(closes: Sequence[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False)]


def history_needed(slow: int) -> int:
    """Closed candles `entry_features` reads (the decision candle included); older ones never change the result."""
    # The slow-slope feature also needs the slow SMA 15 candles back.
    return max(_LOOKBACK, slow + _SLOPE_LAG) + 1


def entry_features(closed: Sequence[Candle], fast: int, slow: int) -> dict[str, float] | None:
    """Point-in-time features for an entry decision on `closed[-1]`.

    Pure and deterministic: reads only the closed candles up to and including the decision candle, so
    training and live shadow compute identical values. "Last N minutes" means the last N + 1 candles.
    Returns None when history is too short or the last 241 candles span more than 240 + 5 minutes
    (missing minutes) or any close in it is not positive, mirroring the gap rule in `SmaCross.decide`.
    """
    if len(closed) < history_needed(slow):
        return None
    window = closed[-(_LOOKBACK + 1) :]
    if window[-1].open_time - window[0].open_time > _MAX_SPAN:
        return None

    if any(c.close <= 0 for c in window):
        return None
    closes = [float(c.close) for c in window]
    last = closes[-1]
    ret_60 = math.log(last / closes[-61])
    returns_60 = _log_returns(closes[-61:])
    abs_path = sum(abs(r) for r in returns_60)
    recent = window[-61:]
    sma_gap = (_sma(closed, fast) - _sma(closed, slow)) / closed[-1].close
    slow_slope = (_sma(closed, slow) - _sma(closed[:-_SLOPE_LAG], slow)) / closed[-1].close

    values = {
        "ret_15": math.log(last / closes[-16]),
        "ret_60": ret_60,
        "ret_240": math.log(last / closes[-241]),
        "vol_15": statistics.pstdev(_log_returns(closes[-16:])),
        "vol_60": statistics.pstdev(returns_60),
        "efficiency_60": abs(ret_60) / abs_path if abs_path > 0 else 0.0,
        "sma_gap": float(sma_gap),
        "slow_slope_15": float(slow_slope),
        "range_60": float(max(c.high for c in recent) - min(c.low for c in recent)) / last,
        "hour_utc": float(closed[-1].open_time.astimezone(UTC).hour),
    }
    return {name: values[name] for name in FEATURE_NAMES}
