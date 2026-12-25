from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from research_service.history_store import Gap, HistoryStore
from research_service.lab_store import LabStore
from research_service.main import create_app
from research_service.settings import ResearchSettings
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle

SERVICE_ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2025, 3, 1, tzinfo=UTC)


def _candles(minutes: list[int], volume: int = 1) -> list[Candle]:
    one = Decimal("1.5")
    return [Candle(T0 + timedelta(minutes=m), one, one, one, one, Decimal(volume)) for m in minutes]


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from research.market_candle"))
        conn.execute(text("delete from research.funding_rate"))
        conn.execute(text("delete from research.daily_candle"))
        conn.execute(text("delete from research.funding_rate_8h"))
    yield eng
    eng.dispose()


def test_empty_store(engine: Engine) -> None:
    store = HistoryStore(engine)
    coverage = store.coverage("BTCUSD")

    assert store.last_day("BTCUSD") is None
    assert (coverage.first, coverage.last, coverage.candles, coverage.missing_minutes) == (None, None, 0, 0)
    assert (coverage.zero_volume, coverage.gaps) == (0, [])


def test_adding_a_day_twice_keeps_one_copy(engine: Engine) -> None:
    store = HistoryStore(engine)

    assert store.add_day("BTCUSD", _candles([0, 1, 2])) == 3
    assert store.add_day("BTCUSD", _candles([0, 1, 2, 3])) == 1
    assert store.coverage("BTCUSD").candles == 4
    assert store.last_day("BTCUSD") == date(2025, 3, 1)


def test_gaps_are_counted_longest_first(engine: Engine) -> None:
    store = HistoryStore(engine)
    store.add_day("BTCUSD", _candles([0, 1, 5, 66]))  # 2-4 and 6-65 are missing

    coverage = store.coverage("BTCUSD")

    assert coverage.missing_minutes == 63
    assert coverage.gaps == [Gap(T0 + timedelta(minutes=5), 60), Gap(T0 + timedelta(minutes=1), 3)]


def test_only_the_ten_longest_gaps_are_listed(engine: Engine) -> None:
    store = HistoryStore(engine)
    store.add_day("BTCUSD", _candles(list(range(0, 24, 2))))

    coverage = store.coverage("BTCUSD")

    assert (coverage.missing_minutes, len(coverage.gaps)) == (11, 10)


def test_symbols_do_not_mix_and_quiet_minutes_are_counted(engine: Engine) -> None:
    store = HistoryStore(engine)
    store.add_day("BTCUSD", _candles([0]))
    store.add_day("ETHUSD", _candles([10, 11], volume=0))

    assert (store.coverage("BTCUSD").candles, store.coverage("BTCUSD").zero_volume) == (1, 0)
    assert (store.coverage("ETHUSD").candles, store.coverage("ETHUSD").zero_volume) == (2, 2)


def test_a_failing_day_leaves_nothing_behind(engine: Engine) -> None:
    store = HistoryStore(engine)
    bad = _candles([0, 1])
    bad[1] = Candle(bad[1].open_time, None, bad[1].high, bad[1].low, bad[1].close, bad[1].volume)  # type: ignore[arg-type]

    with pytest.raises(IntegrityError):
        store.add_day("BTCUSD", bad)

    assert store.coverage("BTCUSD").candles == 0


def test_candles_of_a_range_in_order(engine: Engine) -> None:
    store = HistoryStore(engine)
    store.add_day("ETHUSD", _candles([1]))
    store.add_day("BTCUSD", _candles([3, 0, 1, 2]))

    found = list(store.candles("BTCUSD", T0 + timedelta(minutes=1), T0 + timedelta(minutes=3)))

    assert found == _candles([1, 2])


def test_funding_is_stored_once_and_missing_hours_are_counted(engine: Engine) -> None:
    store = HistoryStore(engine)
    assert store.last_funding_day("BTCUSD") is None
    rates = [(T0 + timedelta(hours=h), Decimal(rate)) for h, rate in ((0, "0.01"), (1, "-0.002"), (25, "0.03"))]

    assert store.add_funding("BTCUSD", rates) == 3
    assert store.add_funding("BTCUSD", rates) == 0

    assert store.last_funding_day("BTCUSD") == date(2025, 3, 2)
    assert store.funding("BTCUSD", T0 + timedelta(hours=1), T0 + timedelta(hours=25)) == {rates[1][0]: rates[1][1]}
    coverage = store.coverage("BTCUSD")
    assert (coverage.funding_hours, coverage.missing_funding_hours) == (3, 23)


def _day(day: int) -> Candle:
    price = Decimal(100 + day)
    return Candle(T0 + timedelta(days=day), price, price, price, price, Decimal("0.5"))


def test_daily_candles_are_kept_apart_from_minutes(engine: Engine) -> None:
    store = HistoryStore(engine)

    assert store.add_daily("BTCUSD", [_day(1), _day(0), _day(2)]) == 3
    assert store.add_daily("BTCUSD", [_day(0), _day(3)]) == 1

    assert list(store.daily("BTCUSD", T0, T0 + timedelta(days=2))) == [_day(0), _day(1)]
    assert list(store.daily("ETHUSD", T0, T0 + timedelta(days=2))) == []
    assert store.coverage("BTCUSD").candles == 0


def test_8h_funding_belongs_to_the_hours_before_it(engine: Engine) -> None:
    store = HistoryStore(engine)
    rates = [(T0 + timedelta(hours=8 * i), Decimal(rate)) for i, rate in enumerate(("0.01", "-0.02", "0.03", "0.04"))]

    assert store.add_funding_8h("BTCUSD", rates) == 4
    assert store.add_funding_8h("BTCUSD", rates) == 0

    # the rate at the start pays for the hours before the start, the rate at the end for the last hours
    assert store.funding_8h("BTCUSD", T0, T0 + timedelta(hours=16)) == dict(rates[1:3])


def test_long_history_migration_down_and_up_keeps_recorded_tries(engine: Engine, settings: DatabaseSettings) -> None:
    lab = LabStore(engine)
    before = lab.count()
    lab.record("momentum", "long_only", "long_history", (T0, T0), {}, {}, False, "code")
    config = Config(str(SERVICE_ROOT / "alembic.ini"))
    config.attributes["settings"] = settings

    try:
        command.downgrade(config, "0007")
        assert lab.count() == before + 1
        with pytest.raises(IntegrityError):
            lab.record("momentum", "long_only", "long_history", (T0, T0), {}, {}, False, "code")
    finally:
        command.upgrade(config, "head")
    lab.record("momentum", "long_only", "long_history", (T0, T0), {}, {}, False, "code")


def test_history_endpoint(engine: Engine, settings: DatabaseSettings) -> None:
    HistoryStore(engine).add_day("BTCUSD", _candles([0, 1, 5]))

    with TestClient(create_app(settings, ResearchSettings(core_base_url="http://core"))) as client:
        body = client.get("/api/v1/history").json()

    assert body == [
        {
            "symbol": "BTCUSD",
            "first": "2025-03-01T00:00:00+00:00",
            "last": "2025-03-01T00:05:00+00:00",
            "candles": 3,
            "missing_minutes": 3,
            "zero_volume": 0,
            "gaps": [{"after": "2025-03-01T00:01:00+00:00", "minutes": 3}],
            "funding_hours": 0,
            "missing_funding_hours": 0,
        },
        {
            "symbol": "ETHUSD",
            "first": None,
            "last": None,
            "candles": 0,
            "missing_minutes": 0,
            "zero_volume": 0,
            "gaps": [],
            "funding_hours": 0,
            "missing_funding_hours": 0,
        },
    ]
