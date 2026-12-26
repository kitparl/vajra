import asyncio
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from signal_service.alerts import MOMENTUM_ERROR, MOMENTUM_SKIPPED
from signal_service.momentum_runner import MomentumRunner, daily_closes
from signal_service.momentum_store import Decision, MomentumStore
from signal_service.signal_log import SignalLog, SignalRow
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from vajra_common.core_client import CoreUnavailable, SignalOrder
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle
from vajra_strategies.targets import Momentum

SERVICE_ROOT = Path(__file__).resolve().parents[1]
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
TODAY = datetime(2026, 3, 1, tzinfo=UTC)
YESTERDAY = date(2026, 2, 28)
UP = [100] * 28 + [110]
DOWN = [100] * 28 + [90]


def _candle(at: datetime, close: Decimal | int) -> Candle:
    price = Decimal(close)
    return Candle(at, price, price + 1, price - 1, price, Decimal(1))


class FakeCore:
    """Closes of the days before TODAY (oldest first), each as the candles of its last minutes."""

    def __init__(self, closes: list[int], position: int = 0, today: datetime = TODAY) -> None:
        self.closes, self.position, self.today = closes, position, today
        self.fresh = True
        self.down = False
        self.no_close: set[date] = set()
        self.requested = timedelta(0)
        self.filled: set[UUID] = set()
        self.orders_down = False

    def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        assert symbol == "ETHUSD"
        self.requested += end - start
        if self.down:
            raise CoreUnavailable("down")
        rows = [_candle(self.today + i * MINUTE, 1) for i in range(1440)] if self.fresh else []
        for back, close in enumerate(reversed(self.closes), 1):
            midnight = self.today - (back - 1) * DAY
            if (midnight - DAY).date() not in self.no_close:
                rows += [_candle(midnight - 2 * MINUTE, 5), _candle(midnight - MINUTE, close)]
            rows.append(_candle(midnight - 10 * MINUTE, 7))
        return sorted((c for c in rows if start <= c.open_time < end), key=lambda c: c.open_time)

    def position_size(self, venue: str, symbol: str) -> int:
        assert (venue, symbol) == ("PAPER", "ETHUSD")
        return self.position

    def signal_orders(self, signal_ids: Sequence[UUID]) -> dict[UUID, SignalOrder]:
        """Core knows an order for every signal: filled, or refused by risk-service."""
        if self.orders_down:
            raise CoreUnavailable("down")
        filled = SignalOrder("FILLED", None, 1, Decimal(100), Decimal(0))
        refused = SignalOrder("RISK_REJECTED", "HALTED", 0, None, Decimal(0))
        return {signal_id: filled if signal_id in self.filled else refused for signal_id in signal_ids}


class FakePublisher:
    def __init__(self) -> None:
        self.rows: list[SignalRow] = []

    async def publish(self, row: SignalRow) -> None:
        self.rows.append(row)

    async def publish_alert(self, alert: object) -> None:
        pass


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        for table in ("momentum_decision", "signal_log", "alert_outbox"):
            conn.execute(text(f"delete from signal.{table}"))
    yield eng
    eng.dispose()


def _tick(engine: Engine, core: FakeCore, now: datetime | None = None) -> list[SignalRow]:
    """One tick of a freshly started runner; returns what it published."""
    publisher, at = FakePublisher(), now or core.today + 2 * MINUTE
    runner = MomentumRunner(SignalLog(engine), MomentumStore(engine), publisher, core, "ETHUSD", 1, lambda: at)  # type: ignore[arg-type]
    asyncio.run(runner.tick())
    return publisher.rows


def _next_day(core: FakeCore, close: int, position: int) -> FakeCore:
    following = FakeCore([*core.closes, close], position, core.today + DAY)
    following.filled = core.filled
    return following


def _bought(engine: Engine) -> FakeCore:
    """Momentum bought yesterday and core filled the order."""
    core = FakeCore(UP)
    (buy,) = _tick(engine, core)
    core.filled.add(buy.signal_id)
    return core


