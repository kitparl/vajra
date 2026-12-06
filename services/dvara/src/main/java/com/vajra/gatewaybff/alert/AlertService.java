package com.vajra.gatewaybff.alert;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/**
 * The one way an alert enters the gateway: store it, then tell every {@link AlertListener} (the websocket push, and
 * later Telegram). Listeners run after the insert, so an alert is never lost to a listener failure.
 */
@Service
public class AlertService {

    private static final Logger log = LoggerFactory.getLogger(AlertService.class);

    private final AlertRepository repository;
    private final List<AlertListener> listeners;

    AlertService(AlertRepository repository, List<AlertListener> listeners) {
        this.repository = repository;
        this.listeners = listeners;
    }

    public Alert raise(Severity severity, String source, String code, String message, Instant occurredAt) {
        return raise(severity, source, code, message, occurredAt, null).orElseThrow();
    }

    /** Empty (and no listener called) when an alert with this {@code sourceEventId} was already stored. */
    Optional<Alert> raise(Severity severity, String source, String code, String message, Instant occurredAt,
            String sourceEventId) {
        Optional<Alert> stored = repository.insert(severity, source, code, message, occurredAt, sourceEventId);
        if (stored.isEmpty()) {
            return stored;
        }
        Alert alert = stored.get();
        trimQuietly();
        for (AlertListener listener : listeners) {
            try {
                listener.onAlert(alert);
            } catch (RuntimeException e) {
                log.warn("Alert listener {} failed for {}: {}", listener.getClass().getSimpleName(), alert.code(),
                        e.getClass().getSimpleName());
            }
        }
        return stored;
    }

    /** Empty only before the risk watcher has ever raised anything (first deploy): then history is not alerted. */
    Optional<Instant> newestRiskAlertAt() {
        return repository.newestRiskAlertAt();
    }

    /** Retention is housekeeping: its failure must never block or undo an alert. */
    private void trimQuietly() {
        try {
            repository.trim();
        } catch (RuntimeException e) {
            log.warn("Alert retention failed: {}", e.getClass().getSimpleName());
        }
    }
}
