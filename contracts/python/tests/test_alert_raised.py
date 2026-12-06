from google.protobuf.any_pb2 import Any
from google.protobuf.timestamp_pb2 import Timestamp
from vajra.common.v1.event_envelope_pb2 import EventEnvelope
from vajra.events.v1.alert_raised_pb2 import ALERT_SEVERITY_WARN, AlertRaised


def test_alert_raised_round_trips_in_envelope() -> None:
    alert = AlertRaised(
        severity=ALERT_SEVERITY_WARN,
        source="signal",
        code="SIGNAL_EXPIRED",
        message="signal 1 expired before it could be published",
        occurred_at=Timestamp(seconds=1_700_000_000),
    )
    payload = Any()
    payload.Pack(alert)
    envelope = EventEnvelope(event_type="alert.raised", payload=payload)

    parsed = EventEnvelope.FromString(envelope.SerializeToString())

    assert parsed.payload.Is(AlertRaised.DESCRIPTOR)
    unpacked = AlertRaised()
    assert parsed.payload.Unpack(unpacked)
    assert unpacked == alert
    assert unpacked.severity == ALERT_SEVERITY_WARN
