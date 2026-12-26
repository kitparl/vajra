import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from vajra_common.core_client import CoreClient, CoreUnavailable
from vajra_strategies import Candle, SmaCross
from vajra_strategies.features import history_needed

from signal_service.alerts import PAPER_FILTER_ERROR, SHADOW_DRIFT, SHADOW_ERROR, WARN
from signal_service.drift import ALERT
from signal_service.outbox import MAX_SIGNAL_AGE, Publisher, publish_if_fresh, republish_pending
from signal_service.paper_filter import PaperDecision, PaperState, evaluate
from signal_service.settings import StrategySettings
from signal_service.shadow_book import ShadowBook
from signal_service.signal_log import SignalLog, SignalRow

CANDLE_LENGTH = timedelta(minutes=1)
EXTRA_CANDLES = 5 + 3  # decision span slack plus the dropped snapshot and sync lag
REFUSED_EXIT_RETRY = timedelta(minutes=5)
# An order that ended without selling anything; FILLED and every state that can still fill are left out.
REFUSED_STATES = frozenset({"RISK_REJECTED", "REJECTED", "CANCELLED", "EXPIRED"})
CANDLE_INDEX = "signal_log_candle_uidx"
MAX_SHADOW_HISTORY = timedelta(days=7)  # how far back shadow catches up after downtime
SHADOW_ALERT_INTERVAL = timedelta(minutes=10)
DRIFT_CHECK_INTERVAL = timedelta(minutes=10)
DRIFT_ALERT_INTERVAL = timedelta(hours=24)
log = logging.getLogger(__name__)


def _closed(candles: Sequence[Candle], now: datetime) -> list[Candle]:
    """Final candles only: core re-fetches only the newest stored candle, so it may be a snapshot even after its
    minute closed; it is never decided on."""
    return [c for c in candles[:-1] if c.open_time + CANDLE_LENGTH <= now]


@dataclass
class _Shadow:
    """One shadow book with its own alert throttle, so one failing model never hides the other's alert."""

    role: str
    book: ShadowBook
    last_alert: datetime | None = None


