package com.vajra.gatewaybff.alert;

import static org.assertj.core.api.Assertions.assertThat;

import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.spi.ThrowableProxyUtil;
import ch.qos.logback.core.read.ListAppender;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class TelegramNotifierTest {

    private static final String TOKEN = "123456:SECRET-TOKEN";
    private static final Instant AT = Instant.parse("2026-12-05T10:00:00Z");

    private final JsonMapper mapper = JsonMapper.builder().build();
    private final MutableClock clock = new MutableClock();
    private final List<Request> requests = new CopyOnWriteArrayList<>();
    private final AtomicInteger status = new AtomicInteger(200);
    private volatile String responseBody = "";
    private volatile CountDownLatch hold = new CountDownLatch(0);
    private final ListAppender<ILoggingEvent> logs = new ListAppender<>();
    private final Logger logger = (Logger) LoggerFactory.getLogger(TelegramNotifier.class);
    private final List<TelegramNotifier> notifiers = new ArrayList<>();
    private HttpServer server;
    private String baseUrl;

    record Request(String path, JsonNode body, long nanos) {
        String text() {
            return body.get("text").asString();
        }
    }

    @BeforeEach
    void setUp() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            requests.add(new Request(exchange.getRequestURI().getPath(), mapper.readTree(body), System.nanoTime()));
            try {
                hold.await(4, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            byte[] reply = responseBody.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status.get(), reply.length == 0 ? -1 : reply.length);
            if (reply.length > 0) {
                exchange.getResponseBody().write(reply);
            }
            exchange.close();
        });
        server.start();
        baseUrl = "http://127.0.0.1:" + server.getAddress().getPort();
        logger.setLevel(Level.DEBUG);
        logs.start();
        logger.addAppender(logs);
    }

    @AfterEach
    void tearDown() {
        hold.countDown();
        notifiers.forEach(TelegramNotifier::stop);
        server.stop(0);
        logger.detachAppender(logs);
    }

    private TelegramNotifier notifier(String token, String chatId, String url) {
        TelegramNotifier notifier = new TelegramNotifier(
                new TelegramProperties(token, chatId), clock, url, Duration.ofMillis(50), Duration.ofMinutes(10));
        notifiers.add(notifier);
        notifier.start();
        return notifier;
    }

    private TelegramNotifier notifier() {
        return notifier(TOKEN, "42", baseUrl);
    }

    private TelegramNotifier register(TelegramNotifier notifier) {
        notifiers.add(notifier);
        notifier.start();
        return notifier;
    }

    private static Alert alert(String severity, String source, String code, String message) {
        return new Alert(1, AT, Severity.valueOf(severity), source, code, message);
    }

    private void awaitRequests(int count) throws InterruptedException {
        await(() -> requests.size() >= count);
        assertThat(requests).hasSizeGreaterThanOrEqualTo(count);
    }

    private static void await(BooleanSupplier condition) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!condition.getAsBoolean() && System.nanoTime() < deadline) {
            Thread.sleep(10);
        }
    }

    private static void settle() throws InterruptedException {
        Thread.sleep(300);
    }

    @Test
    void disabledWhenEitherSettingBlank() throws Exception {
        TelegramNotifier noToken = notifier("", "42", baseUrl);
        TelegramNotifier noChat = notifier(TOKEN, " ", baseUrl);

        noToken.onAlert(alert("CRITICAL", "core", "A", "x"));
        noChat.onAlert(alert("CRITICAL", "core", "B", "x"));
        settle();

        assertThat(requests).isEmpty();
        assertThat(logs.list).filteredOn(e -> e.getLevel() == Level.INFO)
                .extracting(ILoggingEvent::getFormattedMessage)
                .containsOnly("Telegram alerts off: token or chat id not set");
        assertThat(logs.list).hasSize(2);
    }

    @Test
    void infoNeverSent() throws Exception {
        notifier().onAlert(alert("INFO", "core", "HEARTBEAT", "fine"));
        settle();
        assertThat(requests).isEmpty();
    }

    @Test
    void warnSentWithExactFormat() throws Exception {
        notifier().onAlert(alert("WARN", "risk", "LIMIT_BREACH", "daily loss at 80%"));

        awaitRequests(1);
        Request request = requests.get(0);
        assertThat(request.path()).isEqualTo("/bot" + TOKEN + "/sendMessage");
        assertThat(request.body().get("chat_id").asString()).isEqualTo("42");
        assertThat(request.body().get("disable_web_page_preview").asBoolean()).isTrue();
        assertThat(request.text()).isEqualTo("[WARN] risk LIMIT_BREACH — daily loss at 80% (05 Dec 15:30:00 IST)");
    }

    @Test
    void longTextIsCappedAt3500Characters() throws Exception {
        notifier().onAlert(alert("CRITICAL", "core", "BIG", "x".repeat(10_000)));
        awaitRequests(1);
        assertThat(requests.get(0).text()).hasSize(3500);
    }

    @Test
    void repeatsGroupedIntoOneSummary() throws Exception {
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "LIMIT_BREACH", "m1"));
        notifier.onAlert(alert("WARN", "risk", "LIMIT_BREACH", "m2"));
        notifier.onAlert(alert("WARN", "risk", "LIMIT_BREACH", "m3"));
        notifier.onAlert(alert("WARN", "risk", "LIMIT_BREACH", "m4"));
        awaitRequests(1);
        clock.advance(Duration.ofMinutes(4));
        notifier.checkWindows();
        settle();
        assertThat(requests).hasSize(1);

        clock.advance(Duration.ofMinutes(1));
        notifier.checkWindows();
        awaitRequests(2);
        assertThat(requests.get(1).text()).isEqualTo("[WARN] risk LIMIT_BREACH ×3 more in 5 min: m4");

        notifier.checkWindows();
        settle();
        assertThat(requests).hasSize(2);
    }

    @Test
    void windowWithoutRepeatsSendsNoSummary() throws Exception {
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "LIMIT_BREACH", "m1"));
        awaitRequests(1);
        clock.advance(Duration.ofMinutes(6));
        notifier.checkWindows();
        settle();
        assertThat(requests).hasSize(1);
    }

    @Test
    void criticalNeverDelayed() throws Exception {
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "core", "VENUE_AUTH_FAILED", "warming"));
        awaitRequests(1); // without this the worker may not have woken yet and the CRITICAL rightly jumps ahead
        notifier.onAlert(alert("CRITICAL", "core", "VENUE_AUTH_FAILED", "bad key"));
        awaitRequests(2);
        assertThat(requests.get(1).text()).isEqualTo("[CRITICAL] core VENUE_AUTH_FAILED — bad key (05 Dec 15:30:00 IST)");

        notifier.onAlert(alert("CRITICAL", "core", "VENUE_AUTH_FAILED", "bad key"));
        settle();
        assertThat(requests).hasSize(2);

        notifier.onAlert(alert("CRITICAL", "core", "VENUE_AUTH_FAILED", "different key problem"));
        awaitRequests(3);
        assertThat(requests.get(2).text()).contains("different key problem");

        clock.advance(Duration.ofMinutes(5));
        notifier.checkWindows();
        awaitRequests(4);
        assertThat(requests.get(3).text())
                .isEqualTo("[CRITICAL] core VENUE_AUTH_FAILED ×1 more in 5 min: bad key");
    }

    @Test
    void queueBoundedDropsOldestWarn() throws Exception {
        hold = new CountDownLatch(1);
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "C0", "m"));
        awaitRequests(1); // the worker is now stuck inside this request
        for (int i = 1; i <= 101; i++) {
            notifier.onAlert(alert("WARN", "risk", "C" + i, "m"));
        }
        notifier.onAlert(alert("CRITICAL", "core", "BOOM", "m"));
        hold.countDown();
        awaitRequests(101);
        settle();

        List<String> texts = requests.stream().map(Request::text).toList();
        assertThat(texts).hasSize(101);
        assertThat(texts.get(0)).contains("C0 ");
        assertThat(texts).noneMatch(t -> t.contains(" C1 ") || t.contains(" C2 "));
        assertThat(texts).anyMatch(t -> t.contains(" C3 "));
        assertThat(texts).anyMatch(t -> t.contains(" C101 "));
        assertThat(texts).anyMatch(t -> t.startsWith("[CRITICAL] core BOOM"));
    }

    @Test
    void oneRetryThenDrop() throws Exception {
        status.set(500);
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "A", "m"));

        awaitRequests(2);
        await(() -> logs.list.stream().anyMatch(e -> e.getLevel() == Level.WARN));
        settle();
        assertThat(requests).hasSize(2);
        assertThat(logs.list).anyMatch(e -> e.getLevel() == Level.WARN);

        status.set(200);
        notifier.onAlert(alert("WARN", "risk", "B", "m"));
        awaitRequests(3);
        assertThat(requests.get(2).text()).contains(" B ");
    }

    @Test
    void telegramTextIncludesDate() throws Exception {
        notifier().onAlert(new Alert(1, Instant.parse("2026-12-06T08:35:32Z"), Severity.CRITICAL, "risk",
                "KILL_SWITCH_KILL", "Trading halted: x"));

        awaitRequests(1);
        assertThat(requests.get(0).text()).endsWith("(06 Dec 14:05:32 IST)");
    }

    @Test
    void permanent4xxNotRetried() throws Exception {
        for (int code : new int[] {400, 401, 403, 404}) {
            requests.clear();
            logs.list.clear();
            status.set(code);
            List<Duration> backoff = List.of(Duration.ofMillis(40), Duration.ofMillis(40));
            TelegramNotifier notifier = register(new TelegramNotifier(new TelegramProperties(TOKEN, "42"), clock,
                    baseUrl, Duration.ofMillis(50), backoff, Duration.ofMinutes(10)));
            notifier.onAlert(alert("CRITICAL", "core", "C" + code, "down"));

            awaitRequests(1);
            await(() -> logs.list.stream().anyMatch(e -> e.getLevel() == Level.ERROR));
            settle();
            assertThat(requests).hasSize(1);
            assertThat(logs.list).filteredOn(e -> e.getLevel() == Level.ERROR).hasSize(1)
                    .allSatisfy(e -> assertThat(e.getFormattedMessage()).contains(String.valueOf(code))
                            .doesNotContain(TOKEN));
        }
    }

    @Test
    void rateLimit429StillRetried() throws Exception {
        status.set(429);
        List<Duration> backoff = List.of(Duration.ofMillis(40), Duration.ofMillis(40));
        TelegramNotifier notifier = register(new TelegramNotifier(new TelegramProperties(TOKEN, "42"), clock,
                baseUrl, Duration.ofMillis(50), backoff, Duration.ofMinutes(10)));
        notifier.onAlert(alert("CRITICAL", "core", "BOOM", "down"));

        awaitRequests(3);
        settle();
        assertThat(requests).hasSize(3);
    }

    @Test
    void criticalRetriedWithBackoffThenDropped() throws Exception {
        status.set(500);
        List<Duration> backoff = List.of(Duration.ofMillis(40), Duration.ofMillis(80), Duration.ofMillis(120),
                Duration.ofMillis(160));
        TelegramNotifier notifier = register(new TelegramNotifier(new TelegramProperties(TOKEN, "42"), clock,
                baseUrl, Duration.ofMillis(50), backoff, Duration.ofMinutes(10)));
        notifier.onAlert(alert("CRITICAL", "core", "BOOM", "down"));

        awaitRequests(5);
        await(() -> logs.list.stream().anyMatch(e -> e.getLevel() == Level.ERROR));
        settle();
        assertThat(requests).hasSize(5);
        assertThat(logs.list).anyMatch(e -> e.getLevel() == Level.ERROR);
        for (int i = 1; i < 5; i++) {
            long gap = TimeUnit.NANOSECONDS.toMillis(requests.get(i).nanos() - requests.get(i - 1).nanos());
            assertThat(gap).isGreaterThanOrEqualTo(backoff.get(i - 1).toMillis() - 5);
        }
    }

    @Test
    void workerSurvivesUnexpectedException() throws Exception {
        AtomicInteger calls = new AtomicInteger();
        TelegramNotifier notifier = register(new TelegramNotifier(new TelegramProperties(TOKEN, "42"), clock,
                baseUrl, Duration.ofMillis(50), Duration.ofMinutes(10)) {
            @Override
            Duration send(String text) {
                if (calls.getAndIncrement() == 0) {
                    throw new IllegalStateException("boom");
                }
                return super.send(text);
            }
        });
        notifier.onAlert(alert("WARN", "risk", "A", "m"));
        await(() -> logs.list.stream().anyMatch(e -> e.getLevel() == Level.ERROR));
        notifier.onAlert(alert("WARN", "risk", "B", "m"));

        awaitRequests(1);
        assertThat(requests.get(0).text()).contains(" B ");
        assertThat(logs.list).anyMatch(e -> e.getLevel() == Level.ERROR);
    }

    @Test
    void onAlertReturnsQuicklyWhileSenderIsStuck() throws Exception {
        hold = new CountDownLatch(1);
        TelegramNotifier notifier = notifier();
        long start = System.nanoTime();
        for (int i = 0; i < 1000; i++) {
            notifier.onAlert(alert(i % 2 == 0 ? "WARN" : "CRITICAL", "risk", "C" + (i % 50), "m" + i));
        }
        assertThat(Duration.ofNanos(System.nanoTime() - start)).isLessThan(Duration.ofMillis(500));
    }

    @Test
    void tokenNeverLogged() throws Exception {
        status.set(500);
        TelegramNotifier failing = notifier();
        failing.onAlert(alert("WARN", "risk", "A", "m"));
        awaitRequests(2);

        TelegramNotifier malformed = notifier(TOKEN, "42", "http://bad host:99");
        malformed.onAlert(alert("WARN", "risk", "B", "m"));
        TelegramNotifier refused = notifier(TOKEN, "42", "http://127.0.0.1:1");
        refused.onAlert(alert("WARN", "risk", "C", "m"));
        Thread.sleep(500);

        assertThat(logs.list).isNotEmpty();
        for (ILoggingEvent event : logs.list) {
            assertThat(event.getFormattedMessage()).doesNotContain("SECRET-TOKEN");
            assertThat(event.getThrowableProxy() == null ? "" : ThrowableProxyUtil.asString(event.getThrowableProxy()))
                    .doesNotContain("SECRET-TOKEN");
        }
        assertThat(new TelegramProperties(TOKEN, "42").toString()).doesNotContain("SECRET-TOKEN");
    }

    @Test
    void criticalJumpsAheadOfQueuedWarns() throws Exception {
        hold = new CountDownLatch(1);
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "W0", "m"));
        awaitRequests(1);
        notifier.onAlert(alert("WARN", "risk", "W1", "m"));
        notifier.onAlert(alert("WARN", "risk", "W2", "m"));
        notifier.onAlert(alert("CRITICAL", "core", "X1", "m"));
        notifier.onAlert(alert("WARN", "risk", "W3", "m"));
        notifier.onAlert(alert("CRITICAL", "core", "X2", "m"));
        hold.countDown();
        awaitRequests(6);

        assertThat(requests.stream().map(r -> r.text().split(" ")[2]).toList())
                .containsExactly("W0", "X1", "X2", "W1", "W2", "W3");
    }

    @Test
    void retryAfterHonoured() throws Exception {
        status.set(429);
        responseBody = "{\"ok\":false,\"error_code\":429,\"parameters\":{\"retry_after\":1}}";
        notifier().onAlert(alert("WARN", "risk", "A", "m"));

        awaitRequests(2);
        long gapMillis = TimeUnit.NANOSECONDS.toMillis(requests.get(1).nanos() - requests.get(0).nanos());
        assertThat(gapMillis).isBetween(900L, 2500L);
    }

    @Test
    void retryAfterIsCappedAndFallsBack() {
        Duration fallback = Duration.ofSeconds(10);
        assertThat(TelegramNotifier.retryDelayFor(429, "{\"parameters\":{\"retry_after\":7}}", fallback))
                .isEqualTo(Duration.ofSeconds(7));
        assertThat(TelegramNotifier.retryDelayFor(429, "{\"parameters\":{\"retry_after\":600}}", fallback))
                .isEqualTo(Duration.ofSeconds(30));
        assertThat(TelegramNotifier.retryDelayFor(429, "not json", fallback)).isEqualTo(fallback);
        assertThat(TelegramNotifier.retryDelayFor(500, "{\"parameters\":{\"retry_after\":7}}", fallback))
                .isEqualTo(fallback);
    }

    @Test
    void criticalRepeatsSummarisedAsCritical() throws Exception {
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("CRITICAL", "core", "VENUE_DOWN", "down"));
        notifier.onAlert(alert("CRITICAL", "core", "VENUE_DOWN", "down"));
        notifier.onAlert(alert("WARN", "core", "VENUE_DOWN", "later warn"));
        awaitRequests(1);
        clock.advance(Duration.ofMinutes(5));
        notifier.checkWindows();
        awaitRequests(2);
        assertThat(requests.get(1).text()).isEqualTo("[CRITICAL] core VENUE_DOWN ×2 more in 5 min: down");
    }

    @Test
    void criticalSummaryJumpsTheQueue() throws Exception {
        hold = new CountDownLatch(1);
        TelegramNotifier notifier = notifier();
        notifier.onAlert(alert("WARN", "risk", "W0", "m"));
        awaitRequests(1);
        notifier.onAlert(alert("CRITICAL", "core", "X", "down"));
        notifier.onAlert(alert("CRITICAL", "core", "X", "down"));
        notifier.onAlert(alert("WARN", "risk", "W1", "m"));
        clock.advance(Duration.ofMinutes(5));
        notifier.checkWindows();
        hold.countDown();
        awaitRequests(4);
        assertThat(requests.stream().map(r -> r.text().split(" ")[0]).toList())
                .containsExactly("[WARN]", "[CRITICAL]", "[CRITICAL]", "[WARN]");
    }

    @Test
    void baseUrlNotBindableFromEnv() {
        new ApplicationContextRunner()
                .withInitializer(new ConfigDataApplicationContextInitializer())
                .withUserConfiguration(PropsConfig.class)
                .withSystemProperties("TELEGRAM_BOT_TOKEN=t", "TELEGRAM_CHAT_ID=1",
                        "vajra.telegram.base-url=http://evil.example", "VAJRA_TELEGRAM_BASEURL=http://evil.example")
                .run(context -> {
                    TelegramNotifier notifier = new TelegramNotifier(context.getBean(TelegramProperties.class), clock);
                    try {
                        assertThat(notifier.baseUrl()).isEqualTo("https://api.telegram.org");
                    } finally {
                        notifier.stop();
                    }
                });
    }

    @Test
    void envVarsEnableNotifier() {
        ApplicationContextRunner runner = new ApplicationContextRunner()
                .withInitializer(new ConfigDataApplicationContextInitializer())
                .withUserConfiguration(PropsConfig.class);
        runner.withSystemProperties("TELEGRAM_BOT_TOKEN=t", "TELEGRAM_CHAT_ID=1")
                .run(c -> assertThat(c.getBean(TelegramProperties.class).enabled()).isTrue());
        runner.withSystemProperties("TELEGRAM_BOT_TOKEN=t", "TELEGRAM_CHAT_ID=")
                .run(c -> assertThat(c.getBean(TelegramProperties.class).enabled()).isFalse());
        runner.withSystemProperties("TELEGRAM_BOT_TOKEN=", "TELEGRAM_CHAT_ID=1")
                .run(c -> assertThat(c.getBean(TelegramProperties.class).enabled()).isFalse());
        runner.run(c -> assertThat(c.getBean(TelegramProperties.class).enabled()).isFalse());
    }

    @EnableConfigurationProperties(TelegramProperties.class)
    static class PropsConfig {}

    private static final class MutableClock extends Clock {
        private volatile Instant now = AT;

        void advance(Duration by) {
            now = now.plus(by);
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }
}
