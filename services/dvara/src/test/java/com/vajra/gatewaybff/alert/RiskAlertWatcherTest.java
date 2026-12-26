package com.vajra.gatewaybff.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import com.vajra.gatewaybff.upstream.RiskClient;
import com.vajra.gatewaybff.upstream.UpstreamUnavailableException;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.Optional;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class RiskAlertWatcherTest {

    private static final Instant AT = Instant.parse("2026-12-05T10:00:00Z");

    private final JsonMapper mapper = JsonMapper.builder().build();
    private final RiskClient risk = mock(RiskClient.class);
    private final AlertService alerts = mock(AlertService.class);
    private final MutableClock clock = new MutableClock();
    private final RiskAlertWatcher watcher = new RiskAlertWatcher(risk, alerts, clock, Duration.ofSeconds(5));
    private final ListAppender<ILoggingEvent> logs = new ListAppender<>();
    private final Logger logger = (Logger) LoggerFactory.getLogger(RiskAlertWatcher.class);

    @BeforeEach
    void attach() throws Exception {
        logs.start();
        logger.addAppender(logs);
        when(risk.rejections(anyString())).thenReturn(json("[]"));
    }

    @AfterEach
    void detach() {
        logger.detachAppender(logs);
    }

    @Test
    void killEventRaisesCriticalOnce() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")), kill(json(
                "[{\"id\":7,\"action\":\"KILL\",\"reason\":\"manual\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        watcher.poll();

        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Trading halted: manual", AT,
                "risk-ks:7");
    }

    @Test
    void resumeRaisesWarn() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")), kill(json(
                "[{\"id\":8,\"action\":\"RESUME\",\"reason\":\"all clear\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        watcher.poll();

        watcher.poll();

        verify(alerts).raise(Severity.WARN, "risk", "KILL_SWITCH_RESUME", "Trading resumed: all clear", AT,
                "risk-ks:8");
    }

    @Test
    void flattenOnlyAlertsWhenNotConfirmed() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")), kill(json(
                "[{\"id\":10,\"action\":\"FLATTEN\",\"reason\":\"manual\",\"flattened\":true,\"at\":\"2026-12-05T10:00:00Z\"},"
                        + "{\"id\":9,\"action\":\"FLATTEN\",\"reason\":\"manual\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        watcher.poll();

        watcher.poll();

        verify(alerts, times(1)).raise(any(), anyString(), anyString(), anyString(), any(), any());
        verify(alerts).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Flatten NOT confirmed: manual", AT,
                "risk-ks:9");
    }

    @Test
    void unknownDailyPnlRaisesWarnOnce() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")), kill(json(
                "[{\"id\":11,\"action\":\"DAILY_PNL_UNKNOWN\",\"reason\":\"core-service does not answer\","
                        + "\"flattened\":null,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        watcher.poll();

        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(any(), anyString(), anyString(), anyString(), any(), any());
        verify(alerts).raise(Severity.WARN, "risk", "DAILY_PNL_UNKNOWN",
                "Daily P&L unknown: core-service does not answer", AT, "risk-ks:11");
    }

    @Test
    void newRejectionRaisesLimitBreach() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")));
        when(risk.rejections("50")).thenReturn(
                json("[" + rejection("d-1", "2026-12-05T09:59:00Z", "MAX_ORDER_SIZE") + "]"),
                json("[" + rejection("d-2", "2026-12-05T10:00:00Z", "MAX_POSITION") + ","
                        + rejection("d-1", "2026-12-05T09:59:00Z", "MAX_ORDER_SIZE") + "]"));
        watcher.poll();

        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(any(), anyString(), anyString(), anyString(), any(), any());
        verify(alerts).raise(Severity.WARN, "risk", "LIMIT_BREACH", "MAX_POSITION: BUY 5 BTCUSD (DELTA_TESTNET)", AT,
                "risk-rej:d-2");
    }

    @Test
    void sameTimestampNewRejectionRaised() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json("[]")));
        when(risk.rejections("50")).thenReturn(
                json("[" + rejection("d-1", "2026-12-05T10:00:00Z", "MAX_ORDER_SIZE") + "]"),
                json("[" + rejection("d-1", "2026-12-05T10:00:00Z", "MAX_ORDER_SIZE") + ","
                        + rejection("d-2", "2026-12-05T10:00:00Z", "MAX_POSITION") + "]"));
        watcher.poll();

        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(any(), anyString(), anyString(), anyString(), any(), any());
        verify(alerts).raise(Severity.WARN, "risk", "LIMIT_BREACH", "MAX_POSITION: BUY 5 BTCUSD (DELTA_TESTNET)", AT,
                "risk-rej:d-2");
    }

    @Test
    void startupRaisesNothingForHistory() throws Exception {
        when(risk.killSwitch()).thenReturn(kill(json(
                "[{\"id\":3,\"action\":\"KILL\",\"reason\":\"old\",\"flattened\":true,\"at\":\"2026-12-01T10:00:00Z\"}]")));
        when(risk.rejections("50")).thenReturn(json("[" + rejection("d-0", "2026-12-01T10:00:00Z", "OLD") + "]"));

        watcher.poll();
        watcher.poll();

        verify(alerts, never()).raise(any(), anyString(), anyString(), anyString(), any(), any());
    }

    @Test
    void riskDownAtStartupPrimesOnFirstSuccessfulPoll() throws Exception {
        when(risk.killSwitch())
                .thenThrow(new UpstreamUnavailableException("risk", new RuntimeException()))
                .thenReturn(kill(json(
                        "[{\"id\":3,\"action\":\"KILL\",\"reason\":\"old\",\"flattened\":true,\"at\":\"2026-12-01T10:00:00Z\"}]")));

        watcher.poll();
        watcher.poll();

        verify(alerts, never()).raise(any(), anyString(), anyString(), anyString(), any(), any());
    }

    @Test
    void riskDownLogsAtMostOncePerMinute() {
        when(risk.killSwitch()).thenThrow(new UpstreamUnavailableException("risk", new RuntimeException()));
        when(risk.rejections(anyString())).thenThrow(new UpstreamUnavailableException("risk", new RuntimeException()));

        for (int i = 0; i < 5; i++) {
            watcher.poll();
        }
        assertThat(warnings()).isEqualTo(1);

        clock.advance(Duration.ofSeconds(61));
        watcher.poll();
        assertThat(warnings()).isEqualTo(2);
    }

    @Test
    void restartStillRaisesEventsDuringDowntime() throws Exception {
        when(alerts.newestRiskAlertAt()).thenReturn(Optional.of(AT));
        when(risk.killSwitch()).thenReturn(kill(json(
                "[{\"id\":7,\"action\":\"KILL\",\"reason\":\"down\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        when(risk.rejections("50")).thenReturn(
                json("[" + rejection("d-9", "2026-12-05T10:00:00Z", "MAX_POSITION") + "]"));

        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Trading halted: down", AT,
                "risk-ks:7");
        verify(alerts, times(1)).raise(Severity.WARN, "risk", "LIMIT_BREACH",
                "MAX_POSITION: BUY 5 BTCUSD (DELTA_TESTNET)", AT, "risk-rej:d-9");
    }

    @Test
    void restartDoesNotRepageEventsOlderThanNewestStored() throws Exception {
        when(alerts.newestRiskAlertAt()).thenReturn(Optional.of(AT));
        when(risk.killSwitch()).thenReturn(kill(json(
                "[{\"id\":8,\"action\":\"KILL\",\"reason\":\"new\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"},"
                        + "{\"id\":7,\"action\":\"KILL\",\"reason\":\"pruned\",\"flattened\":false,\"at\":\"2026-12-01T10:00:00Z\"}]")));
        when(risk.rejections("50")).thenReturn(json("[" + rejection("d-2", "2026-12-05T10:00:00Z", "MAX_POSITION")
                + "," + rejection("d-1", "2026-12-01T10:00:00Z", "OLD") + "]"));

        watcher.poll();
        watcher.poll();

        verify(alerts, never()).raise(any(), anyString(), anyString(), eq("Trading halted: pruned"), any(),
                eq("risk-ks:7"));
        verify(alerts, never()).raise(any(), anyString(), anyString(), anyString(), any(), eq("risk-rej:d-1"));
        verify(alerts, times(1)).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Trading halted: new", AT,
                "risk-ks:8");
        verify(alerts, times(1)).raise(any(), anyString(), anyString(), anyString(), any(), eq("risk-rej:d-2"));
    }

    @Test
    void firstDeployStillRaisesNothingForHistory() throws Exception {
        when(alerts.newestRiskAlertAt()).thenReturn(Optional.empty());
        when(risk.killSwitch()).thenReturn(kill(json(
                "[{\"id\":3,\"action\":\"KILL\",\"reason\":\"old\",\"flattened\":true,\"at\":\"2026-12-01T10:00:00Z\"}]")));
        when(risk.rejections("50")).thenReturn(json("[" + rejection("d-0", "2026-12-01T10:00:00Z", "OLD") + "]"));

        watcher.poll();
        watcher.poll();

        verify(alerts, never()).raise(any(), anyString(), anyString(), anyString(), any(), any());
    }

    @Test
    void dbBlipMidLoopDoesNotDuplicate() throws Exception {
        when(alerts.newestRiskAlertAt()).thenReturn(Optional.of(AT));
        when(risk.killSwitch()).thenReturn(kill(json(
                "[{\"id\":2,\"action\":\"KILL\",\"reason\":\"b\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"},"
                        + "{\"id\":1,\"action\":\"KILL\",\"reason\":\"a\",\"flattened\":false,\"at\":\"2026-12-05T10:00:00Z\"}]")));
        when(alerts.raise(any(), anyString(), anyString(), eq("Trading halted: b"), any(), eq("risk-ks:2")))
                .thenThrow(new RuntimeException("db blip")).thenReturn(Optional.empty());

        watcher.poll();
        watcher.poll();
        watcher.poll();

        verify(alerts, times(1)).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Trading halted: a", AT,
                "risk-ks:1");
        verify(alerts, times(2)).raise(Severity.CRITICAL, "risk", "KILL_SWITCH_KILL", "Trading halted: b", AT,
                "risk-ks:2");
    }

    private long warnings() {
        return logs.list.stream().filter(e -> e.getLevel() == Level.WARN).count();
    }

    private JsonNode kill(JsonNode events) {
        return mapper.createObjectNode().put("halted", false).set("events", events);
    }

    private JsonNode json(String text) throws Exception {
        return mapper.readTree(text);
    }

    private static String rejection(String id, String decidedAt, String reason) {
        return "{\"decisionId\":\"" + id + "\",\"clientOrderId\":\"c-1\",\"venue\":\"DELTA_TESTNET\",\"symbol\":\"BTCUSD\","
                + "\"side\":\"BUY\",\"size\":5,\"orderType\":\"LIMIT\",\"reason\":\"" + reason + "\",\"decidedAt\":\""
                + decidedAt + "\"}";
    }

    private static final class MutableClock extends Clock {
        private Instant now = AT;

        void advance(Duration by) {
            now = now.plus(by);
        }

        @Override
        public ZoneOffset getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(java.time.ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }
}