class SmaCrossRunner:
    """Runs SmaCross on final 1m candles (never the newest stored one); one signal per candle."""

    def __init__(
        self,
        signal_log: SignalLog,
        publisher: Publisher,
        core: CoreClient,
        strategy: SmaCross,
        settings: StrategySettings,
        trading_mode: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        book: ShadowBook | None = None,
        paper: PaperState | None = None,
        challenger: ShadowBook | None = None,
    ) -> None:
        self._log = signal_log
        self._publisher = publisher
        self._core = core
        self._strategy = strategy
        self._settings = settings
        self._venue = trading_mode
        self._clock = clock
        self._book = book
        self._paper = paper if trading_mode == "PAPER" and paper and paper.enabled else None
        self._last_paper_alert: datetime | None = None
        self._shadows = [
            _Shadow(role, b) for role, b in (("shadow", book), ("challenger", challenger)) if b is not None
        ]
        self._last_drift_check: datetime | None = None
        self._last_drift_alert: datetime | None = None

    async def tick(self) -> None:
        now = self._clock()
        await republish_pending(self._log, self._publisher, self._clock)
        symbol = self._settings.sma_symbol
        start = now - (self._strategy.slow + EXTRA_CANDLES) * CANDLE_LENGTH
        try:
            candles = await asyncio.to_thread(self._core.candles, symbol, start, now)
            position = await asyncio.to_thread(self._core.position_size, self._venue, symbol)
        except CoreUnavailable as error:
            log.warning("core-service unavailable, skipping tick: %s", error)
            return
        closed = _closed(candles, now)
        if not closed:
            return
        last = closed[-1]
        if last.open_time < now - MAX_SIGNAL_AGE:
            log.warning("stale candles, newest final candle opened at %s", last.open_time)
            return
        await self._signal_step(closed, position, now)
        for shadow in self._shadows:
            await self._shadow_step(shadow, now, last.open_time)
        self._drift_step(now)

    async def _signal_step(self, closed: Sequence[Candle], position: int, now: datetime) -> None:
        symbol = self._settings.sma_symbol
        last = closed[-1]
        side = self._strategy.decide(closed, position)
        if side is None and await self._missed_exit(closed, position, now):
            log.warning("cross down was missed or its SELL refused, closing the long late: candle=%s", last.open_time)
            side = "SELL"
        if side is None or self._log.has_signal_for_candle(self._strategy.name, symbol, last.open_time):
            return
        row = SignalRow(
            signal_id=uuid4(),
            strategy=self._strategy.name,
            symbol=symbol,
            side=side,
            order_type="MARKET",
            size=self._settings.sma_size,
            generated_at=now,
            candle_time=last.open_time,
            paper_only=self._paper is not None,
        )
        if self._paper is not None and side == "BUY":
            try:
                if not await self._paper_entry(row, last.open_time, now, self._paper):
                    return
            except Exception:
                log.exception("paper audit failed, skipping BUY")
                self._paper_warning(now, "paper audit failed")
                return
            await publish_if_fresh(self._log, self._publisher, row, self._clock)
            return
        try:
            self._log.insert(row)
        except IntegrityError as error:
            if getattr(getattr(error.orig, "diag", None), "constraint_name", None) != CANDLE_INDEX:
                raise
            log.info("signal for candle %s already exists, not publishing again", last.open_time)
            return
        await publish_if_fresh(self._log, self._publisher, row, self._clock)

    async def _missed_exit(self, closed: Sequence[Candle], position: int, now: datetime) -> bool:
        """A long this strategy opened is still open although the trend is already down.

        `decide` sells only on the candle of the cross, which is never seen after sleep, a restart or a skipped
        candle. The last signal must be the BUY, or a SELL that core or risk refused: then a SELL that is still
        filling is not repeated, and a long opened by hand is not touched. A missed BUY is never sent late.
        """
        if position <= 0 or not self._strategy.trend_down(closed):
            return False
        last = self._log.last_live(self._strategy.name, self._settings.sma_symbol)
        if last is None:
            return False
        return last.side == "BUY" or await self._refused(last, now)

    async def _refused(self, sell: SignalRow, now: datetime) -> bool:
        """The SELL's order ended without selling anything. Asked, and so tried again, only after REFUSED_EXIT_RETRY:
        while risk-service is down or halted every try is refused too. Not known counts as not refused."""
        if now - sell.generated_at < REFUSED_EXIT_RETRY:
            return False
        try:
            orders = await asyncio.to_thread(self._core.signal_orders, [sell.signal_id])
        except Exception:
            log.exception("could not read the order of SELL %s, not sending it again yet", sell.signal_id)
            return False
        order = orders.get(sell.signal_id)
        return order is not None and order.state in REFUSED_STATES and order.filled_size == 0

    async def _paper_entry(self, row: SignalRow, candle: datetime, now: datetime, state: PaperState) -> bool:
        if self._log.paper.exists(row.strategy, row.symbol, candle):
            return False
        if state.model is None:
            decision = PaperDecision("error", state.reason or "paper model unavailable")
        else:
            start = now - (history_needed(self._strategy.slow) + EXTRA_CANDLES) * CANDLE_LENGTH
            try:
                candles = await asyncio.to_thread(self._core.candles, row.symbol, start, now)
                closed = [c for c in _closed(candles, now) if c.open_time <= candle]
                if not closed or closed[-1].open_time != candle:
                    decision = PaperDecision("error", "decision candle missing from feature history")
                else:
                    decision = evaluate(state.model, self._strategy, closed)
            except Exception as error:
                log.exception("paper feature read failed")
                decision = PaperDecision("error", f"feature read failed: {type(error).__name__}")
        if not self._log.paper.record(row, state, decision):
            return False
        if decision.reason:
            self._paper_warning(now, decision.reason)
        return decision.verdict == "allow"

    def _paper_warning(self, now: datetime, reason: str) -> None:
        if self._last_paper_alert and now - self._last_paper_alert < timedelta(minutes=10):
            return
        try:
            self._log.alerts.insert(now, PAPER_FILTER_ERROR, WARN, f"paper BUY skipped: {reason}"[:500])
            self._last_paper_alert = now
        except Exception:
            log.exception("could not store PAPER_FILTER_ERROR alert")

    def _shadow_start(self, book: ShadowBook, now: datetime) -> datetime:
        """Feature history, and after downtime every candle the book has not checked yet (max MAX_SHADOW_HISTORY)."""
        start = now - (history_needed(self._strategy.slow) + EXTRA_CANDLES) * CANDLE_LENGTH
        resume = book.history_start()
        if resume is None:
            return start
        return max(min(start, resume - EXTRA_CANDLES * CANDLE_LENGTH), now - MAX_SHADOW_HISTORY)

    async def _shadow_step(self, shadow: _Shadow, now: datetime, decided_on: datetime) -> None:
        """Runs after the signal step with its own candle call, so shadow never changes or blocks the real fetch.

        Candles newer than the one the signal step decided on are dropped: core may have synced one more in between,
        and shadow must decide on the same candle as the real runner or that cross is never recorded.
        """
        try:
            start = self._shadow_start(shadow.book, now)
            candles = await asyncio.to_thread(self._core.candles, self._settings.sma_symbol, start, now)
            closed = [c for c in _closed(candles, now) if c.open_time <= decided_on]
            if closed:
                shadow.book.step(closed, self._buy_signal_id)
        except Exception as error:
            self._shadow_failed(shadow, now, error)

    def _drift_step(self, now: datetime) -> None:
        """Monitoring only: at most one check per DRIFT_CHECK_INTERVAL, one SHADOW_DRIFT alert per DRIFT_ALERT_INTERVAL.

        A failure is logged and never reaches the runner; the result never changes a signal.
        """
        if self._book is None:
            return
        if self._last_drift_check is not None and now - self._last_drift_check < DRIFT_CHECK_INTERVAL:
            return
        self._last_drift_check = now
        try:
            report = self._book.drift()
            if report.status != ALERT:
                return
            if self._last_drift_alert is not None and now - self._last_drift_alert < DRIFT_ALERT_INTERVAL:
                return
            drifted = ", ".join(f.name for f in report.features if f.status == ALERT)
            self._log.alerts.insert(now, SHADOW_DRIFT, WARN, f"shadow drift: {drifted}"[:500])
            self._last_drift_alert = now
        except Exception:
            log.exception("drift check failed, trading continues")

    def _buy_signal_id(self, candle_time: datetime) -> UUID | None:
        return self._log.signal_id_for_candle(self._strategy.name, self._settings.sma_symbol, "BUY", candle_time)

    def _shadow_failed(self, shadow: _Shadow, now: datetime, error: Exception) -> None:
        """Log every failure; raise SHADOW_ERROR at most once per SHADOW_ALERT_INTERVAL."""
        log.error("%s step failed, trading continues: %s", shadow.role, error, exc_info=error)
        if shadow.last_alert is not None and now - shadow.last_alert < SHADOW_ALERT_INTERVAL:
            return
        try:
            self._log.alerts.insert(now, SHADOW_ERROR, WARN, f"{shadow.role} step failed: {error}"[:500])
        except Exception:
            log.exception("could not store SHADOW_ERROR alert")
            return
        shadow.last_alert = now

    async def run(self) -> None:
        """First tick one interval after start, so restarts do not burst. Stops on cancel."""
        while True:
            await asyncio.sleep(self._settings.sma_interval_seconds)
            try:
                await self.tick()
            except Exception:
                log.exception("sma_cross tick failed")
