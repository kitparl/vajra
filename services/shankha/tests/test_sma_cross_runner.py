import asyncio
import json
import logging
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from signal_service.alerts import SHADOW_DRIFT, SHADOW_ERROR
from signal_service.drift import DriftReport, FeatureDrift
from signal_service.main import create_app
from signal_service.settings import HeartbeatSettings, StrategySettings
from signal_service.shadow_book import ShadowBook
from signal_service.signal_log import SignalLog, SignalRow
from signal_service.sma_cross_runner import SmaCrossRunner
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from vajra_common.core_client import CoreUnavailable, SignalOrder
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import FEATURE_NAMES, history_needed

SERVICE_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, 12, 5, 30, tzinfo=UTC)
CROSS_UP = [5, 5, 5, 4, 7]
NO_CROSS = [5, 5, 5, 4, 4]
LONG_CROSS_UP = [100] * 250 + [99, 104]  # enough history for the shadow features


def _candles(closes: list[int], first_open: datetime) -> list[Candle]:
    return [
        Candle(first_open + timedelta(minutes=i), Decimal(c), Decimal(c), Decimal(c), Decimal(c), Decimal(1))
        for i, c in enumerate(closes)
    ]


def _at(minute: int, closes: list[int]) -> list[Candle]:
    """Candles ending at 12:<minute>, one per minute."""
    return _candles(closes, datetime(2026, 1, 1, 12, minute, tzinfo=UTC) - timedelta(minutes=len(closes) - 1))


def _live(minute: int, closes: list[int]) -> list[Candle]:
    """Like _at, plus the newest stored candle (a snapshot, value 0) one minute later; it must never be decided on."""
    return [*_at(minute, closes), *_candles([0], datetime(2026, 1, 1, 12, minute + 1, tzinfo=UTC))]


class FakeCore:
    def __init__(
        self, candles: list[Candle], position: int = 0, down: bool = False, wide_down: timedelta | None = None
    ) -> None:
        self.candle_rows = candles
        self.position = position
        self.down = down
        self.wide_down = wide_down  # fail any candle call whose window is longer than this
        self.venues: list[str] = []
        self.ranges: list[tuple[datetime, datetime]] = []
        self.orders: dict[uuid.UUID, SignalOrder] = {}
        self.orders_error: Exception | None = None
        self.asked: list[uuid.UUID] = []

    def signal_orders(self, signal_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, SignalOrder]:
        self.asked.extend(signal_ids)
        if self.orders_error is not None:
            raise self.orders_error
        return {i: self.orders[i] for i in signal_ids if i in self.orders}

    def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        self.ranges.append((start, end))
        if self.down or (self.wide_down is not None and end - start > self.wide_down):
            raise CoreUnavailable("down")
        return self.candle_rows

    def position_size(self, venue: str, symbol: str) -> int:
        self.venues.append(venue)
        return self.position


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[uuid.UUID] = []

    async def publish(self, row: SignalRow) -> None:
        self.published.append(row.signal_id)

    async def publish_alert(self, alert: object) -> None:
        pass


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from signal.paper_decision"))
        conn.execute(text("delete from signal.signal_log"))
        conn.execute(text("delete from signal.shadow_decision"))
        conn.execute(text("delete from signal.alert_outbox"))
    yield eng
    eng.dispose()


def _runner(
    engine: Engine,
    core: FakeCore,
    publisher: FakePublisher | None = None,
    mode: str = "PAPER",
    book: ShadowBook | None = None,
    clock: Any = lambda: NOW,
    paper: Any = None,
) -> SmaCrossRunner:
    return SmaCrossRunner(
        SignalLog(engine),
        publisher or FakePublisher(),
        core,  # type: ignore[arg-type]
        SmaCross(fast=2, slow=3),
        StrategySettings(core_base_url="http://core:8081", sma_fast=2, sma_slow=3),
        mode,
        clock=clock,
        book=book,
        paper=paper,
    )


def _book(engine: Engine, model: Any, clock: Any = lambda: NOW) -> ShadowBook:
    return ShadowBook(engine, model, SmaCross(fast=2, slow=3), "BTCUSD", clock)


def _shadow_rows(engine: Engine) -> list[tuple[str, uuid.UUID | None, datetime]]:
    sql = text("select status, signal_id, decision_time from signal.shadow_decision order by decision_time")
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sql)]  # type: ignore[misc]


def _alert_codes(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return [r[0] for r in conn.execute(text("select code from signal.alert_outbox order by id"))]


def _rows(engine: Engine) -> list[tuple[str, str, str, datetime, bool]]:
    sql = text(
        "select strategy, symbol, side, candle_time, published_at is not null "
        "from signal.signal_log order by generated_at"
    )
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sql)]  # type: ignore[misc]


