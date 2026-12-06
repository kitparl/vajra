package com.vajra.coreservice.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import com.vajra.coreservice.audit.AuditWriter;
import com.vajra.coreservice.testsupport.MutableClock;
import java.time.Duration;
import java.time.Instant;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

class AlertPublisherTest {

    private static final Duration FIVE_MINUTES = Duration.ofMinutes(5);

    private final AuditWriter audit = mock(AuditWriter.class);
    private final MutableClock clock = new MutableClock(Instant.parse("2026-12-05T10:00:00Z"));
    private final AlertPublisher publisher = new AlertPublisher(audit,
            new TransactionTemplate(mock(PlatformTransactionManager.class)), clock);

    @Test
    void raiseWritesEnvelopePayloadKeyedByCode() {
        publisher.raise(AlertCode.ORDER_STUCK_UNKNOWN, "order 1 is UNKNOWN");

        ArgumentCaptor<AlertRaised> payload = ArgumentCaptor.forClass(AlertRaised.class);
        verify(audit).record(eq("alert.raised"), eq("ORDER_STUCK_UNKNOWN"), payload.capture());
        assertThat(payload.getValue().getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_CRITICAL);
        assertThat(payload.getValue().getSource()).isEqualTo("core");
        assertThat(payload.getValue().getCode()).isEqualTo("ORDER_STUCK_UNKNOWN");
        assertThat(payload.getValue().getMessage()).isEqualTo("order 1 is UNKNOWN");
        assertThat(payload.getValue().getOccurredAt().getSeconds()).isEqualTo(clock.instant().getEpochSecond());
    }

    @Test
    void throttledAlertIsRaisedOncePerWindowPerKey() {
        assertThat(publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "m", FIVE_MINUTES)).isTrue();
        clock.advance(Duration.ofMinutes(4));
        assertThat(publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "m", FIVE_MINUTES)).isFalse();
        assertThat(publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "OTHER_VENUE", "m", FIVE_MINUTES)).isTrue();
        clock.advance(Duration.ofMinutes(2));
        assertThat(publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "m", FIVE_MINUTES)).isTrue();

        verify(audit, times(3)).record(eq("alert.raised"), eq("VENUE_AUTH_FAILED"), any(AlertRaised.class));
    }

    @Test
    void failedWriteDoesNotConsumeTheThrottleWindow() {
        doThrow(new IllegalStateException("db down")).when(audit).record(any(), any(), any());

        try {
            publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "m", FIVE_MINUTES);
        } catch (IllegalStateException expected) {
            // the caller decides what to do with a failed write
        }
        org.mockito.Mockito.reset(audit);

        assertThat(publisher.raiseThrottled(AlertCode.VENUE_AUTH_FAILED, "DELTA_TESTNET", "m", FIVE_MINUTES)).isTrue();
    }
}
