import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from google.protobuf.any_pb2 import Any
from signal_service.alerts import AlertRow, UnbuildableAlert
from signal_service.outbox import ALERT_BATCH, republish_pending
from signal_service.publisher import ALERT_TOPIC, SignalPublisher
from signal_service.signal_log import SignalLog, SignalRow
from sqlalchemy import Engine, text
from vajra.common.v1.event_envelope_pb2 import EventEnvelope
from vajra.events.v1.alert_raised_pb2 import ALERT_SEVERITY_WARN, AlertRaised
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings

SERVICE_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, 12, 10, tzinfo=UTC)


class FakePublisher:
    def __init__(self, alert_failures: int = 0) -> None:
        self.alert_failures = alert_failures
        self.alerts: list[AlertRow] = []
        self.attempted: list[str] = []

    async def publish(self, row: SignalRow) -> None:
        pass

    async def publish_alert(self, alert: AlertRow) -> None:
        self.attempted.append(alert.message)
        if alert.message == "poison":
            raise UnbuildableAlert("bad severity")
        if self.alert_failures > 0:
            self.alert_failures -= 1
            raise RuntimeError("broker down")
        self.alerts.append(alert)


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bytes, bytes]] = []

    async def send_and_wait(self, topic: str, value: bytes, key: bytes) -> None:
        self.sent.append((topic, value, key))


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from signal.signal_log"))
        conn.execute(text("delete from signal.alert_outbox"))
    yield eng
    eng.dispose()


def _stale_row(log: SignalLog) -> SignalRow:
    row = SignalRow(
        uuid.uuid4(), "sma_cross", "BTCUSD", "BUY", "MARKET", 1, NOW - timedelta(minutes=5), NOW - timedelta(minutes=5)
    )
    log.insert(row)
    return row


def _alerts(engine: Engine) -> list[tuple[str, str, str, bool]]:
    sql = text("select code, severity, message, published_at is not null from signal.alert_outbox order by id")
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sql)]  # type: ignore[misc]


def test_expiry_writes_alert_row(engine: Engine) -> None:
    log = SignalLog(engine)
    _stale_row(log)

    asyncio.run(republish_pending(log, FakePublisher(), lambda: NOW))

    with engine.connect() as conn:
        assert conn.execute(text("select expired_at is not null from signal.signal_log")).scalar()
    (code, severity, message, _) = _alerts(engine)[0]
    assert (code, severity) == ("SIGNAL_EXPIRED", "WARN")
    assert message == "stale outbox signal expired: strategy=sma_cross side=BUY symbol=BTCUSD age=0:05:00"


def test_expiry_and_alert_share_one_transaction(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    log = SignalLog(engine)
    row = _stale_row(log)

    def boom(*_: object) -> None:
        raise RuntimeError("insert failed")

    monkeypatch.setattr("signal_service.signal_log.insert_alert", boom)
    with pytest.raises(RuntimeError):
        log.mark_expired(row.signal_id, NOW, "m")

    assert len(log.unpublished(10)) == 1  # expiry rolled back with the alert
    assert _alerts(engine) == []


def test_alert_outbox_republished_after_kafka_back(engine: Engine) -> None:
    log = SignalLog(engine)
    _stale_row(log)
    publisher = FakePublisher(alert_failures=1)

    asyncio.run(republish_pending(log, publisher, lambda: NOW))
    assert [a[3] for a in _alerts(engine)] == [False]  # send failed: stays queued, nothing raised

    asyncio.run(republish_pending(log, publisher, lambda: NOW))
    assert [a[3] for a in _alerts(engine)] == [True]
    assert [a.code for a in publisher.alerts] == ["SIGNAL_EXPIRED"]


def _insert_alert(engine: Engine, at: datetime, message: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into signal.alert_outbox (created_at, code, severity, message) "
                "values (:t, 'SIGNAL_EXPIRED', 'WARN', :m)"
            ),
            {"t": at, "m": message},
        )


def _failed(engine: Engine) -> list[tuple[str, bool]]:
    with engine.connect() as conn:
        return [
            tuple(r)  # type: ignore[misc]
            for r in conn.execute(text("select message, failed_at is not null from signal.alert_outbox order by id"))
        ]


