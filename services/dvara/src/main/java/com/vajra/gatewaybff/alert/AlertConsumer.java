package com.vajra.gatewaybff.alert;

import com.google.protobuf.InvalidProtocolBufferException;
import com.vajra.contracts.common.v1.EventEnvelope;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import java.time.Clock;
import java.time.Instant;
import java.util.concurrent.atomic.AtomicBoolean;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

/**
 * Stores every {@code alert.raised} event. Only a record that cannot be decoded is skipped; a storage failure
 * propagates so the container's error handler retries it (the offset is not committed). The group starts at the
 * earliest offset when it has none, so alerts published before the first assignment are not lost; the envelope
 * event id makes redelivery harmless.
 */
@Component
class AlertConsumer {

    private static final Logger log = LoggerFactory.getLogger(AlertConsumer.class);

    /** 0001-01-01 and 9999-12-31, the range protobuf itself defines for a Timestamp. */
    private static final long MIN_SECONDS = -62_135_596_800L;
    private static final long MAX_SECONDS = 253_402_300_799L;

    private final AlertService alerts;
    private final Clock clock;
    private final AtomicBoolean unknownSeverityLogged = new AtomicBoolean();

    AlertConsumer(AlertService alerts, Clock clock) {
        this.alerts = alerts;
        this.clock = clock;
    }

    @KafkaListener(topics = "alert.raised", containerFactory = AlertKafkaConfig.CONTAINER_FACTORY,
            properties = "auto.offset.reset=earliest")
    void onMessage(ConsumerRecord<String, byte[]> record) {
        EventEnvelope envelope;
        AlertRaised alert;
        Instant occurredAt;
        try {
            envelope = EventEnvelope.parseFrom(record.value());
            alert = envelope.getPayload().unpack(AlertRaised.class);
            occurredAt = occurredAt(alert);
        } catch (InvalidProtocolBufferException | RuntimeException e) {
            log.warn("Skipping undecodable alert record at offset {}: {}", record.offset(), e.getClass().getSimpleName());
            return;
        }
        String eventId = envelope.getEventId().isEmpty() ? null : envelope.getEventId();
        alerts.raise(severity(alert.getSeverity()), clean(alert.getSource()), clean(alert.getCode()),
                clean(alert.getMessage()), occurredAt, eventId);
    }

    /** Protobuf allows timestamps Postgres cannot store; those are treated as malformed. */
    private Instant occurredAt(AlertRaised alert) {
        if (!alert.hasOccurredAt()) {
            return clock.instant();
        }
        long seconds = alert.getOccurredAt().getSeconds();
        if (seconds < MIN_SECONDS || seconds > MAX_SECONDS) {
            throw new IllegalArgumentException("occurred_at out of range");
        }
        return Instant.ofEpochSecond(seconds, alert.getOccurredAt().getNanos());
    }

    /** Postgres text cannot hold NUL; drop it and keep the rest. */
    private static String clean(String text) {
        return text.replace("\u0000", "");
    }

    private Severity severity(AlertSeverity severity) {
        return switch (severity) {
            case ALERT_SEVERITY_INFO -> Severity.INFO;
            case ALERT_SEVERITY_WARN -> Severity.WARN;
            case ALERT_SEVERITY_CRITICAL -> Severity.CRITICAL;
            default -> {
                if (unknownSeverityLogged.compareAndSet(false, true)) {
                    log.warn("Alert with unknown severity {} treated as WARN", severity);
                }
                yield Severity.WARN;
            }
        };
    }
}
