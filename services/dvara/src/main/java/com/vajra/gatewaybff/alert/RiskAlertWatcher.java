package com.vajra.gatewaybff.alert;

import com.vajra.gatewaybff.live.WarnThrottle;
import com.vajra.gatewaybff.upstream.RiskClient;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;

/**
 * Turns risk-service's own kill-switch events and new rejections into alerts, whether or not anyone is connected.
 * Working from risk's event list (not from the gateway's kill calls) means a kill from anywhere alerts exactly once.
 * Each alert carries a source_event_id (risk-ks:<event id>, risk-rej:<decision id>), so the database drops repeats.
 * After a restart, events at or after the newest stored watcher alert are raised again and the stored ones are dropped,
 * so nothing that happened while the gateway was down is lost; older ones (possibly pruned from the table) stay quiet.
 * Only a first deploy (nothing stored yet) skips history.
 */
@Component
class RiskAlertWatcher {

    private static final Logger log = LoggerFactory.getLogger(RiskAlertWatcher.class);
    private static final String SOURCE = "risk";
    private static final String REJECTIONS_LIMIT = "50";

    private final RiskClient risk;
    private final AlertService alerts;
    private final Clock clock;
    private final Duration interval;
    private final WarnThrottle warn;
    private final ScheduledExecutorService executor = Executors.newSingleThreadScheduledExecutor();

    /** Null until the first poll asks the database; empty on a first deploy, else the newest stored watcher alert time. */
    private Optional<Instant> replayFrom;
    private boolean eventsPrimed;
    private boolean rejectionsPrimed;
    /** Ids already handled this run (or present at first-deploy priming); pruned to what risk still lists. */
    private final Set<Long> seenEvents = new HashSet<>();
    private final Set<String> seenRejections = new HashSet<>();

    RiskAlertWatcher(RiskClient risk, AlertService alerts, Clock clock,
            @Value("${vajra.alert.watch-interval:PT5S}") Duration interval) {
        this.risk = risk;
        this.alerts = alerts;
        this.clock = clock;
        this.interval = interval;
        this.warn = new WarnThrottle(clock, Duration.ofMinutes(1));
    }

    @PostConstruct
    void start() {
        executor.scheduleWithFixedDelay(this::poll, interval.toMillis(), interval.toMillis(), TimeUnit.MILLISECONDS);
    }

    @PreDestroy
    void stop() {
        executor.shutdownNow();
    }

    void poll() {
        guarded("kill-switch", this::pollEvents);
        guarded("rejections", this::pollRejections);
    }

    private void guarded(String what, Runnable step) {
        try {
            step.run();
        } catch (RuntimeException e) {
            if (warn.tryAcquire()) {
                log.warn("Risk alert watch ({}) failed: {}", what, e.getMessage());
            }
        }
    }

    private void pollEvents() {
        List<JsonNode> events = new ArrayList<>();
        risk.killSwitch().path("events").forEach(event -> {
            if (event.path("id").isIntegralNumber()) {
                events.add(event);
            }
        });
        events.sort((a, b) -> Long.compare(a.get("id").asLong(), b.get("id").asLong()));
        if (!eventsPrimed) {
            events.stream().filter(event -> !isReplayed(instant(event.path("at"))))
                    .forEach(event -> seenEvents.add(event.get("id").asLong()));
        }
        eventsPrimed = true;
        for (JsonNode event : events) {
            long id = event.get("id").asLong();
            if (!seenEvents.contains(id)) {
                raiseForEvent(event, id);
                seenEvents.add(id);
            }
        }
        seenEvents.retainAll(events.stream().map(e -> e.get("id").asLong()).collect(Collectors.toSet()));
    }

    /**
     * At the first poll: on a first deploy nothing is replayed. After a restart only items at or after the newest
     * stored watcher alert are; older ones were either stored (and pruned since) or already known, and must not page
     * again. Equal timestamps are dropped by the unique source_event_id.
     */
    private boolean isReplayed(Instant at) {
        if (replayFrom == null) {
            replayFrom = alerts.newestRiskAlertAt();
        }
        return replayFrom.isPresent() && !at.isBefore(replayFrom.get());
    }

    private void raiseForEvent(JsonNode event, long id) {
        String sourceEventId = "risk-ks:" + id;
        String reason = event.path("reason").asString("");
        Instant at = instant(event.path("at"));
        switch (event.path("action").asString("")) {
            case "KILL" -> alerts.raise(Severity.CRITICAL, SOURCE, "KILL_SWITCH_KILL", "Trading halted: " + reason, at,
                    sourceEventId);
            case "RESUME" ->
                alerts.raise(Severity.WARN, SOURCE, "KILL_SWITCH_RESUME", "Trading resumed: " + reason, at,
                        sourceEventId);
            case "DAILY_PNL_UNKNOWN" -> alerts.raise(Severity.WARN, SOURCE, "DAILY_PNL_UNKNOWN",
                    "Daily P&L unknown: " + reason, at, sourceEventId);
            case "FLATTEN" -> {
                if (!event.path("flattened").asBoolean(true)) {
                    alerts.raise(Severity.CRITICAL, SOURCE, "KILL_SWITCH_KILL", "Flatten NOT confirmed: " + reason,
                            at, sourceEventId);
                }
            }
            default -> {
                // not an alert
            }
        }
    }

    private void pollRejections() {
        List<JsonNode> newestFirst = new ArrayList<>();
        risk.rejections(REJECTIONS_LIMIT).forEach(newestFirst::add);
        if (!rejectionsPrimed) {
            newestFirst.stream().filter(rejection -> !isReplayed(instant(rejection.path("decidedAt"))))
                    .forEach(rejection -> seenRejections.add(id(rejection)));
        }
        rejectionsPrimed = true;
        List<JsonNode> oldestFirst = new ArrayList<>(newestFirst);
        Collections.reverse(oldestFirst);
        for (JsonNode rejection : oldestFirst) {
            String id = id(rejection);
            if (!seenRejections.contains(id)) {
                alerts.raise(Severity.WARN, SOURCE, "LIMIT_BREACH", rejectionMessage(rejection),
                        instant(rejection.path("decidedAt")), "risk-rej:" + id);
                seenRejections.add(id);
            }
        }
        seenRejections.retainAll(newestFirst.stream().map(RiskAlertWatcher::id).collect(Collectors.toSet()));
    }

    private static String id(JsonNode rejection) {
        return rejection.path("decisionId").asString("");
    }

    private static String rejectionMessage(JsonNode r) {
        return r.path("reason").asString("") + ": " + r.path("side").asString("") + " " + r.path("size").asString("")
                + " " + r.path("symbol").asString("") + " (" + r.path("venue").asString("") + ")";
    }

    private Instant instant(JsonNode value) {
        try {
            return Instant.parse(value.asString(""));
        } catch (RuntimeException e) {
            return clock.instant();
        }
    }
}
