from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from research_service.delta_history import DeltaHistoryClient
from research_service.public_data import BadHistory, HistoryUnavailable

SERVICES = Path(__file__).resolve().parents[2]
DAY = date(2025, 3, 1)
MIDNIGHT = int(datetime(2025, 3, 1, tzinfo=UTC).timestamp())


def _row(minute: int, **overrides: Any) -> dict[str, Any]:
    row = {"time": MIDNIGHT + minute * 60, "open": 100.1, "high": 101.5, "low": 99.5, "close": 100.3, "volume": 7}
    return row | overrides


def _client(
    handler: Callable[[httpx2.Request], httpx2.Response], waits: list[float] | None = None
) -> DeltaHistoryClient:
    return DeltaHistoryClient(
        transport=httpx2.MockTransport(handler), sleep=(waits if waits is not None else []).append
    )


def _answer(*rows: dict[str, Any], success: bool = True) -> DeltaHistoryClient:
    return _client(lambda _: httpx2.Response(200, json={"success": success, "result": list(rows)}))


def test_asks_for_the_day_and_the_day_before() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"success": True, "result": [_row(0)]})

    _client(handler).day("BTCUSD", DAY)

    (request,) = seen
    assert request.method == "GET"
    assert request.url.path == "/v2/history/candles"
    assert dict(request.url.params) == {
        "resolution": "1m",
        "symbol": "BTCUSD",
        "start": str(MIDNIGHT - 1440 * 60),
        "end": str(MIDNIGHT + 1439 * 60),  # inclusive: 23:59
    }


def test_the_day_before_is_cut_off() -> None:
    """Delta repeats the last price in quiet minutes, but only after the first trade of the requested range."""
    candles = _answer(_row(-1440), _row(-1), _row(0, volume=0), _row(1)).day("BTCUSD", DAY)

    assert [c.open_time.minute for c in candles] == [0, 1]


def test_candles_are_ascending_and_exact() -> None:
    candles = _answer(_row(2), _row(0), _row(1, open=0.1, low=0.1)).day("BTCUSD", DAY)

    assert [c.open_time.minute for c in candles] == [0, 1, 2]
    assert candles[0].open_time == datetime(2025, 3, 1, tzinfo=UTC)
    assert candles[1].open == Decimal("0.1")
    assert (candles[0].high, candles[0].low, candles[0].close) == (Decimal("101.5"), Decimal("99.5"), Decimal("100.3"))
    assert candles[0].volume == 7


@pytest.mark.parametrize("status", [429, 503])
def test_retries_a_short_outage(status: int) -> None:
    answers = [
        httpx2.Response(status),
        httpx2.Response(status),
        httpx2.Response(200, json={"success": True, "result": [_row(0)]}),
    ]
    waits: list[float] = []

    assert len(_client(lambda _: answers.pop(0), waits).day("BTCUSD", DAY)) == 1
    assert waits == [1, 2]


def test_gives_up_after_three_retries() -> None:
    waits: list[float] = []

    def down(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no network")

    with pytest.raises(HistoryUnavailable, match="no network"):
        _client(down, waits).day("BTCUSD", DAY)
    assert waits == [1, 2, 4]


def test_a_refused_request_is_not_repeated() -> None:
    waits: list[float] = []

    with pytest.raises(HistoryUnavailable, match="400"):
        _client(lambda _: httpx2.Response(400), waits).day("BTCUSD", DAY)
    assert waits == []


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [_row(-1)],
        [_row(-1441), _row(0)],
        [_row(1440)],
        [_row(0, time=MIDNIGHT + 30)],
        [_row(0), _row(0)],
        [_row(0, low=102)],
        [_row(0, high=100.2)],
        [_row(0, low=0)],
        [_row(0, close=None)],
        [_row(0, volume=-1)],
    ],
    ids=[
        "empty",
        "only-the-day-before",
        "before",
        "after",
        "not-a-minute",
        "twice",
        "low",
        "high",
        "zero",
        "missing",
        "volume",
    ],
)
def test_bad_days_are_refused(rows: list[dict[str, Any]]) -> None:
    with pytest.raises(BadHistory, match="BTCUSD 2025-03-01"):
        _answer(*rows).day("BTCUSD", DAY)


def test_unsuccessful_or_unreadable_answers_are_refused() -> None:
    with pytest.raises(BadHistory):
        _answer(_row(0), success=False).day("BTCUSD", DAY)
    with pytest.raises(BadHistory):
        _client(lambda _: httpx2.Response(200, text="<html>")).day("BTCUSD", DAY)


def _rate(hour: int, value: object = 0.01) -> dict[str, Any]:
    return {"time": MIDNIGHT + hour * 3600, "open": value, "high": value, "low": value, "close": value, "volume": None}


def test_funding_rates_of_some_days() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"success": True, "result": [_rate(47, -0.0123), _rate(0)]})

    rates = _client(handler).funding("BTCUSD", DAY, 2)

    assert dict(seen[0].url.params) == {
        "resolution": "1h",
        "symbol": "FUNDING:BTCUSD",
        "start": str(MIDNIGHT),
        "end": str(MIDNIGHT + 47 * 3600),
    }
    assert rates == [
        (datetime(2025, 3, 1, 0, tzinfo=UTC), Decimal("0.01")),
        (datetime(2025, 3, 2, 23, tzinfo=UTC), Decimal("-0.0123")),
    ]


@pytest.mark.parametrize(
    "rows",
    [[], [_rate(-1)], [_rate(24)], [_rate(0), _rate(0)], [_rate(0, None)], [_rate(0) | {"time": MIDNIGHT + 60}]],
    ids=["empty", "before", "after", "twice", "missing", "not-an-hour"],
)
def test_bad_funding_is_refused(rows: list[dict[str, Any]]) -> None:
    with pytest.raises(BadHistory, match="funding BTCUSD 2025-03-01"):
        _answer(*rows).funding("BTCUSD", DAY, 1)


def _service_files_with(text: str) -> list[Path]:
    return [
        path
        for pattern in ("*.py", "*.java", "*.yml", "*.yaml", "*.properties")
        for service in SERVICES.iterdir()
        if service.is_dir() and not service.name.startswith(".")
        for path in service.rglob(pattern)
        if not {"tests", "test", "target", ".venv"} & set(path.parts) and text in path.read_text(encoding="utf-8")
    ]


@pytest.mark.parametrize(
    ("host", "client"),
    [
        ("india.delta.exchange", "delta_history.py"),
        ("exchange.coinbase.com", "long_history.py"),
        ("binance.com", "long_history.py"),
    ],
)
def test_public_data_host_only_in_its_history_client(host: str, client: str) -> None:
    """0050, 0052: nothing that trades may ever know a production address."""
    found = [path.relative_to(SERVICES).as_posix() for path in _service_files_with(host)]
    assert found == [f"manthan/research_service/{client}"]


def test_core_knows_only_the_deribit_test_host() -> None:
    """0055: one file, and no address of the real exchange anywhere."""
    (client,) = _service_files_with("deribit.com")
    assert client.name == "DeribitPublicClient.java"
    text = client.read_text(encoding="utf-8")
    assert text.count("deribit.com") == text.count("https://test.deribit.com") == 1
