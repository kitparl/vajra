package com.vajra.gatewaybff.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.reset;

import com.sun.net.httpserver.HttpServer;
import com.vajra.gatewaybff.TestDatabase;
import com.vajra.gatewaybff.auth.AuditEventRepository;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Kill-switch and resume forwarding against a real HTTP stub of risk. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class KillSwitchWriteApiIT {

    private static final String TOKEN = "risk-token-for-test";
    private static final String HALTED = "{\"halted\":true,\"flattened\":true,\"detail\":\"flattened 2 positions\"}";
    private static final Map<String, StubResponse> ROUTES = new ConcurrentHashMap<>();
    private static final List<Call> CALLS = new CopyOnWriteArrayList<>();
    private static final JsonMapper JSON = new JsonMapper();
    private static final HttpServer RISK = startRisk();

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("vajra.upstream.core-base-url", () -> "http://localhost:" + freePort());
        registry.add("vajra.upstream.risk-base-url", () -> "http://localhost:" + RISK.getAddress().getPort());
        registry.add("vajra.upstream.risk-api-token", () -> TOKEN);
        registry.add("vajra.upstream.timeout", () -> "PT1S");
        registry.add("vajra.alert.watch-interval", () -> "PT1H"); // keep the alert watcher out of the call counts
        registry.add("vajra.upstream.write-timeout", () -> "PT2S");
        registry.add("vajra.upstream.risk-write-timeout", () -> "PT4S");
    }

    @Value("${local.server.port}")
    int port;

    @Autowired
    JdbcTemplate jdbc;

    @MockitoSpyBean
    AuditEventRepository auditRepository;

    @BeforeEach
    void resetState() {
        reset(auditRepository);
        ROUTES.clear();
        CALLS.clear();
        jdbc.update("delete from audit_event");
    }

    @AfterAll
    static void stop() {
        RISK.stop(0);
    }

    @Test
    void killForwardsReasonWithUsernameAndToken() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(CALLS).hasSize(1);
        assertThat(CALLS.get(0).authorization()).isEqualTo("Bearer " + TOKEN);
        assertThat(reasonOf(CALLS.get(0))).isEqualTo("terminal (admin): panic");
    }

    @Test
    void missingReasonBecomesNoReasonGiven() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        for (HttpResponse<String> response : List.of(client.post("/api/v1/risk/kill", "{}"),
                client.post("/api/v1/risk/kill", "{\"reason\":\"   \"}"),
                client.post("/api/v1/risk/kill", "{\"reason\":null}"),
                client.postBare("/api/v1/risk/kill"),
                client.post("/api/v1/risk/kill", ""))) {
            assertThat(response.statusCode()).isEqualTo(200);
        }
        assertThat(CALLS).hasSize(5);
        assertThat(CALLS).allSatisfy(call -> assertThat(reasonOf(call)).isEqualTo("terminal (admin): no reason given"));
    }

    @Test
    void reasonIsTrimmedAndCappedAt200() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        client.post("/api/v1/risk/kill", "{\"reason\":\"  " + "X".repeat(500) + "  \"}");

        String sent = reasonOf(CALLS.get(0));
        assertThat(sent).hasSize(200).startsWith("terminal (admin): XXXX").doesNotContain("  ");
        assertThat(auditDetail("KILL_SWITCH_KILL")).contains(sent);
    }

    @Test
    void badBodyShapesAre400AndRiskNotCalled() throws Exception {
        Client client = loggedIn();

        for (String body : new String[] {"{\"reason\":\"x\",\"foo\":1}", "{\"reason\":\"a\",\"reason\":\"b\"}",
                "{\"reason\":{}}", "{\"reason\":[\"a\"]}", "[]", "{nope", "{\"reason\":\"a\"} {\"x\":1}"}) {
            assertThat(client.post("/api/v1/risk/kill", body).statusCode()).as(body).isEqualTo(400);
            assertThat(client.post("/api/v1/risk/resume", body).statusCode()).as(body).isEqualTo(400);
        }
        assertThat(CALLS).isEmpty();
        assertThat(jdbc.queryForObject("select count(*) from audit_event where kind like 'KILL_SWITCH_%'", Integer.class))
                .isZero();
    }

    @Test
    void nonStringReasonIs400() throws Exception {
        Client client = loggedIn();

        for (String body : new String[] {"{\"reason\":123}", "{\"reason\":true}", "{\"reason\":1.5}"}) {
            assertThat(client.post("/api/v1/risk/kill", body).statusCode()).as(body).isEqualTo(400);
            assertThat(client.post("/api/v1/risk/resume", body).statusCode()).as(body).isEqualTo(400);
        }
        assertThat(CALLS).isEmpty();
    }

    @Test
    void capDoesNotSplitEmoji() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        client.post("/api/v1/risk/kill", "{\"reason\":\"" + "X".repeat(181) + "\uD83D\uDE80 tail\"}");

        String sent = reasonOf(CALLS.get(0));
        assertThat(sent).hasSize(199).endsWith("X");
    }

    @Test
    void unknownKeyIs400() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"x\",\"flatten\":false}");

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(response.body()).contains("\"error\":\"BAD_REQUEST\"").contains("flatten");
        assertThat(CALLS).isEmpty();
    }

    @Test
    void oversizedBodyIs413() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"" + "A".repeat(17 * 1024) + "\"}");

        assertThat(response.statusCode()).isEqualTo(413);
        assertThat(response.body()).isEqualTo("{\"error\":\"PAYLOAD_TOO_LARGE\"}");
        assertThat(CALLS).isEmpty();
    }

    @Test
    void bodyWithNonJsonContentTypeIs415() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.postWithContentType("/api/v1/risk/kill", "{\"reason\":\"x\"}", "text/plain");

        assertThat(response.statusCode()).isEqualTo(415);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void killPassesRiskBodyThrough() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(JSON.readTree(response.body())).isEqualTo(JSON.readTree(HALTED));
    }

    @Test
    void riskValidationErrorPassesThrough() throws Exception {
        String error = "{\"error\":\"BAD_REQUEST\",\"message\":\"reason must not be blank\"}";
        stub("POST /api/v1/kill-switch", new StubResponse(400, error));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{}");

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(response.body()).isEqualTo(error);
        assertThat(auditDetail("KILL_SWITCH_KILL")).contains("\"status\": 400");
    }

    @Test
    void riskWriteUsesLongerTimeout() throws Exception {
        // 3 s is past the 2 s order write-timeout but inside the 4 s risk-write-timeout
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED, 3000));
        Client client = loggedIn();

        assertThat(client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}").statusCode()).isEqualTo(200);
    }

    @Test
    void riskDownGives503AndIsAudited() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(201, HALTED, 5000));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");

        assertThat(response.statusCode()).isEqualTo(503);
        assertThat(response.body()).isEqualTo("{\"error\":\"UPSTREAM_UNAVAILABLE\",\"upstream\":\"risk\"}");
        assertThat(CALLS).hasSize(1);
        assertThat(auditKeys("KILL_SWITCH_KILL")).containsExactlyInAnyOrder("username", "reason", "status");
        assertThat(auditDetail("KILL_SWITCH_KILL")).contains("\"status\": 503");
    }

    @Test
    void riskAuthRefusalAndServerErrorGive503() throws Exception {
        Client client = loggedIn();

        for (int status : new int[] {401, 403, 500}) {
            stub("POST /api/v1/kill-switch", new StubResponse(status, "{\"error\":\"x\"}"));
            HttpResponse<String> response = client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");
            assertThat(response.statusCode()).as("status " + status).isEqualTo(503);
            assertThat(response.body()).isEqualTo("{\"error\":\"UPSTREAM_UNAVAILABLE\",\"upstream\":\"risk\"}");
        }
        assertThat(CALLS).hasSize(3);
    }

    @Test
    void killWithoutCsrfIs403AndRiskNotCalled() throws Exception {
        Client client = loggedIn();

        assertThat(client.postNoCsrf("/api/v1/risk/kill", "{}").statusCode()).isEqualTo(403);
        assertThat(client.postNoCsrf("/api/v1/risk/resume", "{}").statusCode()).isEqualTo(403);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void killWithoutSessionIs401() throws Exception {
        Client anonymous = new Client(port);
        assertThat(anonymous.get("/api/v1/auth/csrf").statusCode()).isEqualTo(204);

        assertThat(anonymous.post("/api/v1/risk/kill", "{}").statusCode()).isEqualTo(401);
        assertThat(anonymous.post("/api/v1/risk/resume", "{}").statusCode()).isEqualTo(401);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void resumeForwarded() throws Exception {
        stub("POST /api/v1/kill-switch/resume", new StubResponse(200, "{\"halted\":false,\"flattened\":null,\"detail\":\"resumed\"}"));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/risk/resume", "{\"reason\":\"all clear\"}");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).contains("\"halted\":false");
        assertThat(CALLS.get(0).route()).isEqualTo("POST /api/v1/kill-switch/resume");
        assertThat(CALLS.get(0).authorization()).isEqualTo("Bearer " + TOKEN);
        assertThat(reasonOf(CALLS.get(0))).isEqualTo("terminal (admin): all clear");
        assertThat(auditKeys("KILL_SWITCH_RESUME")).containsExactlyInAnyOrder("username", "reason", "status", "halted");
    }

    @Test
    void killAuditedWithExactKeys() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        Client client = loggedIn();

        client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");

        assertThat(auditKeys("KILL_SWITCH_KILL"))
                .containsExactlyInAnyOrder("username", "reason", "status", "halted", "flattened");
        JsonNode detail = JSON.readTree(auditDetail("KILL_SWITCH_KILL"));
        assertThat(detail.get("username").asString()).isEqualTo("admin");
        assertThat(detail.get("reason").asString()).isEqualTo("terminal (admin): panic");
        assertThat(detail.get("status").asInt()).isEqualTo(200);
        assertThat(detail.get("halted").asBoolean()).isTrue();
        assertThat(detail.get("flattened").asBoolean()).isTrue();
    }

    @Test
    void auditFailureStillReturnsRiskAnswer() throws Exception {
        stub("POST /api/v1/kill-switch", new StubResponse(200, HALTED));
        stub("POST /api/v1/kill-switch/resume", new StubResponse(500, "{}"));
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("KILL_SWITCH_KILL"), any());
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("KILL_SWITCH_RESUME"), any());
        Client client = loggedIn();

        HttpResponse<String> kill = client.post("/api/v1/risk/kill", "{\"reason\":\"panic\"}");
        HttpResponse<String> resume = client.post("/api/v1/risk/resume", "{}");

        assertThat(kill.statusCode()).isEqualTo(200);
        assertThat(JSON.readTree(kill.body())).isEqualTo(JSON.readTree(HALTED));
        assertThat(resume.statusCode()).isEqualTo(503);
    }

    private static void stub(String route, StubResponse response) {
        ROUTES.put(route, response);
    }

    private static String reasonOf(Call call) {
        return JSON.readTree(call.body()).get("reason").asString();
    }

    private Collection<String> auditKeys(String kind) {
        return JSON.readTree(auditDetail(kind)).propertyNames();
    }

    private String auditDetail(String kind) {
        return jdbc.queryForObject("select detail::text from audit_event where kind = ?", String.class, kind);
    }

    private Client loggedIn() throws Exception {
        Client client = new Client(port);
        assertThat(client.get("/api/v1/auth/csrf").statusCode()).isEqualTo(204);
        assertThat(client.post("/api/v1/auth/login", "{\"username\":\"admin\",\"password\":\"correct-horse\"}")
                        .statusCode())
                .isEqualTo(204);
        return client;
    }

    record StubResponse(int status, String body, long delayMillis) {
        StubResponse(int status, String body) {
            this(status, body, 0);
        }
    }

    record Call(String route, String authorization, String body) {}

    private static int freePort() {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    private static HttpServer startRisk() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
            server.createContext("/", exchange -> {
                String route = exchange.getRequestMethod() + " " + exchange.getRequestURI().getPath();
                String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                CALLS.add(new Call(route, exchange.getRequestHeaders().getFirst("Authorization"), body));
                StubResponse stub = ROUTES.getOrDefault(route, new StubResponse(404, "{\"error\":\"NO_STUB\"}"));
                try {
                    Thread.sleep(stub.delayMillis());
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
                byte[] bytes = stub.body().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().add("Content-Type", "application/json");
                try {
                    exchange.sendResponseHeaders(stub.status(), bytes.length);
                    exchange.getResponseBody().write(bytes);
                } catch (IOException ignored) {
                    // client already timed out
                } finally {
                    exchange.close();
                }
            });
            server.setExecutor(java.util.concurrent.Executors.newCachedThreadPool());
            server.start();
            return server;
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    private static final class Client {
        private final HttpClient http = HttpClient.newHttpClient();
        private final Map<String, String> cookies = new LinkedHashMap<>();
        private final int port;

        Client(int port) {
            this.port = port;
        }

        HttpResponse<String> get(String path) throws Exception {
            return send(builder(path).GET());
        }

        HttpResponse<String> post(String path, String body) throws Exception {
            return postWithContentType(path, body, "application/json");
        }

        HttpResponse<String> postWithContentType(String path, String body, String contentType) throws Exception {
            return send(builder(path)
                    .header("Content-Type", contentType)
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.ofString(body)));
        }

        HttpResponse<String> postBare(String path) throws Exception {
            return send(builder(path)
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.noBody()));
        }

        HttpResponse<String> postNoCsrf(String path, String body) throws Exception {
            return send(builder(path)
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(body)));
        }

        private HttpRequest.Builder builder(String path) {
            HttpRequest.Builder request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path));
            if (!cookies.isEmpty()) {
                StringBuilder header = new StringBuilder();
                cookies.forEach((k, v) -> header.append(header.isEmpty() ? "" : "; ").append(k).append('=').append(v));
                request.header("Cookie", header.toString());
            }
            return request;
        }

        private HttpResponse<String> send(HttpRequest.Builder request) throws Exception {
            HttpResponse<String> response = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            for (String header : response.headers().allValues("Set-Cookie")) {
                String pair = header.substring(0, header.indexOf(';') < 0 ? header.length() : header.indexOf(';'));
                int eq = pair.indexOf('=');
                String value = pair.substring(eq + 1);
                if (value.isEmpty()) {
                    cookies.remove(pair.substring(0, eq));
                } else {
                    cookies.put(pair.substring(0, eq), value);
                }
            }
            return response;
        }
    }
}