def _decisions(engine: Engine) -> list[Decision]:
    return MomentumStore(engine).decisions("ETHUSD", 400)


def _alerts(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("select code from signal.alert_outbox order by id")).scalars())


# --- store ---------------------------------------------------------------------------------------


def _row(signal_id: UUID) -> SignalRow:
    return SignalRow(signal_id, "momentum", "ETHUSD", "BUY", "MARKET", 1, TODAY, paper_only=True)


def _decision(signal_id: UUID | None, day: date = YESTERDAY) -> Decision:
    action = "BUY" if signal_id else "NONE"
    return Decision("ETHUSD", day, TODAY, Decimal(110), Decimal(100), 1, 0, False, action, signal_id, None)


def test_a_day_is_decided_once(engine: Engine) -> None:
    store, first, second = MomentumStore(engine), uuid4(), uuid4()

    assert store.last("ETHUSD") is None
    assert store.record(_decision(first), _row(first))
    assert not store.record(_decision(second), _row(second))

    assert store.last("ETHUSD") == _decision(first)
    with engine.connect() as conn:
        assert conn.execute(text("select signal_id from signal.signal_log")).scalars().all() == [first]


def test_decision_and_signal_are_stored_together_or_not_at_all(engine: Engine) -> None:
    store, taken = MomentumStore(engine), uuid4()
    SignalLog(engine).insert(_row(taken))

    with pytest.raises(IntegrityError):
        store.record(_decision(taken), _row(taken))
    assert store.decisions("ETHUSD", 10) == []


def test_newest_decisions_first(engine: Engine) -> None:
    store = MomentumStore(engine)
    for day in (27, 28, 26):
        store.record(_decision(None, date(2026, 2, day)), None)
    assert [d.day.day for d in store.decisions("ETHUSD", 2)] == [28, 27]


# --- closes --------------------------------------------------------------------------------------


def test_closes_need_only_the_last_minutes_of_each_day() -> None:
    core = FakeCore(UP)

    bars = daily_closes(core, "ETHUSD", YESTERDAY, 29)  # type: ignore[arg-type]

    assert [int(b.close) for b in bars] == UP
    assert bars[-1].open_time == TODAY - DAY
    assert core.requested == 29 * 5 * MINUTE


@pytest.mark.parametrize("closes", [UP, DOWN, [100] * 29, list(range(100, 129)), list(range(129, 100, -1))])
def test_same_target_as_on_full_daily_bars(closes: list[int]) -> None:
    bars = daily_closes(FakeCore(closes), "ETHUSD", YESTERDAY, 29)  # type: ignore[arg-type]
    full = [
        Candle(TODAY - (29 - i) * DAY, Decimal(50), Decimal(500), Decimal(1), Decimal(c), Decimal(9))
        for i, c in enumerate(closes)
    ]
    for current in (0, 1):
        assert Momentum(False).target(bars, current) == Momentum(False).target(full, current)


# --- decisions -----------------------------------------------------------------------------------


def test_buy_when_above_and_flat(engine: Engine) -> None:
    (row,) = _tick(engine, FakeCore(UP))

    assert (row.strategy, row.symbol, row.side, row.order_type, row.size) == ("momentum", "ETHUSD", "BUY", "MARKET", 1)
    assert row.paper_only
    assert row.candle_time is None  # the outbox would expire a signal four minutes after its candle
    (decision,) = _decisions(engine)
    assert (decision.day, decision.close, decision.close_28d_ago) == (YESTERDAY, Decimal(110), Decimal(100))
    assert (decision.target, decision.position, decision.action) == (1, 0, "BUY")
    assert decision.signal_id == row.signal_id


def test_decided_late_in_the_day_is_still_published(engine: Engine) -> None:
    assert len(_tick(engine, FakeCore(UP), TODAY + timedelta(hours=9))) == 1


@pytest.mark.parametrize(("closes", "target"), [(DOWN, 0), ([100] * 29, 0)])
def test_quiet_days_are_stored_too(engine: Engine, closes: list[int], target: int) -> None:
    assert _tick(engine, FakeCore(closes)) == []
    (decision,) = _decisions(engine)
    assert (decision.target, decision.action, decision.signal_id) == (target, "NONE", None)


