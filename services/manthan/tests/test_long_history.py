from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from research_service.long_history import FIRST_RATE, LONG_HISTORY, LongHistoryClient, fill
from research_service.public_data import BadHistory, HistoryUnavailable

DAY = date(2020, 3, 1)
FIRST = FIRST_RATE["BTCUSD"]
EIGHT_HOURS = timedelta(hours=8)


def _seconds(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())


def _row(offset: int, **changes: Any) -> list[Any]:
    """Coinbase order: time, low, high, open, close, volume."""
    row = {"time": _seconds(DAY + timedelta(days=offset)), "low": 99.5, "high": 101.5, "open": 100.1, "close": 100.3}
    return [*(row | changes).values(), 7.25]


def _rate(step: int, rate: str = "0.0001", offset_ms: int = 0) -> dict[str, Any]:
    at = int((FIRST + step * EIGHT_HOURS).timestamp() * 1000) + offset_ms
    return {"symbol": "BTCUSDT", "fundingTime": at, "fundingRate": rate, "markPrice": ""}


def _client(
    handler: Callable[[httpx2.Request], httpx2.Response], waits: list[float] | None = None
) -> LongHistoryClient:
    return LongHistoryClient(transport=httpx2.MockTransport(handler), sleep=(waits if waits is not None else []).append)


def _answer(body: Any) -> LongHistoryClient:
    return _client(lambda _: httpx2.Response(200, json=body))


def test_days_come_back_ascending_with_the_right_columns() -> None:
    candles = _answer([_row(1), _row(0)]).days("BTCUSD", DAY, DAY + timedelta(days=1))  # Coinbase: newest first

    assert [c.open_time for c in candles] == [datetime(2020, 3, 1, tzinfo=UTC), datetime(2020, 3, 2, tzinfo=UTC)]
    first = candles[0]
    assert (first.open, first.high, first.low, first.close) == tuple(map(Decimal, ("100.1", "101.5", "99.5", "100.3")))
    assert first.volume == Decimal("7.25")


def test_a_long_range_is_asked_in_parts_of_300_days() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        start, end = (date.fromisoformat(request.url.params[name][:10]) for name in ("start", "end"))
        days = range((start - DAY).days, (end - DAY).days + 1)
        return httpx2.Response(200, json=[_row(i) for i in reversed(days)])

    candles = _client(handler).days("ETHUSD", DAY, DAY + timedelta(days=300))

    assert len(candles) == 301
    assert [str(r.url).split("?")[0] for r in seen] == [
        "https://api.exchange.coinbase.com/products/ETH-USD/candles"
    ] * 2
    assert dict(seen[0].url.params) == {
        "granularity": "86400",
        "start": "2020-03-01T00:00:00Z",
        "end": "2020-12-25T00:00:00Z",
    }
    assert seen[1].url.params["start"] == seen[1].url.params["end"] == "2020-12-26T00:00:00Z"


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [_row(0)],
        [_row(0), _row(0)],
        [_row(0), _row(2)],
        [_row(0), _row(1, low=100.2)],
        [_row(0), _row(1, low=0)],
        [_row(0), _row(1, close=None)],
        {"message": "NotFound"},
    ],
    ids=["empty", "missing", "twice", "outside", "low-above-open", "zero", "null", "not-a-list"],
)
def test_bad_days_are_refused(rows: Any) -> None:
    with pytest.raises(BadHistory, match="BTCUSD 2020-03-01"):
        _answer(rows).days("BTCUSD", DAY, DAY + timedelta(days=1))


def test_funding_is_percent_on_the_full_hour() -> None:
    rates = _answer([_rate(0, offset_ms=47), _rate(1, "-0.003")]).funding("BTCUSD", FIRST + EIGHT_HOURS)

    assert rates == [(FIRST, Decimal("0.01")), (FIRST + EIGHT_HOURS, Decimal("-0.3"))]


def test_funding_goes_on_after_a_full_page() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        page = range(1000) if len(seen) == 1 else range(1000, 1003)
        return httpx2.Response(200, json=[_rate(i, offset_ms=5) for i in page])

    end = FIRST + 1002 * EIGHT_HOURS
    assert len(_client(handler).funding("BTCUSD", end)) == 1003

    assert str(seen[0].url).split("?")[0] == "https://fapi.binance.com/fapi/v1/fundingRate"
    assert (seen[0].url.params["symbol"], seen[0].url.params["limit"]) == ("BTCUSDT", "1000")
    assert int(seen[1].url.params["startTime"]) == _rate(999, offset_ms=5)["fundingTime"] + 1


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [_rate(1), _rate(2)],
        [_rate(0), _rate(2)],
        [_rate(0), _rate(1)],
        [_rate(0), _rate(1), _rate(1, offset_ms=9), _rate(2)],
        [_rate(0), _rate(1, offset_ms=60_000), _rate(2)],
        [_rate(0), _rate(1, ""), _rate(2)],
    ],
    ids=["empty", "late-start", "gap", "early-end", "twice", "off-the-hour", "no-rate"],
)
def test_bad_funding_is_refused(rows: list[dict[str, Any]]) -> None:
    with pytest.raises(BadHistory, match="funding BTCUSD"):
        _answer(rows).funding("BTCUSD", FIRST + 2 * EIGHT_HOURS)


def test_busy_server_is_asked_again_but_a_wrong_request_is_not() -> None:
    answers = [httpx2.Response(429), httpx2.Response(502), httpx2.Response(200, json=[_row(0)])]
    waits: list[float] = []
    assert len(_client(lambda _: answers.pop(0), waits).days("BTCUSD", DAY, DAY)) == 1
    assert waits == [1.0, 2.0]

    waits.clear()
    with pytest.raises(HistoryUnavailable, match="Coinbase returned 400"):
        _client(lambda _: httpx2.Response(400), waits).days("BTCUSD", DAY, DAY)
    assert waits == []


def test_fill_asks_for_exactly_the_agreed_range() -> None:
    asked: list[tuple[Any, ...]] = []

    class Client:
        def days(self, *args: Any) -> list[str]:
            asked.append(("days", *args))
            return ["day"]

        def funding(self, *args: Any) -> list[str]:
            asked.append(("funding", *args))
            return ["rate"]

    class Store:
        def add_daily(self, symbol: str, rows: list[str]) -> int:
            return len(rows)

        add_funding_8h = add_daily

    fill(Store(), Client())  # type: ignore[arg-type]

    assert asked == [
        (kind, symbol, *args)
        for symbol in ("BTCUSD", "ETHUSD")
        for kind, *args in (("days", date(2016, 6, 1), date(2024, 8, 31)), ("funding", LONG_HISTORY[1]))
    ]
