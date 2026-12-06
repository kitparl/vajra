package com.vajra.gatewaybff.alert;

import com.vajra.gatewaybff.live.WarnThrottle;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.LinkedList;
import java.util.Locale;
import java.util.List;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Sends WARN and CRITICAL alerts to Telegram. {@link #onAlert} runs on the caller's thread (Kafka consumer or risk
 * watcher), so it only groups and enqueues; one worker thread does every HTTP call.
 *
 * <p>Per alert code: the first alert goes out at once and opens a 5 min window; repeats in the window are counted and
 * one summary goes out when it closes. A CRITICAL whose message differs from the last CRITICAL sent for that code is
 * never held back. The queue holds at most {@value #QUEUE_CAPACITY} messages and sheds the oldest WARN first. A failed
 * WARN is retried once, then dropped; a failed CRITICAL is retried with backoff (10 s, 30 s, 60 s, 120 s), then dropped.
 * A permanent 4xx (anything but 429) is dropped at once with an ERROR, so it never holds up newer messages. The bot token is part of the request URL, so no log line or exception text here
 * ever carries a URL or an exception message.
 */
@Component
public class TelegramNotifier implements AlertListener {

    private static final Logger log = LoggerFactory.getLogger(TelegramNotifier.class);

    static final int QUEUE_CAPACITY = 100;
    private static final int MAX_TEXT = 3500;
    private static final Duration WINDOW = Duration.ofMinutes(5);
    /** One attempt is about 5 s in total: 2 s to connect, 3 s for the request. */
    private static final Duration CONNECT_TIMEOUT = Duration.ofSeconds(2);
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(3);
    /** A CRITICAL is retried after each of these waits, then dropped; a WARN gets one retry. */
    private static final List<Duration> CRITICAL_BACKOFF = List.of(Duration.ofSeconds(10), Duration.ofSeconds(30),
            Duration.ofSeconds(60), Duration.ofSeconds(120));
    /** Marker returned by {@link #send} (compared by identity) for a response that must not be retried. */
    private static final Duration PERMANENT = Duration.ofNanos(-1);
    private static final Duration MAX_RETRY_AFTER = Duration.ofSeconds(30);
    private static final JsonMapper MAPPER = JsonMapper.builder().build();
    private static final ZoneId IST = ZoneId.of("Asia/Kolkata");
    private static final DateTimeFormatter TIME = DateTimeFormatter.ofPattern("dd MMM HH:mm:ss", Locale.ENGLISH).withZone(IST);

    private final TelegramProperties props;
    private final Clock clock;
    private final String baseUrl;
    private final Duration retryDelay;
    private final List<Duration> criticalBackoff;
    private final Duration checkEvery;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(CONNECT_TIMEOUT).build();
    private final WarnThrottle dropLogThrottle;

    private final Map<String, CodeGroup> groups = new HashMap<>();

    private final Object queueLock = new Object();
    private final LinkedList<Queued> queue = new LinkedList<>();

    private Thread worker;
    private ScheduledExecutorService scheduler;

    @Autowired
    public TelegramNotifier(TelegramProperties props, Clock clock) {
        this(props, clock, "https://api.telegram.org", Duration.ofSeconds(10), CRITICAL_BACKOFF,
                Duration.ofSeconds(10));
    }

    TelegramNotifier(TelegramProperties props, Clock clock, String baseUrl, Duration retryDelay, Duration checkEvery) {
        this(props, clock, baseUrl, retryDelay, List.of(retryDelay), checkEvery);
    }

    TelegramNotifier(TelegramProperties props, Clock clock, String baseUrl, Duration retryDelay,
            List<Duration> criticalBackoff, Duration checkEvery) {
        this.criticalBackoff = criticalBackoff;
        this.baseUrl = baseUrl;
        this.props = props;
        this.clock = clock;
        this.retryDelay = retryDelay;
        this.checkEvery = checkEvery;
        this.dropLogThrottle = new WarnThrottle(clock, Duration.ofMinutes(1));
    }

    String baseUrl() {
        return baseUrl;
    }

    /** Telegram's 429 body carries {@code parameters.retry_after} seconds; honoured up to {@link #MAX_RETRY_AFTER}. */
    static Duration retryDelayFor(int status, String body, Duration fallback) {
        if (status != 429) {
            return fallback;
        }
        try {
            JsonNode seconds = MAPPER.readTree(body).path("parameters").path("retry_after");
            if (seconds.isIntegralNumber() && seconds.asLong() > 0) {
                Duration asked = Duration.ofSeconds(seconds.asLong());
                return asked.compareTo(MAX_RETRY_AFTER) > 0 ? MAX_RETRY_AFTER : asked;
            }
        } catch (RuntimeException e) {
            // unreadable body: use the fixed delay
        }
        return fallback;
    }

    @PostConstruct
    void start() {
        if (!props.enabled()) {
            log.info("Telegram alerts off: token or chat id not set");
            return;
        }
        worker = Thread.ofPlatform().name("telegram-sender").daemon().start(this::drain);
        scheduler = Executors.newSingleThreadScheduledExecutor(
                runnable -> Thread.ofPlatform().name("telegram-windows").daemon().unstarted(runnable));
        scheduler.scheduleWithFixedDelay(this::checkWindowsQuietly, checkEvery.toMillis(), checkEvery.toMillis(),
                TimeUnit.MILLISECONDS);
    }

    @PreDestroy
    void stop() {
        if (scheduler != null) {
            scheduler.shutdownNow();
        }
        if (worker != null) {
            worker.interrupt();
        }
        http.shutdownNow();
    }

    @Override
    public void onAlert(Alert alert) {
        if (!props.enabled() || alert.severity() == Severity.INFO) {
            return;
        }
        Instant now = clock.instant();
        String outgoing = null;
        synchronized (groups) {
            CodeGroup group = groups.get(alert.code());
            if (group != null && !now.isBefore(group.windowEnd)) {
                if (group.count > 0) { // window closed, scheduler has not run yet
                    enqueue(group.summary(), group.summarySeverity());
                }
                groups.remove(alert.code());
                group = null;
            }
            if (group == null) {
                group = new CodeGroup(alert.source(), alert.code(), now.plus(WINDOW));
                groups.put(alert.code(), group);
                if (alert.severity() == Severity.CRITICAL) {
                    group.lastCriticalSent = alert.message();
                }
                outgoing = text(alert);
            } else if (alert.severity() == Severity.CRITICAL && !alert.message().equals(group.lastCriticalSent)) {
                group.lastCriticalSent = alert.message();
                outgoing = text(alert);
            } else {
                group.count++;
                group.source = alert.source();
                group.lastMessage = alert.message();
                if (alert.severity() == Severity.CRITICAL) {
                    group.lastCriticalMessage = alert.message();
                }
            }
        }
        if (outgoing != null) {
            enqueue(outgoing, alert.severity());
        }
    }

    /** Sends one summary for every code whose window has closed with repeats, and forgets the code. */
    void checkWindows() {
        Instant now = clock.instant();
        synchronized (groups) {
            for (Iterator<CodeGroup> it = groups.values().iterator(); it.hasNext();) {
                CodeGroup group = it.next();
                if (!now.isBefore(group.windowEnd)) {
                    it.remove();
                    if (group.count > 0) {
                        enqueue(group.summary(), group.summarySeverity());
                    }
                }
            }
        }
    }

    private void checkWindowsQuietly() {
        try {
            checkWindows();
        } catch (RuntimeException e) {
            log.warn("Telegram window check failed: {}", e.getClass().getSimpleName());
        }
    }

    private static String text(Alert alert) {
        return cap("[" + alert.severity() + "] " + alert.source() + " " + alert.code() + " — " + alert.message()
                + " (" + TIME.format(alert.occurredAt()) + " IST)");
    }

    private static String cap(String text) {
        return text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT) : text;
    }

    private void enqueue(String text, Severity severity) {
        boolean dropped = false;
        synchronized (queueLock) {
            boolean full = queue.size() >= QUEUE_CAPACITY;
            if (full && !removeOldestWarn() && severity == Severity.WARN) {
                dropped = true; // nothing older to shed: the incoming WARN goes
            } else {
                if (full && queue.size() >= QUEUE_CAPACITY) {
                    queue.pollFirst(); // all queued are CRITICAL: the oldest goes
                }
                dropped = full;
                insert(new Queued(text, severity));
                queueLock.notifyAll();
            }
        }
        if (dropped) {
            logDrop();
        }
    }

    /** CRITICALs queue ahead of every WARN (after earlier CRITICALs), so the worker always sends them first. */
    private void insert(Queued item) {
        if (item.severity == Severity.WARN) {
            queue.addLast(item);
            return;
        }
        int at = 0;
        for (Queued queued : queue) {
            if (queued.severity == Severity.WARN) {
                break;
            }
            at++;
        }
        queue.add(at, item);
    }

    private boolean removeOldestWarn() {
        for (Iterator<Queued> it = queue.iterator(); it.hasNext();) {
            if (it.next().severity == Severity.WARN) {
                it.remove();
                return true;
            }
        }
        return false;
    }

    private void logDrop() {
        if (dropLogThrottle.tryAcquire()) {
            log.warn("Telegram queue full ({}): dropped a message", QUEUE_CAPACITY);
        }
    }

    private void drain() {
        while (!Thread.currentThread().isInterrupted()) {
            try {
                Queued next;
                synchronized (queueLock) {
                    while (queue.isEmpty()) {
                        queueLock.wait();
                    }
                    next = queue.pollFirst();
                }
                deliver(next);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            } catch (Throwable t) {
                log.error("Telegram sender hit an unexpected {}", t.getClass().getSimpleName());
                if (t instanceof Error) {
                    throw (Error) t;
                }
            }
        }
    }

    /** Sends once, then retries per the severity's schedule; a message that never gets through is dropped and logged. */
    private void deliver(Queued item) throws InterruptedException {
        List<Duration> schedule = item.severity == Severity.CRITICAL ? criticalBackoff : List.of(retryDelay);
        Duration wait = send(item.text);
        for (int attempt = 0; wait != null && wait != PERMANENT && attempt < schedule.size(); attempt++) {
            Thread.sleep(wait.isZero() ? schedule.get(attempt) : wait);
            wait = send(item.text);
        }
        if (wait != null && wait != PERMANENT) {
            if (item.severity == Severity.CRITICAL) {
                log.error("Telegram CRITICAL message dropped after {} retries", schedule.size());
            } else {
                log.warn("Telegram message dropped after one retry");
            }
        }
    }

    /** Null on success, {@link #PERMANENT} for a 4xx other than 429 (dropped, not retried), else Telegram's own wait (429 retry_after, capped) or zero for "use the schedule". Never logs the URL or an exception message: both can carry the token. */
    Duration send(String text) {
        try {
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("chat_id", props.chatId());
            body.put("text", text);
            body.put("disable_web_page_preview", true);
            HttpRequest request = HttpRequest.newBuilder(
                            URI.create(baseUrl + "/bot" + props.botToken() + "/sendMessage"))
                    .timeout(REQUEST_TIMEOUT)
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(MAPPER.writeValueAsString(body)))
                    .build();
            HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
            int status = response.statusCode();
            if (status / 100 == 2) {
                return null;
            }
            if (status / 100 == 4 && status != 429) {
                log.error("Telegram message dropped: HTTP {} is permanent, not retried", status);
                return PERMANENT;
            }
            log.warn("Telegram send failed with HTTP {}", status);
            return retryDelayFor(status, response.body(), Duration.ZERO);
        } catch (IOException | RuntimeException e) {
            log.warn("Telegram send failed: {}", e.getClass().getSimpleName());
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        return Duration.ZERO;
    }

    private record Queued(String text, Severity severity) {}

    private static final class CodeGroup {
        private final String code;
        private final Instant windowEnd;
        private String source;
        private int count;
        private String lastMessage;
        private String lastCriticalSent;
        /** Last CRITICAL counted (not sent) in this window; set means the summary is a CRITICAL one. */
        private String lastCriticalMessage;

        CodeGroup(String source, String code, Instant windowEnd) {
            this.source = source;
            this.code = code;
            this.windowEnd = windowEnd;
        }

        Severity summarySeverity() {
            return lastCriticalMessage != null ? Severity.CRITICAL : Severity.WARN;
        }

        String summary() {
            String message = lastCriticalMessage != null ? lastCriticalMessage : lastMessage;
            return cap("[" + summarySeverity() + "] " + source + " " + code + " ×" + count + " more in 5 min: "
                    + message);
        }
    }
}
