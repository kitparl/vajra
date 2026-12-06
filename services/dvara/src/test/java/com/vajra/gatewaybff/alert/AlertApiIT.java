package com.vajra.gatewaybff.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.doThrow;

import com.sun.net.httpserver.HttpServer;
import com.vajra.gatewaybff.TestDatabase;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Alert store, REST endpoint and the always-on risk watcher against a real database and a stubbed risk-service. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(AlertApiIT.Recorder.class)
class AlertApiIT {

    @TestConfiguration
    static class Recorder {
        static final List<Alert> SEEN = new CopyOnWriteArrayList<>();

        @Bean
        AlertListener recordingListener() {
            return SEEN::add;
        }
    }

    private static final Map<String, String> RISK_ROUTES = new ConcurrentHashMap<>();
    private static final HttpServer RISK = stub(RISK_ROUTES);
    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("vajra.upstream.risk-base-url", () -> "http://localhost:" + RISK.getAddress().getPort());
        registry.add("vajra.upstream.timeout", () -> "PT1S");
        registry.add("vajra.alert.watch-interval", () -> "PT0.2S");
    }

    @Value("${local.server.port}")
    int port;

    @Autowired
    JdbcTemplate jdbc;

    @Autowired
    AlertService alerts;

    @MockitoSpyBean
    AlertRepository repository;

    @BeforeEach
    void reset() {
        RISK_ROUTES.clear();
        jdbc.update("delete from alert");
        Recorder.SEEN.clear();
    }

    @AfterAll
    static void stop() {
        RISK.stop(0);
        ((java.util.concurrent.ExecutorService) RISK.getExecutor()).shutdownNow();
    }

    @Test
    void alertsEndpointNeedsSession() throws Exception {
        assertThat(get(null, "/api/v1/alerts").statusCode()).isEqualTo(401);
    }

    @Test
    void alertsEndpointNewestFirstAndLimit() throws Exception {
        for (int i = 1; i <= 3; i++) {
            alerts.raise(Severity.WARN, "core", "CODE_" + i, "message " + i, Instant.parse("2026-12-05T10:00:00Z"));
        }
        String cookies = login();

        JsonNode all = MAPPER.readTree(get(cookies, "/api/v1/alerts").body());
        assertThat(all).hasSize(3);
        assertThat(all.get(0).get("code").asString()).isEqualTo("CODE_3");
        assertThat(all.get(2).get("code").asString()).isEqualTo("CODE_1");
        JsonNode first = all.get(0);
        assertThat(first.get("severity").asString()).isEqualTo("WARN");
        assertThat(first.get("source").asString()).isEqualTo("core");
        assertThat(first.get("message").asString()).isEqualTo("message 3");
        assertThat(first.get("occurredAt").asString()).isEqualTo("2026-12-05T10:00:00Z");
        assertThat(first.get("id").asLong()).isPositive();

        assertThat(MAPPER.readTree(get(cookies, "/api/v1/alerts?limit=2").body())).hasSize(2);
        assertThat(MAPPER.readTree(get(cookies, "/api/v1/alerts?limit=1").body()).get(0).get("code").asString())
                .isEqualTo("CODE_3");
        for (String bad : new String[] {"0", "201", "-1", "abc", ""}) {
            HttpResponse<String> response = get(cookies, "/api/v1/alerts?limit=" + bad);
            assertThat(response.statusCode()).as("limit=" + bad).isEqualTo(400);
            assertThat(response.body()).contains("\"error\":\"BAD_REQUEST\"");
        }
    }

    @Test
    void storeKeepsNewest1000() {
        for (int i = 1; i <= 1005; i++) {
            alerts.raise(Severity.INFO, "core", "C" + i, "m", Instant.parse("2026-12-05T10:00:00Z"));
        }

        Integer count = jdbc.queryForObject("select count(*) from alert", Integer.class);
        String oldest = jdbc.queryForObject("select code from alert order by id asc limit 1", String.class);
        String newest = jdbc.queryForObject("select code from alert order by id desc limit 1", String.class);
        assertThat(count).isEqualTo(1000);
        assertThat(oldest).isEqualTo("C6");
        assertThat(newest).isEqualTo("C1005");
    }

    @Test
    void retentionFailureStillStoresAndPushes() {
        doThrow(new IllegalStateException("retention down")).when(repository).trim();

        alerts.raise(Severity.WARN, "core", "RETAIN", "m", Instant.parse("2026-12-05T10:00:00Z"));

        assertThat(jdbc.queryForObject("select count(*) from alert where code = 'RETAIN'", Integer.class)).isEqualTo(1);
        assertThat(Recorder.SEEN).extracting(Alert::code).containsExactly("RETAIN");
    }

    @Test
    void redeliveredAlertStoredOnce() {
        Instant at = Instant.parse("2026-12-05T10:00:00Z");
        alerts.raise(Severity.WARN, "core", "DUP", "m", at, "evt-1");
        alerts.raise(Severity.WARN, "core", "DUP", "m", at, "evt-1");
        alerts.raise(Severity.WARN, "core", "DUP", "m", at, "evt-2");

        assertThat(jdbc.queryForObject("select count(*) from alert where code = 'DUP'", Integer.class)).isEqualTo(2);
        assertThat(Recorder.SEEN).hasSize(2);
    }

    @Test
    void watcherRunsWithNoClients() throws Exception {
        RISK_ROUTES.put("/api/v1/kill-switch", "{\"halted\":false,\"events\":[]}");
        RISK_ROUTES.put("/api/v1/rejections", "[]");
        Thread.sleep(600); // let the first poll record its marks

        RISK_ROUTES.put("/api/v1/kill-switch",
                "{\"halted\":true,\"events\":[{\"id\":1,\"action\":\"KILL\",\"reason\":\"manual\","
                        + "\"flattened\":true,\"at\":\"2026-12-05T10:00:00Z\"}]}");

        until(10, () -> jdbc.queryForObject(
                "select count(*) from alert where code = 'KILL_SWITCH_KILL'", Integer.class) >= 1);
        Thread.sleep(800);
        assertThat(jdbc.queryForObject("select count(*) from alert where code = 'KILL_SWITCH_KILL'", Integer.class))
                .isEqualTo(1);
        assertThat(jdbc.queryForObject("select message from alert where code = 'KILL_SWITCH_KILL'", String.class))
                .isEqualTo("Trading halted: manual");
    }

    private static void until(int seconds, BooleanSupplier condition) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds);
        while (!condition.getAsBoolean()) {
            if (System.nanoTime() > deadline) {
                throw new AssertionError("condition not met within " + seconds + "s");
            }
            Thread.sleep(100);
        }
    }

    private HttpResponse<String> get(String cookies, String path) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(uri(path)).GET();
        if (cookies != null) {
            request.header("Cookie", cookies);
        }
        return HttpClient.newHttpClient().send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private String login() throws Exception {
        HttpClient http = HttpClient.newHttpClient();
        Map<String, String> cookies = new LinkedHashMap<>();
        HttpResponse<String> csrf = http.send(
                HttpRequest.newBuilder(uri("/api/v1/auth/csrf")).GET().build(), HttpResponse.BodyHandlers.ofString());
        collect(csrf, cookies);
        HttpResponse<String> login = http.send(HttpRequest.newBuilder(uri("/api/v1/auth/login"))
                .header("Content-Type", "application/json")
                .header("Cookie", header(cookies))
                .header("X-XSRF-TOKEN", cookies.get("XSRF-TOKEN"))
                .POST(HttpRequest.BodyPublishers.ofString("{\"username\":\"admin\",\"password\":\"correct-horse\"}"))
                .build(), HttpResponse.BodyHandlers.ofString());
        assertThat(login.statusCode()).isEqualTo(204);
        collect(login, cookies);
        return header(cookies);
    }

    private static void collect(HttpResponse<?> response, Map<String, String> cookies) {
        for (String set : response.headers().allValues("Set-Cookie")) {
            String pair = set.substring(0, set.indexOf(';') < 0 ? set.length() : set.indexOf(';'));
            int eq = pair.indexOf('=');
            cookies.put(pair.substring(0, eq), pair.substring(eq + 1));
        }
    }

    private static String header(Map<String, String> cookies) {
        StringBuilder out = new StringBuilder();
        cookies.forEach((k, v) -> out.append(out.isEmpty() ? "" : "; ").append(k).append('=').append(v));
        return out.toString();
    }

    private URI uri(String path) {
        return URI.create("http://localhost:" + port + path);
    }

    private static HttpServer stub(Map<String, String> routes) {
        try (ServerSocket socket = new ServerSocket(0)) {
            HttpServer server = HttpServer.create(new InetSocketAddress("localhost", socket.getLocalPort()), 0);
            server.createContext("/", exchange -> {
                String body = routes.get(exchange.getRequestURI().getPath());
                byte[] bytes = (body == null ? "{\"error\":\"NO_STUB\"}" : body).getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().add("Content-Type", "application/json");
                exchange.sendResponseHeaders(body == null ? 404 : 200, bytes.length);
                exchange.getResponseBody().write(bytes);
                exchange.close();
            });
            server.setExecutor(java.util.concurrent.Executors.newCachedThreadPool());
            server.start();
            return server;
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }
}