def test_buy_signal_published_on_cross_up(engine: Engine) -> None:
    candles = _at(4, CROSS_UP)
    publisher = FakePublisher()

    asyncio.run(_runner(engine, FakeCore(_live(4, CROSS_UP)), publisher).tick())

    assert _rows(engine) == [("sma_cross", "BTCUSD", "BUY", candles[-1].open_time, True)]
    assert len(publisher.published) == 1


def test_fetches_window_ending_now(engine: Engine) -> None:
    core = FakeCore(_live(4, CROSS_UP))

    asyncio.run(_runner(engine, core).tick())

    assert core.ranges == [(NOW - timedelta(minutes=11), NOW)]


def test_open_candle_is_excluded(engine: Engine) -> None:
    closed = _at(4, CROSS_UP)
    open_candle = _candles([0], datetime(2026, 1, 1, 12, 5, tzinfo=UTC))  # would cancel the cross

    asyncio.run(_runner(engine, FakeCore(closed + open_candle)).tick())

    assert [r[2] for r in _rows(engine)] == ["BUY"]


def test_cross_only_in_open_candle_does_nothing(engine: Engine) -> None:
    closed = _at(4, NO_CROSS)
    open_candle = _candles([7], datetime(2026, 1, 1, 12, 5, tzinfo=UTC))

    asyncio.run(_runner(engine, FakeCore(closed + open_candle)).tick())

    assert _rows(engine) == []


def test_newest_stored_candle_is_never_decided_on(engine: Engine) -> None:
    closed_by_clock = _at(4, CROSS_UP)  # newest opens 12:04, closed at 12:05 < now, but may be a mid-minute snapshot
    asyncio.run(_runner(engine, FakeCore(closed_by_clock)).tick())
    assert _rows(engine) == []

    next_candle = _candles([0], datetime(2026, 1, 1, 12, 5, tzinfo=UTC))
    asyncio.run(_runner(engine, FakeCore(closed_by_clock + next_candle)).tick())
    assert [(r[2], r[3]) for r in _rows(engine)] == [("BUY", closed_by_clock[-1].open_time)]


def test_stale_candles_do_nothing(engine: Engine) -> None:
    # newest final candle opens 12:01 (12:02 is the dropped snapshot); now 12:05:30 is more than 4 min later
    asyncio.run(_runner(engine, FakeCore(_live(1, CROSS_UP))).tick())

    assert _rows(engine) == []


def test_core_down_skips_tick(engine: Engine) -> None:
    asyncio.run(_runner(engine, FakeCore([], down=True)).tick())

    assert _rows(engine) == []


def test_no_second_signal_for_same_candle(engine: Engine) -> None:
    core = FakeCore(_live(4, CROSS_UP))
    runner = _runner(engine, core)

    asyncio.run(runner.tick())
    asyncio.run(runner.tick())
    asyncio.run(_runner(engine, core).tick())  # restart

    assert len(_rows(engine)) == 1