def test_second_tick_and_restart_do_nothing(engine: Engine) -> None:
    core = FakeCore(UP)
    assert len(_tick(engine, core)) == 1
    core.position = 0  # the order was refused
    assert _tick(engine, core) == []
    assert _tick(engine, core, TODAY + timedelta(hours=20)) == []
    assert len(_decisions(engine)) == 1


def test_hold_then_sell_own_long(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    core = _next_day(core, 111, position=1)
    assert _tick(engine, core) == []
    core = _next_day(core, 90, position=1)
    (row,) = _tick(engine, core)
    assert row.side == "SELL"
    assert [d.action for d in _decisions(engine)] == ["SELL", "NONE", "BUY"]


def test_refused_sell_is_tried_again_even_after_a_day_above(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    actions = []
    for close in (90, 90, 120, 90):  # the position never closes, e.g. the kill switch refuses every order
        core = _next_day(core, close, position=1)
        actions.append([row.side for row in _tick(engine, core)])
    assert actions == [["SELL"], ["SELL"], [], ["SELL"]]


def test_sells_no_more_than_its_own_size(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    (row,) = _tick(engine, _next_day(core, 90, position=3))  # two more were bought by hand
    assert (row.side, row.size) == ("SELL", 1)


def test_refused_buy_is_tried_again(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    assert [row.side for row in _tick(engine, _next_day(core, 111, position=0))] == ["BUY"]


def test_waits_for_out_after_somebody_else_closed_the_long(engine: Engine) -> None:
    core = _bought(engine)
    for close in (111, 112, 113):  # closed on the first day, before momentum ever saw it open
        core = _next_day(core, close, position=0)
        assert _tick(engine, core) == []
        newest = _decisions(engine)[0]
        assert (newest.target, newest.action, newest.signal_id) == (1, "NONE", None)
        assert newest.reason == "closed by someone else, waiting for the rule to say out"

    core = _next_day(core, 90, position=0)
    assert _tick(engine, core) == []
    assert _decisions(engine)[0].reason is None
    assert [row.side for row in _tick(engine, _next_day(core, 120, position=0))] == ["BUY"]


def test_waits_after_a_long_that_was_held_for_days(engine: Engine) -> None:
    core = _bought(engine)
    for close in (111, 112):
        core = _next_day(core, close, position=1)
        _tick(engine, core)

    assert _tick(engine, _next_day(core, 113, position=0)) == []


def test_waiting_survives_a_skipped_day(engine: Engine) -> None:
    core = _next_day(_bought(engine), 111, position=0)
    core.no_close.add(date(2026, 3, 1))
    assert _tick(engine, core) == []

    assert _tick(engine, _next_day(core, 112, position=0)) == []


def test_waiting_survives_a_long_opened_and_closed_by_hand(engine: Engine) -> None:
    core = _bought(engine)
    for position in (0, 1, 0):
        core = _next_day(core, 111, position=position)
        assert _tick(engine, core) == []


def test_a_buy_that_was_refused_twice_and_then_filled_waits_too(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    core = _next_day(core, 111, position=0)
    (second,) = _tick(engine, core)
    core.filled.add(second.signal_id)

    assert _tick(engine, _next_day(core, 112, position=0)) == []


def test_own_exit_does_not_wait(engine: Engine) -> None:
    core = _next_day(_bought(engine), 90, position=1)
    assert [row.side for row in _tick(engine, core)] == ["SELL"]
    assert [row.side for row in _tick(engine, _next_day(core, 120, position=0))] == ["BUY"]


def test_nothing_is_decided_while_core_cannot_say_what_became_of_the_buy(engine: Engine) -> None:
    core = _next_day(_bought(engine), 111, position=0)
    core.orders_down = True
    assert _tick(engine, core) == []
    assert len(_decisions(engine)) == 1

    core.orders_down = False
    assert _tick(engine, core) == []
    assert _decisions(engine)[0].action == "NONE"


def test_positions_opened_by_hand_are_left_alone(engine: Engine) -> None:
    core = FakeCore(DOWN, position=2)
    assert _tick(engine, core) == []
    assert _decisions(engine)[0].reason == "position is not momentum's"

    core = _next_day(core, 120, position=-1)
    assert _tick(engine, core) == []


def test_hand_opened_long_after_the_own_one_was_closed(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    core = _next_day(core, 90, position=0)  # closed by the kill switch
    _tick(engine, core)
    assert _tick(engine, _next_day(core, 90, position=1)) == []


def test_expired_buy_does_not_make_a_hand_opened_long_ours(engine: Engine) -> None:
    core = FakeCore(UP)
    (row,) = _tick(engine, core)
    SignalLog(engine).mark_expired(row.signal_id, TODAY, "expired")
    assert _tick(engine, _next_day(core, 90, position=1)) == []


def test_waits_for_a_fresh_candle_of_the_new_day(engine: Engine) -> None:
    core = FakeCore(UP)
    core.fresh = False
    assert _tick(engine, core) == []
    assert _tick(engine, core, TODAY + timedelta(hours=9)) == []  # core is still catching up after sleep
    assert _decisions(engine) == []
    assert _tick(engine, FakeCore(UP), TODAY + timedelta(seconds=20)) != []


def test_first_minutes_of_the_day_do_not_take_yesterdays_candle_for_fresh(engine: Engine) -> None:
    core = FakeCore(UP)
    core.fresh = False
    assert _tick(engine, core, TODAY + timedelta(seconds=20)) == []
    assert _decisions(engine) == []


@pytest.mark.parametrize("missing", [YESTERDAY, YESTERDAY - 28 * DAY, YESTERDAY - 5 * DAY])
def test_missing_close_skips_the_day_with_an_alert(engine: Engine, missing: date) -> None:
    core = FakeCore(UP)
    core.no_close.add(missing)

    assert _tick(engine, core) == []
    assert _tick(engine, core) == []

    (decision,) = _decisions(engine)
    assert (decision.action, decision.target, decision.close) == ("SKIPPED", None, None)
    assert str(missing) in str(decision.reason)
    assert _alerts(engine) == [MOMENTUM_SKIPPED]


def test_ownership_survives_a_skipped_day(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    core = _next_day(core, 111, position=1)
    core.no_close.add(date(2026, 3, 1))
    _tick(engine, core)
    core = _next_day(core, 90, position=1)
    assert [row.side for row in _tick(engine, core)] == ["SELL"]


def test_only_the_newest_day_after_downtime(engine: Engine) -> None:
    core = FakeCore(UP)
    _tick(engine, core)
    late = FakeCore([*UP, 111, 112, 90], position=1, today=TODAY + 3 * DAY)
    assert [row.side for row in _tick(engine, late)] == ["SELL"]
    assert [d.day for d in _decisions(engine)] == [date(2026, 3, 3), YESTERDAY]


def test_core_down_leaves_nothing_behind(engine: Engine) -> None:
    core = FakeCore(UP)
    core.down = True
    assert _tick(engine, core) == []
    assert (_decisions(engine), _alerts(engine)) == ([], [])


def test_unexpected_errors_raise_one_alert_and_the_loop_goes_on(engine: Engine) -> None:
    now = [TODAY + 2 * MINUTE]

    class Broken(FakeCore):
        def position_size(self, venue: str, symbol: str) -> int:
            raise RuntimeError("broken")

    runner = MomentumRunner(
        SignalLog(engine),
        MomentumStore(engine),
        FakePublisher(),
        Broken(UP),
        "ETHUSD",
        1,
        lambda: now[0],  # type: ignore[arg-type]
    )
    for _ in range(3):
        asyncio.run(runner.safe_tick())
    assert _alerts(engine) == [MOMENTUM_ERROR]
    now[0] += timedelta(hours=7)
    asyncio.run(runner.safe_tick())
    assert _alerts(engine) == [MOMENTUM_ERROR] * 2
