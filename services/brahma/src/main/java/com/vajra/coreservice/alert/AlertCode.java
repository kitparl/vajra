package com.vajra.coreservice.alert;

import com.vajra.contracts.events.v1.AlertSeverity;

/** Alert codes raised by core-service, each with its fixed severity. The code is the Kafka key of {@code alert.raised}. */
public enum AlertCode {
    RECONCILE_MISMATCH(AlertSeverity.ALERT_SEVERITY_WARN),
    ORDER_STUCK_UNKNOWN(AlertSeverity.ALERT_SEVERITY_CRITICAL),
    STALE_SIGNAL(AlertSeverity.ALERT_SEVERITY_WARN),
    RISK_CHECK_FAILED(AlertSeverity.ALERT_SEVERITY_WARN),
    VENUE_AUTH_FAILED(AlertSeverity.ALERT_SEVERITY_CRITICAL),
    STOP_LOSS(AlertSeverity.ALERT_SEVERITY_CRITICAL),
    STOP_LOSS_NOT_CLOSED(AlertSeverity.ALERT_SEVERITY_CRITICAL);

    private final AlertSeverity severity;

    AlertCode(AlertSeverity severity) {
        this.severity = severity;
    }

    public AlertSeverity severity() {
        return severity;
    }
}
