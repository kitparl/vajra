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
import java.util.ArrayDeque;
import java.util.List;
import java.util.Map;
import java.util.Queue;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ConcurrentLinkedQueue;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

/** Order write forwarding against a real HTTP stub of core. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class OrderWriteApiIT {

    private static final Map<String, Queue<StubResponse>> ROUTES = new ConcurrentHashMap<>();
    private static final List<Call> CALLS = new CopyOnWriteArrayList<>();
    private static final HttpServer CORE = startCore();
    private static final String ORDER = "{\"symbol\":\"BTCUSD\",\"side\":\"BUY\",\"type\":\"LIMIT\",\"size\":2,"
            + "\"limitPrice\":\"99999.5\",\"timeInForce\":\"GTC\",\"reduceOnly\":false}";

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("vajra.upstream.core-base-url", () -> "http://localhost:" + CORE.getAddress().getPort());
        registry.add("vajra.upstream.risk-base-url", () -> "http://localhost:" + freePort());
        registry.add("vajra.upstream.risk-api-token", () -> "risk-token-for-test");
        registry.add("vajra.upstream.timeout", () -> "PT1S");
        registry.add("vajra.upstream.write-timeout", () -> "PT2S");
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
        CORE.stop(0);
    }

    @Test
    void placeForwardsKeyAndBodyVerbatim() throws Exception {
        String key = UUID.randomUUID().toString();
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\",\"state\":\"NEW\"}"));
        Client client = loggedIn();

        HttpResponse<String> response = client.place(key, ORDER);

        assertThat(response.statusCode()).isEqualTo(201);
        assertThat(response.body()).isEqualTo("{\"id\":\"o-1\",\"state\":\"NEW\"}");
        assertThat(CALLS).hasSize(1);
        assertThat(CALLS.get(0).idempotencyKey()).isEqualTo(key);
        assertThat(CALLS.get(0).body()).isEqualTo(ORDER);
    }

    @Test
    void missingOrBadKeyIs400AndCoreNotCalled() throws Exception {
        Client client = loggedIn();

        for (String key : new String[] {null, "", "  ", "not-a-uuid"}) {
            HttpResponse<String> response = client.place(key, ORDER);
            assertThat(response.statusCode()).as("key=" + key).isEqualTo(400);
            assertThat(response.body()).contains("\"error\":\"BAD_REQUEST\"").contains("\"detail\"");
        }
        assertThat(CALLS).isEmpty();
        assertThat(auditRows()).isZero();
    }

    @Test
    void venueInBodyIs400() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> venue = client.place(UUID.randomUUID().toString(), ORDER.replace("{", "{\"venue\":\"DELTA\","));
        HttpResponse<String> unknown = client.place(UUID.randomUUID().toString(), ORDER.replace("{", "{\"foo\":1,"));
        HttpResponse<String> array = client.place(UUID.randomUUID().toString(), "[]");
        HttpResponse<String> garbage = client.place(UUID.randomUUID().toString(), "{nope");

        assertThat(venue.statusCode()).isEqualTo(400);
        assertThat(venue.body()).contains("\"error\":\"BAD_REQUEST\"").contains("venue");
        assertThat(unknown.statusCode()).isEqualTo(400);
        assertThat(array.statusCode()).isEqualTo(400);
        assertThat(garbage.statusCode()).isEqualTo(400);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void sameKeyReturnsExistingOrder() throws Exception {
        String key = UUID.randomUUID().toString();
        stub("POST /api/v1/orders",
                new StubResponse(201, "{\"id\":\"o-1\",\"state\":\"NEW\"}"),
                new StubResponse(200, "{\"id\":\"o-1\",\"state\":\"NEW\"}"));
        Client client = loggedIn();

        assertThat(client.place(key, ORDER).statusCode()).isEqualTo(201);
        assertThat(client.place(key, ORDER).statusCode()).isEqualTo(200);
        assertThat(CALLS).extracting(Call::idempotencyKey).containsExactly(key, key);
    }

    @Test
    void coreValidationErrorPassesThrough() throws Exception {
        String error = "{\"error\":\"BAD_REQUEST\",\"message\":\"size must be at least 1\"}";
        stub("POST /api/v1/orders", new StubResponse(400, error));
        Client client = loggedIn();

        HttpResponse<String> response =
                client.place(UUID.randomUUID().toString(), ORDER.replace("\"size\":2", "\"size\":0"));

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(response.body()).isEqualTo(error);
        assertThat(CALLS).hasSize(1);
    }

    @Test
    void cancelForwardsAndPassesThrough() throws Exception {
        UUID id = UUID.randomUUID();
        stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(200, "{\"id\":\"" + id + "\",\"state\":\"CANCELLED\"}"));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/orders/" + id + "/cancel", "");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).contains("CANCELLED");
    }

    @Test
    void cancelConflictPassesThrough() throws Exception {
        UUID id = UUID.randomUUID();
        String error = "{\"error\":\"CONFLICT\",\"message\":\"order is not cancellable\"}";
        stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(409, error));
        Client client = loggedIn();

        HttpResponse<String> response = client.post("/api/v1/orders/" + id + "/cancel", "");

        assertThat(response.statusCode()).isEqualTo(409);
        assertThat(response.body()).isEqualTo(error);
    }

    @Test
    void writeTimeoutGives503AndIsAuditedWithoutRetry() throws Exception {
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\"}", 3000));
        Client client = loggedIn();

        HttpResponse<String> response = client.place(UUID.randomUUID().toString(), ORDER);

        assertThat(response.statusCode()).isEqualTo(503);
        assertThat(response.body()).isEqualTo("{\"error\":\"UPSTREAM_UNAVAILABLE\",\"upstream\":\"core\"}");
        assertThat(CALLS).hasSize(1);
        assertThat(auditDetail("ORDER_SUBMIT")).contains("\"status\": 503");
    }

    @Test
    void writeWithoutCsrfIs403() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.postNoCsrf("/api/v1/orders", ORDER, UUID.randomUUID().toString());

        assertThat(response.statusCode()).isEqualTo(403);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void writeWithoutSessionIs401() throws Exception {
        Client anonymous = new Client(port);
        assertThat(anonymous.get("/api/v1/auth/csrf").statusCode()).isEqualTo(204);

        HttpResponse<String> place = anonymous.place(UUID.randomUUID().toString(), ORDER);
        HttpResponse<String> cancel = anonymous.post("/api/v1/orders/" + UUID.randomUUID() + "/cancel", "");

        assertThat(place.statusCode()).isEqualTo(401);
        assertThat(cancel.statusCode()).isEqualTo(401);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void orderSubmitAudited() throws Exception {
        String key = UUID.randomUUID().toString();
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\",\"state\":\"NEW\"}"));
        Client client = loggedIn();

        client.place(key, ORDER);

        String detail = auditDetail("ORDER_SUBMIT");
        assertThat(auditKeys("ORDER_SUBMIT")).containsExactlyInAnyOrder("username", "idempotencyKey", "symbol",
                "side", "type", "size", "status", "orderId", "state");
        assertThat(detail)
                .contains("\"username\": \"admin\"", "\"idempotencyKey\": \"" + key + "\"", "\"symbol\": \"BTCUSD\"",
                        "\"side\": \"BUY\"", "\"type\": \"LIMIT\"", "\"size\": \"2\"", "\"status\": 201",
                        "\"orderId\": \"o-1\"", "\"state\": \"NEW\"")
                .doesNotContain("99999.5")
                .doesNotContain("limitPrice");
    }

    @Test
    void auditedStringsAreCappedAt32Chars() throws Exception {
        String key = UUID.randomUUID().toString();
        stub("POST /api/v1/orders", new StubResponse(400, "{\"error\":\"bad\"}"));
        Client client = loggedIn();
        String longValue = "X".repeat(100);

        client.place(key, "{\"symbol\":\"" + longValue + "\",\"side\":\"" + longValue + "\",\"type\":\"" + longValue + "\",\"size\":1}");

        String detail = auditDetail("ORDER_SUBMIT");
        assertThat(detail).contains("\"symbol\": \"" + "X".repeat(32) + "\"", "\"side\": \"" + "X".repeat(32) + "\"",
                "\"type\": \"" + "X".repeat(32) + "\"").doesNotContain("X".repeat(33));
    }

    @Test
    void orderCancelAudited() throws Exception {
        UUID id = UUID.randomUUID();
        stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(409, "{\"error\":\"CONFLICT\"}"));
        Client client = loggedIn();

        client.post("/api/v1/orders/" + id + "/cancel", "");

        assertThat(auditKeys("ORDER_CANCEL")).containsExactlyInAnyOrder("username", "orderId", "status");
        assertThat(auditDetail("ORDER_CANCEL"))
                .contains("\"username\": \"admin\"", "\"orderId\": \"" + id + "\"", "\"status\": 409");
    }

    @Test
    void fillsForwarded() throws Exception {
        stub("GET /api/v1/fills?symbol=BTCUSD&from=a&to=b", new StubResponse(200, "[{\"id\":\"f-1\"}]"));
        Client client = loggedIn();

        HttpResponse<String> response = client.get("/api/v1/fills?symbol=BTCUSD&from=a&to=b");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.body()).isEqualTo("[{\"id\":\"f-1\"}]");
    }


    @Test
    void auditFailureStillReturnsCoreAnswer() throws Exception {
        UUID id = UUID.randomUUID();
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\",\"state\":\"NEW\"}"));
        stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(409, "{\"error\":\"CONFLICT\"}"));
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("ORDER_SUBMIT"), any());
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("ORDER_CANCEL"), any());
        Client client = loggedIn();

        HttpResponse<String> place = client.place(UUID.randomUUID().toString(), ORDER);
        HttpResponse<String> cancel = client.post("/api/v1/orders/" + id + "/cancel", "");

        assertThat(place.statusCode()).isEqualTo(201);
        assertThat(place.body()).isEqualTo("{\"id\":\"o-1\",\"state\":\"NEW\"}");
        assertThat(cancel.statusCode()).isEqualTo(409);
        assertThat(cancel.body()).isEqualTo("{\"error\":\"CONFLICT\"}");
    }

    @Test
    void auditFailureOnUnavailableStill503() throws Exception {
        stub("POST /api/v1/orders", new StubResponse(500, "{}"));
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("ORDER_SUBMIT"), any());
        doThrow(new IllegalStateException("audit down")).when(auditRepository).record(eq("ORDER_CANCEL"), any());
        Client client = loggedIn();

        assertThat(client.place(UUID.randomUUID().toString(), ORDER).statusCode()).isEqualTo(503);
    }

    @Test
    void writeUsesLongerTimeout() throws Exception {
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\"}", 1500));
        Client client = loggedIn();

        assertThat(client.place(UUID.randomUUID().toString(), ORDER).statusCode()).isEqualTo(201);
    }

    @Test
    void duplicateKeyIs400() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.place(UUID.randomUUID().toString(), ORDER.replace("{", "{\"size\":1,"));

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void nonScalarValueIs400() throws Exception {
        Client client = loggedIn();

        for (String body : new String[] {ORDER.replace("\"BTCUSD\"", "{}"), ORDER.replace("\"BUY\"", "[\"BUY\"]")}) {
            HttpResponse<String> response = client.place(UUID.randomUUID().toString(), body);
            assertThat(response.statusCode()).isEqualTo(400);
        }
        assertThat(CALLS).isEmpty();
    }

    @Test
    void bodyForwardedByteForByte() throws Exception {
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\"}"));
        Client client = loggedIn();
        String body = "{ \"symbol\":\"BTCUSD\",  \"side\":\"BUY\",\"type\":\"LIMIT\",\"size\":2,"
                + "\"limitPrice\":59834.123456789012345,\"timeInForce\":\"GTC\" }";

        assertThat(client.place(UUID.randomUUID().toString(), body).statusCode()).isEqualTo(201);

        assertThat(CALLS.get(0).body()).isEqualTo(body);
    }

    @Test
    void oversizedBodyRejected() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response =
                client.place(UUID.randomUUID().toString(), ORDER.replace("BTCUSD", "A".repeat(17 * 1024)));

        assertThat(response.statusCode()).isEqualTo(413);
        assertThat(response.body()).isEqualTo("{\"error\":\"PAYLOAD_TOO_LARGE\"}");
        assertThat(CALLS).isEmpty();
    }

    @Test
    void shortFormKeyIs400() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.place("1-1-1-1-1", ORDER);

        assertThat(response.statusCode()).isEqualTo(400);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void upperCaseKeyForwardedAsReceived() throws Exception {
        stub("POST /api/v1/orders", new StubResponse(201, "{\"id\":\"o-1\"}"));
        Client client = loggedIn();
        String key = UUID.randomUUID().toString().toUpperCase();

        client.place(key, ORDER);

        assertThat(CALLS.get(0).idempotencyKey()).isEqualTo(key);
    }

    @Test
    void cancelWithoutCsrfIs403() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.postNoCsrf("/api/v1/orders/" + UUID.randomUUID() + "/cancel", "", "x");

        assertThat(response.statusCode()).isEqualTo(403);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void cancelWithNonUuidIdIs400() throws Exception {
        Client client = loggedIn();

        assertThat(client.post("/api/v1/orders/not-a-uuid/cancel", "").statusCode()).isEqualTo(400);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void coreServerErrorAndAuthRefusalGive503() throws Exception {
        UUID id = UUID.randomUUID();
        Client client = loggedIn();

        for (int status : new int[] {500, 401, 403}) {
            stub("POST /api/v1/orders", new StubResponse(status, "{\"error\":\"x\"}"));
            stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(status, "{\"error\":\"x\"}"));
            HttpResponse<String> place = client.place(UUID.randomUUID().toString(), ORDER);
            HttpResponse<String> cancel = client.post("/api/v1/orders/" + id + "/cancel", "");
            assertThat(place.statusCode()).as("place " + status).isEqualTo(503);
            assertThat(cancel.statusCode()).as("cancel " + status).isEqualTo(503);
            assertThat(place.body()).isEqualTo("{\"error\":\"UPSTREAM_UNAVAILABLE\",\"upstream\":\"core\"}");
        }
    }

    @Test
    void trailingTokensAre400() throws Exception {
        Client client = loggedIn();

        for (String body : new String[] {ORDER + " {\"x\":1}", ORDER + " garbage", ORDER + ORDER}) {
            assertThat(client.place(UUID.randomUUID().toString(), body).statusCode()).isEqualTo(400);
        }
        assertThat(CALLS).isEmpty();
    }

    @Test
    void nonJsonContentTypeRejected() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> place = client.postWithContentType("/api/v1/orders", ORDER, "text/plain", UUID.randomUUID().toString());

        assertThat(place.statusCode()).isEqualTo(415);
        assertThat(CALLS).isEmpty();
    }

    @Test
    void cancelWithoutContentTypeWorks() throws Exception {
        UUID id = UUID.randomUUID();
        stub("POST /api/v1/orders/" + id + "/cancel", new StubResponse(200, "{\"id\":\"" + id + "\",\"state\":\"CANCELLED\"}"));
        Client client = loggedIn();

        HttpResponse<String> response = client.postBare("/api/v1/orders/" + id + "/cancel");

        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(CALLS).hasSize(1);
    }

    @Test
    void leadingBomNeverReachesCore() throws Exception {
        Client client = loggedIn();

        HttpResponse<String> response = client.place(UUID.randomUUID().toString(), "\uFEFF" + ORDER);

        assertThat(response.statusCode()).isIn(400, 415);
        assertThat(CALLS).isEmpty();
    }

    private static void stub(String route, StubResponse... responses) {
        ROUTES.put(route, new ConcurrentLinkedQueue<>(List.of(responses)));
    }

    private int auditRows() {
        return jdbc.queryForObject("select count(*) from audit_event where kind like 'ORDER_%'", Integer.class);
    }

    private java.util.Collection<String> auditKeys(String kind) throws Exception {
        return new tools.jackson.databind.json.JsonMapper()
                .readTree(auditDetail(kind))
                .propertyNames();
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

    record Call(String route, String idempotencyKey, String body) {}

    private static int freePort() {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    private static HttpServer startCore() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
            server.createContext("/", exchange -> {
                String route = exchange.getRequestMethod() + " " + exchange.getRequestURI().getPath()
                        + (exchange.getRequestURI().getQuery() == null ? "" : "?" + exchange.getRequestURI().getQuery());
                String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
                CALLS.add(new Call(route, exchange.getRequestHeaders().getFirst("Idempotency-Key"), body));
                Queue<StubResponse> queue = ROUTES.get(route);
                StubResponse stub = queue == null || queue.peek() == null
                        ? new StubResponse(404, "{\"error\":\"NO_STUB\"}")
                        : (queue.size() > 1 ? queue.poll() : queue.peek());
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
        private final Map<String, String> cookies = new java.util.LinkedHashMap<>();
        private final int port;

        Client(int port) {
            this.port = port;
        }

        HttpResponse<String> get(String path) throws Exception {
            return send(builder(path).GET());
        }

        HttpResponse<String> post(String path, String body) throws Exception {
            return send(builder(path)
                    .header("Content-Type", "application/json")
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.ofString(body)));
        }

        HttpResponse<String> place(String key, String body) throws Exception {
            HttpRequest.Builder request = builder("/api/v1/orders")
                    .header("Content-Type", "application/json")
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.ofString(body));
            if (key != null) {
                request.header("Idempotency-Key", key);
            }
            return send(request);
        }

        HttpResponse<String> postWithContentType(String path, String body, String contentType, String key) throws Exception {
            HttpRequest.Builder request = builder(path)
                    .header("Content-Type", contentType)
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.ofString(body));
            if (key != null) {
                request.header("Idempotency-Key", key);
            }
            return send(request);
        }

        HttpResponse<String> postBare(String path) throws Exception {
            return send(builder(path)
                    .header("X-XSRF-TOKEN", String.valueOf(cookies.get("XSRF-TOKEN")))
                    .POST(HttpRequest.BodyPublishers.noBody()));
        }

        HttpResponse<String> postNoCsrf(String path, String body, String key) throws Exception {
            return send(builder(path)
                    .header("Content-Type", "application/json")
                    .header("Idempotency-Key", key)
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