def test_poison_row_skipped_and_later_rows_published(engine: Engine, caplog: pytest.LogCaptureFixture) -> None:
    log = SignalLog(engine)
    _insert_alert(engine, NOW - timedelta(minutes=3), "poison")
    _insert_alert(engine, NOW - timedelta(minutes=2), "good")
    publisher = FakePublisher()

    asyncio.run(republish_pending(log, publisher, lambda: NOW))
    asyncio.run(republish_pending(log, publisher, lambda: NOW))

    assert [a.message for a in publisher.alerts] == ["good"]
    assert publisher.attempted == ["poison", "good"]  # poison never retried
    assert _failed(engine) == [("poison", True), ("good", False)]
    assert any(r.levelname == "ERROR" and "SIGNAL_EXPIRED" in r.getMessage() for r in caplog.records)


def test_kafka_failure_stops_pass_and_keeps_row(engine: Engine) -> None:
    log = SignalLog(engine)
    _insert_alert(engine, NOW - timedelta(minutes=3), "first")
    _insert_alert(engine, NOW - timedelta(minutes=2), "second")
    publisher = FakePublisher(alert_failures=1)

    asyncio.run(republish_pending(log, publisher, lambda: NOW))

    assert publisher.attempted == ["first"]  # pass stopped
    assert _failed(engine) == [("first", False), ("second", False)]
    assert [a[3] for a in _alerts(engine)] == [False, False]


def test_unknown_severity_is_unbuildable() -> None:
    publisher = SignalPublisher("unused")
    producer = FakeProducer()
    publisher._producer = producer  # type: ignore[assignment]

    with pytest.raises(UnbuildableAlert):
        asyncio.run(publisher.publish_alert(AlertRow(1, NOW, "SIGNAL_EXPIRED", "BOGUS", "x")))
    assert producer.sent == []


def test_alerts_drained_oldest_first_at_most_batch_per_pass(engine: Engine) -> None:
    log = SignalLog(engine)
    with engine.begin() as conn:
        for i in range(ALERT_BATCH + 5):
            conn.execute(
                text(
                    "insert into signal.alert_outbox (created_at, code, severity, message) "
                    "values (:t, 'SIGNAL_EXPIRED', 'WARN', :m)"
                ),
                {"t": NOW - timedelta(minutes=ALERT_BATCH + 5 - i), "m": f"m{i}"},
            )
    publisher = FakePublisher()

    asyncio.run(republish_pending(log, publisher, lambda: NOW))

    assert [a.message for a in publisher.alerts] == [f"m{i}" for i in range(ALERT_BATCH)]


def test_old_alerts_are_never_expired(engine: Engine) -> None:
    log = SignalLog(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "insert into signal.alert_outbox (created_at, code, severity, message) "
                "values (:t, 'SIGNAL_EXPIRED', 'WARN', 'old')"
            ),
            {"t": NOW - timedelta(days=3)},
        )
    publisher = FakePublisher()

    asyncio.run(republish_pending(log, publisher, lambda: NOW))

    assert [a.message for a in publisher.alerts] == ["old"]


def test_alert_envelope_shape() -> None:
    publisher = SignalPublisher("unused")
    producer = FakeProducer()
    publisher._producer = producer  # type: ignore[assignment]
    created = datetime(2026, 1, 1, 12, 5, tzinfo=UTC)

    asyncio.run(publisher.publish_alert(AlertRow(7, created, "SIGNAL_EXPIRED", "WARN", "stale")))

    ((topic, value, key),) = producer.sent
    envelope = EventEnvelope.FromString(value)
    event = AlertRaised()
    assert isinstance(envelope.payload, Any)
    assert envelope.payload.Unpack(event)
    assert (topic, key) == (ALERT_TOPIC, b"SIGNAL_EXPIRED")
    assert (envelope.event_type, envelope.producer) == ("alert.raised", "signal-service")
    assert envelope.event_id
    assert (event.severity, event.source, event.code, event.message) == (
        ALERT_SEVERITY_WARN,
        "signal",
        "SIGNAL_EXPIRED",
        "stale",
    )
    assert event.occurred_at.ToDatetime(tzinfo=UTC) == created


def test_alert_event_id_stable_across_resends() -> None:
    publisher = SignalPublisher("unused")
    producer = FakeProducer()
    publisher._producer = producer  # type: ignore[assignment]

    asyncio.run(publisher.publish_alert(AlertRow(5, NOW, "SIGNAL_EXPIRED", "WARN", "x")))
    asyncio.run(publisher.publish_alert(AlertRow(5, NOW, "SIGNAL_EXPIRED", "WARN", "x")))
    asyncio.run(publisher.publish_alert(AlertRow(6, NOW, "SIGNAL_EXPIRED", "WARN", "x")))

    ids = []
    for _topic, value, _key in producer.sent:
        envelope = EventEnvelope()
        envelope.ParseFromString(value)
        ids.append(envelope.event_id)
    assert ids[0] == ids[1]
    assert ids[0] != ids[2]
