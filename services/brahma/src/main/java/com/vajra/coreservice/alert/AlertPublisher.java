package com.vajra.coreservice.alert;

import com.google.protobuf.Timestamp;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.coreservice.audit.AuditWriter;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Raises {@code alert.raised} events through the audit outbox (topic = event type, key = alert code), so an alert is
 * relayed to Kafka by the same {@code OutboxPublisher} as every other event.
 */
@Component
public class AlertPublisher {

    public static final String EVENT_TYPE = "alert.raised";
    private static final String SOURCE = "core";

    private final AuditWriter audit;
    private final TransactionTemplate tx;
    private final Clock clock;
    /** Last raise time per code and throttle key; one entry per venue or message, so it stays tiny. */
    private final Map<String, Instant> lastRaised = new HashMap<>();

    public AlertPublisher(AuditWriter audit, TransactionTemplate tx, Clock clock) {
        this.audit = audit;
        this.tx = tx;
        this.clock = clock;
    }

    /** Writes the alert inside the caller's transaction, so it commits or rolls back together with the cause. */
    public void raise(AlertCode code, String message) {
        Instant now = clock.instant();
        AlertRaised alert = AlertRaised.newBuilder()
                .setSeverity(code.severity())
                .setSource(SOURCE)
                .setCode(code.name())
                .setMessage(message)
                .setOccurredAt(Timestamp.newBuilder().setSeconds(now.getEpochSecond()).setNanos(now.getNano()))
                .build();
        audit.record(EVENT_TYPE, code.name(), alert);
    }

    /**
     * For causes that have no transaction of their own (a venue auth failure): raises at most one alert per
     * {@code window} for the same code and throttle key, in its own small transaction. Returns false when suppressed.
     * A failed write does not use up the window.
     */
    public boolean raiseThrottled(AlertCode code, String throttleKey, String message, Duration window) {
        String key = code.name() + ":" + throttleKey;
        Instant now = clock.instant();
        synchronized (lastRaised) {
            Instant last = lastRaised.get(key);
            if (last != null && now.isBefore(last.plus(window))) {
                return false;
            }
            lastRaised.put(key, now);
        }
        try {
            tx.executeWithoutResult(status -> raise(code, message));
        } catch (RuntimeException e) {
            synchronized (lastRaised) {
                lastRaised.remove(key);
            }
            throw e;
        }
        return true;
    }
}
