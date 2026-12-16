from uuid import UUID, uuid4, uuid5

from aiokafka import AIOKafkaProducer
from google.protobuf.any_pb2 import Any
from google.protobuf.message import Message
from vajra.common.v1.event_envelope_pb2 import EventEnvelope
from vajra.events.v1.alert_raised_pb2 import AlertRaised, AlertSeverity
from vajra.events.v1.signal_generated_pb2 import SignalGenerated

from signal_service.alerts import AlertRow, UnbuildableAlert
from signal_service.signal_log import SignalRow

TOPIC = "signal.generated"
ALERT_TOPIC = "alert.raised"
ALERT_SOURCE = "signal"
PRODUCER = "signal-service"
ALERT_EVENT_NAMESPACE = UUID("5c1f0a52-3b7e-4d0e-9a41-6f2d8c9b7e13")  # fixed: event_id must survive restarts
REQUEST_TIMEOUT_MS = 10_000  # a blocked send must not eat the 4 min signal age budget (aiokafka has no max_block_ms)


class SignalPublisher:
    """Sends SignalGenerated inside an EventEnvelope. Consumers de-duplicate by signal_id, not event_id."""

    def __init__(self, bootstrap: str) -> None:
        self.bootstrap = bootstrap
        self._producer: AIOKafkaProducer | None = None

    async def _connected_producer(self) -> AIOKafkaProducer:
        """Connect lazily so the service starts with Kafka down; a failed connect is retried on the next publish."""
        if self._producer is None:
            producer = AIOKafkaProducer(
                bootstrap_servers=self.bootstrap, acks="all", request_timeout_ms=REQUEST_TIMEOUT_MS
            )
            try:
                await producer.start()
            except BaseException:
                await producer.stop()  # do not leak a half-started producer
                raise
            self._producer = producer
        return self._producer

    async def stop(self) -> None:
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    async def publish(self, row: SignalRow) -> None:
        event = SignalGenerated(
            signal_id=str(row.signal_id),
            strategy=row.strategy,
            symbol=row.symbol,
            side=row.side,
            order_type=row.order_type,
            size=row.size,
            paper_only=row.paper_only,
        )
        event.generated_at.FromDatetime(row.generated_at)
        await self._send(TOPIC, event, row.symbol)

    async def publish_alert(self, alert: AlertRow) -> None:
        try:
            severity = AlertSeverity.Value(f"ALERT_SEVERITY_{alert.severity}")
        except ValueError as error:
            raise UnbuildableAlert(f"unknown severity {alert.severity!r}") from error
        event = AlertRaised(severity=severity, source=ALERT_SOURCE, code=alert.code, message=alert.message)
        event.occurred_at.FromDatetime(alert.created_at)
        await self._send(
            ALERT_TOPIC, event, alert.code, event_id=str(uuid5(ALERT_EVENT_NAMESPACE, f"signal-alert:{alert.id}"))
        )

    async def _send(self, topic: str, event: Message, key: str, event_id: str | None = None) -> None:
        payload = Any()
        payload.Pack(event)
        envelope = EventEnvelope(
            event_id=event_id or str(uuid4()), event_type=topic, producer=PRODUCER, payload=payload
        )
        producer = await self._connected_producer()
        await producer.send_and_wait(topic, envelope.SerializeToString(), key=key.encode())
