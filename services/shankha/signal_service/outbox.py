import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from signal_service.alerts import AlertRow, UnbuildableAlert
from signal_service.signal_log import SignalLog, SignalRow

MAX_SIGNAL_AGE = timedelta(minutes=4)
UNPUBLISHED_BATCH = 100
ALERT_BATCH = 50
Clock = Callable[[], datetime]
log = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Publisher(Protocol):
    async def publish(self, row: SignalRow) -> None: ...

    async def publish_alert(self, alert: AlertRow) -> None: ...


async def publish_row(signal_log: SignalLog, publisher: Publisher, row: SignalRow) -> None:
    """Publish one stored row; on failure keep it pending for the next tick."""
    try:
        await publisher.publish(row)
    except Exception:
        log.exception("publish failed, will retry next tick: signal_id=%s", row.signal_id)
        return
    signal_log.mark_published(row.signal_id, datetime.now(UTC))


async def publish_if_fresh(
    signal_log: SignalLog, publisher: Publisher, row: SignalRow, clock: Clock = _utc_now
) -> None:
    """Expire the row if older than MAX_SIGNAL_AGE at this very moment, else publish it.

    The clock is read right before the send, because earlier sends in the same tick may have blocked.
    """
    now = clock()
    age = now - (row.candle_time if row.candle_time is not None else row.generated_at)
    if age > MAX_SIGNAL_AGE:
        log.warning(
            "stale outbox signal expired, not published: signal_id=%s strategy=%s side=%s age=%s",
            row.signal_id,
            row.strategy,
            row.side,
            age,
        )
        signal_log.mark_expired(
            row.signal_id,
            now,
            f"stale outbox signal expired: strategy={row.strategy} side={row.side} symbol={row.symbol} age={age}",
        )
        return
    await publish_row(signal_log, publisher, row)


async def republish_pending(signal_log: SignalLog, publisher: Publisher, clock: Clock = _utc_now) -> None:
    """Republish pending outbox rows; rows older than MAX_SIGNAL_AGE are expired, never published."""
    for row in signal_log.unpublished(UNPUBLISHED_BATCH):
        await publish_if_fresh(signal_log, publisher, row, clock)
    await publish_pending_alerts(signal_log, publisher)


async def publish_pending_alerts(signal_log: SignalLog, publisher: Publisher) -> None:
    """Send queued alerts oldest first (alerts never expire).

    An unbuildable row is marked failed and skipped; a failed send stops the pass and stays queued.
    """
    for alert in signal_log.alerts.unpublished(ALERT_BATCH):
        try:
            await publisher.publish_alert(alert)
        except UnbuildableAlert:
            log.exception("alert can never be built, marked failed: alert_id=%s code=%s", alert.id, alert.code)
            signal_log.alerts.mark_failed(alert.id, datetime.now(UTC))
            continue
        except Exception:
            log.warning(
                "alert publish failed, will retry next tick: alert_id=%s code=%s", alert.id, alert.code, exc_info=True
            )
            return
        signal_log.alerts.mark_published(alert.id, datetime.now(UTC))