def test_unique_index_is_backstop_when_guard_is_raced(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    core = FakeCore(_live(4, CROSS_UP))
    asyncio.run(_runner(engine, core).tick())
    monkeypatch.setattr(SignalLog, "has_signal_for_candle", lambda *_: False)
    publisher = FakePublisher()

    asyncio.run(_runner(engine, core, publisher).tick())

    assert len(_rows(engine)) == 1
    assert publisher.published == []


def test_unpublished_rows_round_trip_with_candle_time(engine: Engine) -> None:
    candles = _at(4, CROSS_UP)
    asyncio.run(_runner(engine, FakeCore(_live(4, CROSS_UP))).tick())
    with engine.begin() as conn:
        conn.execute(text("update signal.signal_log set published_at = null"))

    (row,) = SignalLog(engine).unpublished(10)

    assert row.candle_time == candles[-1].open_time


def test_position_read_for_trading_mode_venue(engine: Engine) -> None:
    core = FakeCore(_live(4, CROSS_UP))

    asyncio.run(_runner(engine, core, mode="DELTA_TESTNET").tick())

    assert core.venues == ["DELTA_TESTNET"]


def test_core_base_url_required_for_sma_cross() -> None:
    with pytest.raises(ValidationError):
        StrategySettings()
    assert StrategySettings(strategy="none").core_base_url is None


def test_strategy_none_starts_no_task(settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbidden(*_: object, **__: object) -> None:
        raise AssertionError("no runner may be constructed for strategy none")

    monkeypatch.setattr("signal_service.main.SmaCrossRunner", _forbidden)
    monkeypatch.setattr("signal_service.main.Heartbeat", _forbidden)
    unreachable = HeartbeatSettings(kafka_bootstrap="localhost:1")

    with TestClient(create_app(settings, unreachable, StrategySettings(strategy="none"))) as client:
        assert client.get("/health").status_code == 200


def _outbox_row(engine: Engine, candle_time: datetime) -> SignalRow:
    row = SignalRow(uuid.uuid4(), "sma_cross", "BTCUSD", "BUY", "MARKET", 1, candle_time, candle_time)
    SignalLog(engine).insert(row)
    return row


def _expired(engine: Engine) -> list[bool]:
    with engine.connect() as conn:
        return [r[0] for r in conn.execute(text("select expired_at is not null from signal.signal_log"))]


def test_stale_outbox_signal_is_expired_not_published(engine: Engine, caplog: pytest.LogCaptureFixture) -> None:
    row = _outbox_row(engine, NOW - timedelta(minutes=10))
    publisher = FakePublisher()

    with caplog.at_level(logging.WARNING):
        asyncio.run(_runner(engine, FakeCore([], down=True), publisher).tick())

    assert publisher.published == []
    assert _expired(engine) == [True]
    assert SignalLog(engine).unpublished(10) == []
    assert str(row.signal_id) in caplog.text


def test_fresh_outbox_signal_is_republished(engine: Engine) -> None:
    row = _outbox_row(engine, NOW - timedelta(minutes=1))
    publisher = FakePublisher()

    asyncio.run(_runner(engine, FakeCore([], down=True), publisher).tick())

    assert publisher.published == [row.signal_id]
    assert _expired(engine) == [False]


def test_old_heartbeat_row_expired_by_sma_runner(engine: Engine) -> None:
    row = SignalRow(uuid.uuid4(), "heartbeat", "BTCUSD", "BUY", "MARKET", 1, NOW - timedelta(days=5))
    SignalLog(engine).insert(row)
    publisher = FakePublisher()

    asyncio.run(_runner(engine, FakeCore([], down=True), publisher).tick())

    assert publisher.published == []
    assert _expired(engine) == [True]


def test_other_integrity_errors_are_not_swallowed(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    taken = uuid.uuid4()
    SignalLog(engine).insert(SignalRow(taken, "heartbeat", "BTCUSD", "BUY", "MARKET", 1, NOW))
    monkeypatch.setattr("signal_service.sma_cross_runner.uuid4", lambda: taken)

    with pytest.raises(IntegrityError):
        asyncio.run(_runner(engine, FakeCore(_live(4, CROSS_UP))).tick())


def test_shadow_fetches_feature_history(engine: Engine, fake_model: Any) -> None:
    core = FakeCore(_live(4, CROSS_UP))

    asyncio.run(_runner(engine, core, book=_book(engine, fake_model())).tick())

    # the real signal step keeps its plain window; shadow makes its own call afterwards
    assert core.ranges == [(NOW - timedelta(minutes=11), NOW), (NOW - timedelta(minutes=history_needed(3) + 8), NOW)]


def _insert_open_decision(engine: Engine, entry_time: datetime) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, "
                "created_at, status, entry_time, entry_price) values "
                "(:id, 'tiny', 1, 'BTCUSD', :t, :t, 'open', :e, 100)"
            ),
            {"id": uuid.uuid4(), "t": entry_time - timedelta(minutes=1), "e": entry_time},
        )


def test_shadow_extends_window_for_open_decision_capped_at_seven_days(engine: Engine, fake_model: Any) -> None:
    entry = NOW - timedelta(hours=10)
    _insert_open_decision(engine, entry)
    core = FakeCore(_live(4, CROSS_UP))
    asyncio.run(_runner(engine, core, book=_book(engine, fake_model())).tick())
    assert [r[0] for r in core.ranges] == [NOW - timedelta(minutes=11), entry - timedelta(minutes=3 + 8)]

    with engine.begin() as conn:
        conn.execute(
            text(
                "update signal.shadow_decision set entry_time = :e, status = 'open', reason = null "
                "where reason = 'history_gap'"
            ),
            {"e": NOW - timedelta(days=10)},
        )
    core = FakeCore(_live(4, CROSS_UP))
    asyncio.run(_runner(engine, core, book=_book(engine, fake_model())).tick())
    assert [r[0] for r in core.ranges] == [NOW - timedelta(minutes=11), NOW - timedelta(days=7)]


def test_shadow_records_the_buy_missed_while_the_laptop_slept(engine: Engine, fake_model: Any) -> None:
    times = [NOW]
    clock = lambda: times[0]  # noqa: E731
    core = FakeCore(_live(4, [100] * 260))
    publisher = FakePublisher()
    runner = _runner(engine, core, publisher, book=_book(engine, fake_model(), clock), clock=clock)
    asyncio.run(runner.tick())

    times[0] = NOW + timedelta(hours=10)
    slept = [99, 104, 105, 95, 94] + [94] * 595  # one full trade, then flat until now
    candles = _candles([100] * 260 + slept + [0], _at(4, [100] * 260)[0].open_time)
    core.candle_rows = candles
    asyncio.run(runner.tick())

    assert _shadow_rows(engine) == [("closed", None, candles[261].open_time)]
    assert core.ranges[-1][0] <= candles[261 - history_needed(3) + 1].open_time
    assert publisher.published == []  # a missed BUY is never traded late


def test_shadow_fetch_failure_never_blocks_signal(engine: Engine, fake_model: Any) -> None:
    _insert_open_decision(engine, NOW - timedelta(hours=10))  # restart with an open decision: wide shadow window
    times = [NOW]
    clock = lambda: times[0]  # noqa: E731
    publisher = FakePublisher()
    runner = _runner(engine, FakeCore([]), publisher, book=_book(engine, fake_model(), clock), clock=clock)

    for minutes_later in (0, 3, 6):
        times[0] = NOW + timedelta(minutes=minutes_later)
        core = FakeCore(_live(4 + minutes_later, CROSS_UP), wide_down=timedelta(minutes=11))
        runner._core = core  # type: ignore[assignment]
        asyncio.run(runner.tick())
        assert core.ranges[0] == (times[0] - timedelta(minutes=11), times[0])
        assert len(core.ranges) == 2  # the failing shadow call came after the real one

    assert len(publisher.published) == 3
    assert _alert_codes(engine) == [SHADOW_ERROR]


def test_entry_independent_of_core_position(engine: Engine, fake_model: Any) -> None:
    core = FakeCore(_live(4, LONG_CROSS_UP), position=1)

    asyncio.run(_runner(engine, core, book=_book(engine, fake_model())).tick())

    assert _rows(engine) == []
    assert _shadow_rows(engine) == [("open", None, _at(4, LONG_CROSS_UP)[-1].open_time)]


def test_signal_id_linked_when_real_buy_same_candle(engine: Engine, fake_model: Any) -> None:
    core = FakeCore(_live(4, LONG_CROSS_UP))

    asyncio.run(_runner(engine, core, book=_book(engine, fake_model())).tick())

    with engine.connect() as conn:
        signal_id = conn.execute(text("select signal_id from signal.signal_log")).scalar()
    assert signal_id is not None
    assert _shadow_rows(engine) == [("open", signal_id, _at(4, LONG_CROSS_UP)[-1].open_time)]


def test_shadow_exception_never_reaches_runner(engine: Engine, fake_model: Any) -> None:
    times = [NOW]
    clock = lambda: times[0]  # noqa: E731
    publisher = FakePublisher()
    runner = _runner(engine, FakeCore([]), publisher, book=_book(engine, fake_model(fail=True), clock), clock=clock)

    for minutes_later, codes in ((0, 1), (5, 1), (11, 2)):
        times[0] = NOW + timedelta(minutes=minutes_later)
        runner._core = FakeCore(_live(4 + minutes_later, LONG_CROSS_UP))  # type: ignore[assignment]
        asyncio.run(runner.tick())
        assert _alert_codes(engine) == [SHADOW_ERROR] * codes

    assert len(publisher.published) == 3
    assert [r[0] for r in _shadow_rows(engine)] == ["error"] * 3


def test_shadow_window_failure_never_reaches_runner(
    engine: Engine, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _broken(_: ShadowBook) -> None:
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(ShadowBook, "history_start", _broken)
    publisher = FakePublisher()

    asyncio.run(_runner(engine, FakeCore(_live(4, CROSS_UP)), publisher, book=_book(engine, fake_model())).tick())

    assert len(publisher.published) == 1
    assert _alert_codes(engine) == [SHADOW_ERROR]


def _walk_candles() -> list[Candle]:
    closes = [100] * 250
    step = 0
    for i in range(120):
        step = (step + (7 if i % 3 else -11)) % 13
        closes.append(95 + step)
    return _candles(closes, datetime(2026, 1, 1, 6, 0, tzinfo=UTC))


def _replay(engine: Engine, candles: list[Candle], book: ShadowBook | None, times: list[datetime]) -> list[tuple]:
    core = FakeCore([])
    runner = _runner(engine, core, book=book, clock=lambda: times[0])
    for newest in range(240, len(candles) - 1):
        times[0] = candles[newest + 1].open_time + timedelta(seconds=30)
        core.candle_rows = candles[: newest + 2]  # the last one is the dropped snapshot
        calls_before = len(core.ranges)
        asyncio.run(runner.tick())
        assert core.ranges[calls_before] == (times[0] - timedelta(minutes=11), times[0])  # plain real window
        sides = _rows(engine)
        core.position = 1 if sides and sides[-1][2] == "BUY" else 0
    return [(r[2], r[3]) for r in _rows(engine)]


def test_runner_signals_identical_with_and_without_shadow(engine: Engine, fake_model: Any) -> None:
    candles = _walk_candles()
    times = [NOW]

    without = _replay(engine, candles, None, times)
    with engine.begin() as conn:
        conn.execute(text("delete from signal.signal_log"))
    shadowed = _replay(engine, candles, _book(engine, fake_model(), lambda: times[0]), times)

    assert len(without) > 4
    assert shadowed == without
    assert {r[0] for r in _shadow_rows(engine)} >= {"closed"}


class _SteppingCore(FakeCore):
    """Each candle call returns the next stored-candle list: core's sync can add a candle between two calls."""

    def __init__(self, *responses: list[Candle]) -> None:
        super().__init__(list(responses[0]))
        self._responses = list(responses)

    def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        self.ranges.append((start, end))
        return self._responses[min(len(self.ranges), len(self._responses)) - 1]


def test_shadow_decides_on_the_signal_steps_candle_even_if_core_synced_one_more(
    engine: Engine, fake_model: Any
) -> None:
    later = NOW + timedelta(minutes=1)  # the next candle has closed by the time shadow fetches
    core = _SteppingCore(_live(4, LONG_CROSS_UP), _live(5, [*LONG_CROSS_UP, 105]))

    asyncio.run(_runner(engine, core, book=_book(engine, fake_model()), clock=lambda: later).tick())

    cross = _at(4, LONG_CROSS_UP)[-1].open_time
    with engine.connect() as conn:
        signal_id = conn.execute(text("select signal_id from signal.signal_log")).scalar()
    assert _shadow_rows(engine) == [("open", signal_id, cross)]


# --- missed exits --------------------------------------------------------------------------------

AFTER_CROSS_DOWN = [5, 5, 5, 6, 3, 3]  # the cross down is one candle before the newest


def _signal(engine: Engine, side: str, minutes_ago: int) -> SignalRow:
    """A sent sma_cross signal decided `minutes_ago` minutes before 12:05."""
    at = datetime(2026, 1, 1, 12, 5, tzinfo=UTC) - timedelta(minutes=minutes_ago)
    row = SignalRow(uuid.uuid4(), "sma_cross", "BTCUSD", side, "MARKET", 1, at, at)
    log = SignalLog(engine)
    log.insert(row)
    log.mark_published(row.signal_id, at)
    return row


def _sides(engine: Engine) -> list[str]:
    return [r[2] for r in _rows(engine)]


def test_missed_cross_down_still_exits_the_long(engine: Engine) -> None:
    _signal(engine, "BUY", 600)
    publisher = FakePublisher()

    asyncio.run(_runner(engine, FakeCore(_live(4, AFTER_CROSS_DOWN), position=1), publisher).tick())

    newest = _at(4, AFTER_CROSS_DOWN)[-1].open_time
    assert [(r[2], r[3]) for r in _rows(engine)][1:] == [("SELL", newest)]
    assert len(publisher.published) == 1


def test_missed_exit_is_sent_once_while_the_sell_is_filling(engine: Engine) -> None:
    _signal(engine, "BUY", 600)
    times = [NOW]
    core = FakeCore(_live(4, AFTER_CROSS_DOWN), position=1)
    runner = _runner(engine, core, clock=lambda: times[0])
    asyncio.run(runner.tick())

    times[0] = NOW + timedelta(minutes=1)
    core.candle_rows = _live(5, [*AFTER_CROSS_DOWN, 3])
    asyncio.run(runner.tick())

    assert _sides(engine) == ["BUY", "SELL"]


def test_expired_sell_is_sent_again(engine: Engine) -> None:
    _signal(engine, "BUY", 600)
    SignalLog(engine).mark_expired(_signal(engine, "SELL", 30).signal_id, NOW, "stale")

    asyncio.run(_runner(engine, FakeCore(_live(4, AFTER_CROSS_DOWN), position=1)).tick())

    assert _sides(engine) == ["BUY", "SELL", "SELL"]


@pytest.mark.parametrize("last_side", [None, "SELL"])
def test_long_not_opened_by_the_strategy_is_left_alone(engine: Engine, last_side: str | None) -> None:
    if last_side:
        _signal(engine, last_side, 600)

    asyncio.run(_runner(engine, FakeCore(_live(4, AFTER_CROSS_DOWN), position=1)).tick())

    assert _sides(engine) == ([last_side] if last_side else [])


def _order(state: str, filled: int = 0) -> SignalOrder:
    return SignalOrder(state, None, filled, Decimal(3) if filled else None, Decimal(0))


def _long_with_sell(engine: Engine, order: SignalOrder | None, minutes_ago: int = 6) -> FakeCore:
    """The strategy's long is still open although its SELL was sent; core knows `order` for that SELL."""
    _signal(engine, "BUY", 600)
    sell = _signal(engine, "SELL", minutes_ago)
    core = FakeCore(_live(4, AFTER_CROSS_DOWN), position=1)
    if order is not None:
        core.orders[sell.signal_id] = order
    return core


@pytest.mark.parametrize("state", ["RISK_REJECTED", "REJECTED", "CANCELLED", "EXPIRED"])
def test_refused_sell_is_sent_again(engine: Engine, state: str) -> None:
    publisher = FakePublisher()

    asyncio.run(_runner(engine, _long_with_sell(engine, _order(state)), publisher).tick())

    assert _sides(engine) == ["BUY", "SELL", "SELL"]
    assert len(publisher.published) == 1


@pytest.mark.parametrize(
    "order",
    [None, _order("NEW"), _order("SENT"), _order("UNKNOWN"), _order("FILLED", 1), _order("CANCELLED", 1)],
    ids=["no order yet", "new", "sent", "unknown", "filled", "partly filled"],
)
def test_sell_that_may_have_sold_is_not_sent_again(engine: Engine, order: SignalOrder | None) -> None:
    asyncio.run(_runner(engine, _long_with_sell(engine, order)).tick())

    assert _sides(engine) == ["BUY", "SELL"]


def test_refused_sell_is_tried_at_most_every_five_minutes(engine: Engine) -> None:
    core = _long_with_sell(engine, _order("RISK_REJECTED"), minutes_ago=0)
    times = [NOW]
    runner = _runner(engine, core, clock=lambda: times[0])

    for minute in range(1, 12):  # 12:06:30 to 12:16:30, every SELL refused
        times[0] = NOW + timedelta(minutes=minute)
        core.candle_rows = _live(4 + minute, [50, 50, 50, 60, 30, 30, *range(29, 29 - minute, -1)])
        asyncio.run(runner.tick())
        core.orders.update({row[0]: _order("RISK_REJECTED") for row in _signal_ids(engine)})

    assert _sides(engine) == ["BUY", "SELL", "SELL", "SELL"]


def _signal_ids(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(text("select signal_id from signal.signal_log")))


def test_refused_sell_is_dropped_when_the_trend_is_up_again(engine: Engine) -> None:
    core = _long_with_sell(engine, _order("RISK_REJECTED"))
    core.candle_rows = _live(4, [5, 5, 6, 3, 7, 8])

    asyncio.run(_runner(engine, core).tick())

    assert _sides(engine) == ["BUY", "SELL"]


def test_refused_sell_is_dropped_when_the_long_is_closed(engine: Engine) -> None:
    core = _long_with_sell(engine, _order("RISK_REJECTED"))
    core.position = 0

    asyncio.run(_runner(engine, core).tick())

    assert _sides(engine) == ["BUY", "SELL"]
    assert core.asked == []


@pytest.mark.parametrize("error", [CoreUnavailable("down"), RuntimeError("unexpected answer")])
def test_unknown_order_state_sends_nothing_and_the_tick_goes_on(
    engine: Engine, fake_model: Any, error: Exception
) -> None:
    core = _long_with_sell(engine, _order("RISK_REJECTED"))
    core.orders_error = error

    asyncio.run(_runner(engine, core, book=_book(engine, fake_model(0.7))).tick())

    assert _sides(engine) == ["BUY", "SELL"]
    assert len(core.ranges) == 2  # the shadow step still made its own candle call


def test_long_is_kept_when_the_trend_is_up_again(engine: Engine) -> None:
    _signal(engine, "BUY", 600)  # a cross down and a new cross up both happened while the service was down

    asyncio.run(_runner(engine, FakeCore(_live(4, [5, 5, 6, 3, 7, 8]), position=1)).tick())

    assert _sides(engine) == ["BUY"]


def test_missed_buy_is_not_sent_late(engine: Engine) -> None:
    asyncio.run(_runner(engine, FakeCore(_live(4, [*CROSS_UP, 7]))).tick())

    assert _rows(engine) == []


# --- drift ---------------------------------------------------------------------------------------


def _flat_until(now: datetime) -> list[Candle]:
    """Closed flat candles up to the minute before `now`, plus the snapshot: no cross, so no shadow decision."""
    return _candles([5] * 6, now.replace(second=0) - timedelta(minutes=5))


def _report(status: str) -> DriftReport:
    features = [FeatureDrift("ret_15", 0.4, "alert"), FeatureDrift("vol_15", 0.01, "ok")] if status == "alert" else []
    return DriftReport(status, 60, features)


def _tick_at(runner: SmaCrossRunner, times: list[datetime], at: datetime) -> None:
    times[0] = at
    runner._core = FakeCore(_flat_until(at))  # type: ignore[assignment]
    asyncio.run(runner.tick())


def _drift_runner(engine: Engine, fake_model: Any, times: list[datetime]) -> SmaCrossRunner:
    clock = lambda: times[0]  # noqa: E731
    return _runner(engine, FakeCore([]), book=_book(engine, fake_model(), clock), clock=clock)


def test_persistent_drift_alerts_once_per_day(engine: Engine, fake_model: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ShadowBook, "drift", lambda _: _report("alert"))
    times = [NOW]
    runner = _drift_runner(engine, fake_model, times)

    for later, alerts in ((timedelta(0), 1), (timedelta(minutes=11), 1), (timedelta(hours=23), 1)):
        _tick_at(runner, times, NOW + later)
        assert _alert_codes(engine) == [SHADOW_DRIFT] * alerts
    _tick_at(runner, times, NOW + timedelta(hours=24, minutes=1))

    assert _alert_codes(engine) == [SHADOW_DRIFT] * 2
    with engine.connect() as conn:
        assert conn.execute(text("select severity, message from signal.alert_outbox limit 1")).one() == (
            "WARN",
            "shadow drift: ret_15",
        )


def test_drift_checked_at_most_every_ten_minutes(
    engine: Engine, fake_model: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks: list[int] = []
    monkeypatch.setattr(ShadowBook, "drift", lambda _: checks.append(1) or _report("ok"))
    times = [NOW]
    runner = _drift_runner(engine, fake_model, times)

    for minutes in (0, 5, 9, 10, 15):
        _tick_at(runner, times, NOW + timedelta(minutes=minutes))

    assert len(checks) == 2


@pytest.mark.parametrize("status", ["ok", "warn", "insufficient_data", "no_reference"])
def test_drift_below_alert_raises_nothing(
    engine: Engine, fake_model: Any, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    monkeypatch.setattr(ShadowBook, "drift", lambda _: _report(status))
    times = [NOW]

    _tick_at(_drift_runner(engine, fake_model, times), times, NOW)

    assert _alert_codes(engine) == []


def test_drift_failure_never_stops_runner(engine: Engine, fake_model: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def _broken(_: ShadowBook) -> DriftReport:
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(ShadowBook, "drift", _broken)
    publisher = FakePublisher()
    clock = lambda: NOW  # noqa: E731
    runner = _runner(engine, FakeCore(_live(4, CROSS_UP)), publisher, book=_book(engine, fake_model(), clock))

    asyncio.run(runner.tick())

    assert len(publisher.published) == 1
    assert _alert_codes(engine) == []


def test_book_drift_reads_its_model_versions_stored_features(engine: Engine, fake_model: Any) -> None:
    reference = {name: {"edges": [0.1 * i for i in range(1, 10)], "expected": [0.1] * 10} for name in FEATURE_NAMES}
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, "
        "status, features) values (:id, 'tiny', 1, 'BTCUSD', :t, :t, 'closed', cast(:f as jsonb))"
    )
    with engine.begin() as conn:
        for i in range(200):
            features = {name: 5.0 for name in FEATURE_NAMES}
            conn.execute(sql, {"id": uuid.uuid4(), "t": NOW - timedelta(minutes=i), "f": json.dumps(features)})

    report = _book(engine, fake_model(drift_reference=reference)).drift()

    assert (report.status, report.samples) == ("alert", 200)


def _paper(model: Any) -> Any:
    from signal_service.paper_filter import PaperState

    return PaperState(enabled=True, model=model, pin="a" * 64, reason=None if model else "missing")


def _verdicts(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(text("select * from signal.paper_decision order by decision_time")).mappings())


@pytest.mark.parametrize("p,verdict", [(0.5, "allow"), (0.49, "block"), (float("nan"), "error"), (1.1, "error")])
def test_paper_verdict_once_even_after_restart(engine: Engine, fake_model: Any, p: float, verdict: str) -> None:
    core = FakeCore(_live(4, LONG_CROSS_UP))
    publisher = FakePublisher()
    asyncio.run(_runner(engine, core, publisher, paper=_paper(fake_model(p=p))).tick())
    asyncio.run(_runner(engine, core, publisher, paper=_paper(fake_model(version=2))).tick())
    (decision,) = _verdicts(engine)
    assert decision["verdict"] == verdict
    assert decision["model_version"] == 1
    assert decision["threshold"] == 0.5
    if verdict == "allow":
        assert publisher.published == [decision["signal_id"]]
        with engine.connect() as conn:
            assert conn.execute(text("select paper_only from signal.signal_log")).scalar_one()
    else:
        assert not publisher.published and not _rows(engine) and decision["signal_id"] is None
    assert _alert_codes(engine) == (["PAPER_FILTER_ERROR"] if verdict == "error" else [])


@pytest.mark.parametrize("failure", ["load", "history", "short", "inference", "misaligned"])
def test_paper_fails_closed_with_audit(engine: Engine, fake_model: Any, failure: str) -> None:
    candles = _live(4, CROSS_UP if failure == "short" else LONG_CROSS_UP)
    core = FakeCore(candles, wide_down=timedelta(minutes=12) if failure == "history" else None)
    if failure == "misaligned":
        core = _SteppingCore(candles, _live(3, LONG_CROSS_UP))
    state = _paper(None if failure == "load" else fake_model(fail=failure == "inference"))
    asyncio.run(_runner(engine, core, paper=state).tick())
    assert not _rows(engine)
    (decision,) = _verdicts(engine)
    assert decision["verdict"] == ("no_features" if failure == "short" else "error")
    assert decision["reason"]
    assert _alert_codes(engine) == ["PAPER_FILTER_ERROR"]


def test_paper_sell_never_fetches_features_even_when_model_missing(engine: Engine) -> None:
    core = FakeCore(_live(4, [5, 5, 5, 6, 3]), position=1)
    asyncio.run(_runner(engine, core, paper=_paper(None)).tick())
    assert len(core.ranges) == 1
    assert _rows(engine)[0][2] == "SELL"
    with engine.connect() as conn:
        assert conn.execute(text("select paper_only from signal.signal_log")).scalar_one()
    assert not _verdicts(engine)


def test_paper_block_does_not_suppress_shadow_or_look_ahead(engine: Engine, fake_model: Any) -> None:
    core = _SteppingCore(_live(4, LONG_CROSS_UP), _live(5, [*LONG_CROSS_UP, 500]))
    runner = _runner(
        engine,
        core,
        book=_book(engine, fake_model()),
        paper=_paper(fake_model(p=0.2)),
        clock=lambda: NOW + timedelta(minutes=1),
    )
    asyncio.run(runner.tick())
    (decision,) = _verdicts(engine)
    assert decision["features"]["ret_15"] == pytest.approx(0.039220713)
    assert _shadow_rows(engine) == [("open", None, decision["decision_time"])]


def test_paper_retry_keeps_flag_and_signal_id(engine: Engine, fake_model: Any) -> None:
    class Offline(FakePublisher):
        async def publish(self, row: SignalRow) -> None:
            raise RuntimeError("down")

    core = FakeCore(_live(4, LONG_CROSS_UP))
    asyncio.run(_runner(engine, core, Offline(), paper=_paper(fake_model())).tick())
    (pending,) = SignalLog(engine).unpublished(10)
    assert pending.paper_only
    publisher = FakePublisher()
    asyncio.run(_runner(engine, core, publisher, mode="DELTA_TESTNET").tick())
    assert publisher.published == [pending.signal_id]


def test_paper_signal_write_failure_rolls_back_decision(engine: Engine, fake_model: Any) -> None:
    core = FakeCore(_live(4, LONG_CROSS_UP))
    publisher = FakePublisher()
    with engine.begin() as conn:
        conn.execute(text("alter table signal.signal_log add constraint test_failure check (not paper_only)"))
    try:
        asyncio.run(_runner(engine, core, publisher, paper=_paper(fake_model())).tick())
        assert not _verdicts(engine) and not _rows(engine) and not publisher.published
    finally:
        with engine.begin() as conn:
            conn.execute(text("alter table signal.signal_log drop constraint test_failure"))


def test_paper_alert_throttled_but_all_failures_audited(engine: Engine) -> None:
    core = FakeCore([])
    now = NOW
    runner = _runner(engine, core, paper=_paper(None), clock=lambda: now)
    for offset in (0, 3, 10):
        now = NOW + timedelta(minutes=offset)
        core.candle_rows = _live(4 + offset, LONG_CROSS_UP)
        asyncio.run(runner.tick())
    assert len(_verdicts(engine)) == 3
    assert _alert_codes(engine) == ["PAPER_FILTER_ERROR"] * 2
