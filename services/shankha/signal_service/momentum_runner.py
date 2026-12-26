import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from vajra_common.core_client import CoreClient, CoreUnavailable
from vajra_strategies import Candle
from vajra_strategies.targets import Momentum

from signal_service.alerts import MOMENTUM_ERROR, MOMENTUM_SKIPPED, WARN
from signal_service.momentum_store import Decision, MomentumStore
from signal_service.outbox import MAX_SIGNAL_AGE, Publisher, publish_if_fresh
from signal_service.signal_log import SignalLog, SignalRow

VENUE = "PAPER"  # the trial never runs anywhere else
TICK_SECONDS = 60
CLOSE_WINDOW = timedelta(minutes=5)  # a day's close is its last candle from 23:55 on
ERROR_ALERT_INTERVAL = timedelta(hours=6)
CLOSED_ELSEWHERE = "closed by someone else, waiting for the rule to say out"
_ONE_DAY = timedelta(days=1)
log = logging.getLogger(__name__)


class MissingClose(Exception):
    """A day has no candle in its last minutes."""


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def daily_closes(core: CoreClient, symbol: str, last_day: date, days: int) -> list[Candle]:
    """Bars of the `days` UTC days up to last_day, ascending, from the last minutes of each day only.

    Every price of a bar is the day's close: momentum reads nothing else, and full days would be 42,000 candles.
    """
    bars = []
    for back in reversed(range(days)):
        opened = _midnight(last_day - back * _ONE_DAY)
        minutes = core.candles(symbol, opened + _ONE_DAY - CLOSE_WINDOW, opened + _ONE_DAY)
        if not minutes:
            raise MissingClose(f"no candle after 23:55 on {opened.date()}")
        close = minutes[-1].close
        bars.append(Candle(opened, close, close, close, close, Decimal(0)))
    return bars


class MomentumRunner:
    """28-day momentum, long only, on paper: one decision per UTC day, stored whether it trades or not (0053)."""

    def __init__(
        self,
        signal_log: SignalLog,
        store: MomentumStore,
        publisher: Publisher,
        core: CoreClient,
        symbol: str,
        size: int,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._log = signal_log
        self._store = store
        self._publisher = publisher
        self._core = core
        self._symbol = symbol
        self._size = size
        self._clock = clock
        self._strategy = Momentum(allow_short=False)
        self._last_error_alert: datetime | None = None

    async def tick(self) -> None:
        """Decide on yesterday, unless that is done or core does not have today's market yet.

        A signal that could not be sent is sent again by the SMA runner's tick, which empties the shared outbox.
        """
        now = self._clock()
        day = now.astimezone(UTC).date() - _ONE_DAY
        previous = self._store.last(self._symbol)
        if previous is not None and previous.day >= day:
            return
        try:
            if not await asyncio.to_thread(self._up_to_date, now):
                return
            position = await asyncio.to_thread(self._core.position_size, VENUE, self._symbol)
            owned = self._owned(previous, position)
            waits = position == 0 and await asyncio.to_thread(self._closed_elsewhere)
            try:
                bars = await asyncio.to_thread(daily_closes, self._core, self._symbol, day, self._strategy.history)
            except MissingClose as error:
                self._skip(day, now, position, owned, str(error))
                return
        except CoreUnavailable as error:
            log.warning("core-service unavailable, momentum waits: %s", error)
            return
        signal = self._decide(bars, day, now, position, owned, waits)
        if signal is not None:
            await publish_if_fresh(self._log, self._publisher, signal, self._clock)

    def _up_to_date(self, now: datetime) -> bool:
        """Core has a candle of today from the last minutes; it fills gaps oldest first, so all before is there."""
        start = max(_midnight(now.astimezone(UTC).date()), now - MAX_SIGNAL_AGE)
        return bool(self._core.candles(self._symbol, start, now))

    def _owned(self, previous: Decision | None, position: int) -> bool:
        """The open long is one momentum bought: never sell a position opened by hand.

        It stays ours while it is open, so a SELL that core or risk refused is tried again.
        """
        if position <= 0 or previous is None:
            return False
        if previous.action == "BUY":
            return self._log.last_live_side(self._strategy.name, self._symbol) == "BUY"
        return previous.owned

    def _closed_elsewhere(self) -> bool:
        """With no position open: momentum held a long since its rule last said "out", so it did not close it itself.

        The stop loss, the kill switch or a person did, and buying it back the same night would undo that.
        """
        decisions = self._store.since_out(self._symbol)
        if any(decision.owned for decision in decisions):
            return True
        buys = [decision.signal_id for decision in decisions if decision.signal_id is not None]
        return any(order.filled_size > 0 for order in self._core.signal_orders(buys).values())

    def _decide(
        self, bars: list[Candle], day: date, now: datetime, position: int, owned: bool, waits: bool
    ) -> SignalRow | None:
        target = self._strategy.target(bars, int(owned))
        side, reason = None, None
        if target == 1 and waits:
            reason = CLOSED_ELSEWHERE
        elif target == 1 and position == 0:
            side = "BUY"
        elif target == 0 and owned:
            side = "SELL"
        if position != 0 and not owned:
            reason = "position is not momentum's"
        signal = None
        if side is not None:
            signal = SignalRow(
                signal_id=uuid4(),
                strategy=self._strategy.name,
                symbol=self._symbol,
                side=side,
                order_type="MARKET",
                size=self._size if side == "BUY" else min(position, self._size),
                generated_at=now,
                candle_time=None,  # the outbox measures age from it, and a day-old candle would expire at once
                paper_only=True,
            )
        decision = Decision(
            symbol=self._symbol,
            day=day,
            decided_at=now,
            close=bars[-1].close,
            close_28d_ago=bars[0].close,
            target=target,
            position=position,
            owned=owned,
            action=side or "NONE",
            signal_id=signal.signal_id if signal else None,
            reason=reason,
        )
        if not self._store.record(decision, signal):
            return None
        log.info("momentum %s %s: target=%s position=%s action=%s", self._symbol, day, target, position, side)
        return signal

    def _skip(self, day: date, now: datetime, position: int, owned: bool, reason: str) -> None:
        decision = Decision(self._symbol, day, now, None, None, None, position, owned, "SKIPPED", None, reason)
        if self._store.record(decision, None):
            log.warning("momentum %s %s skipped: %s", self._symbol, day, reason)
            self._log.alerts.insert(now, MOMENTUM_SKIPPED, WARN, f"momentum {self._symbol} {day} skipped: {reason}")

    async def safe_tick(self) -> None:
        """A failing tick is logged and tried again; one alert per ERROR_ALERT_INTERVAL."""
        try:
            await self.tick()
        except Exception as error:
            log.exception("momentum tick failed")
            now = self._clock()
            if self._last_error_alert is not None and now - self._last_error_alert < ERROR_ALERT_INTERVAL:
                return
            try:
                self._log.alerts.insert(now, MOMENTUM_ERROR, WARN, f"momentum tick failed: {error}"[:500])
                self._last_error_alert = now
            except Exception:
                log.exception("could not store MOMENTUM_ERROR alert")

    async def run(self) -> None:
        """First tick one interval after start, like the SMA runner. Stops on cancel."""
        while True:
            await asyncio.sleep(TICK_SECONDS)
            await self.safe_tick()
