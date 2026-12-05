package com.vajra.coreservice.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.instrument.InstrumentService;
import com.vajra.coreservice.oms.Fill;
import com.vajra.coreservice.oms.FillRepository;
import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.oms.OrderRepository;
import com.vajra.coreservice.oms.OrderSource;
import com.vajra.coreservice.oms.OrderState;
import com.vajra.coreservice.oms.OrderType;
import com.vajra.coreservice.oms.Side;
import com.vajra.coreservice.oms.TimeInForce;
import com.vajra.coreservice.testsupport.HttpTestClient;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.net.http.HttpResponse;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "vajra.scheduling.enabled=false")
class FillApiIT {

    private static final Instant T0 = Instant.parse("2026-11-21T10:00:00Z");

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("RISK_API_TOKEN", () -> "test-risk-token");
        registry.add("CORE_INTERNAL_TOKEN", () -> "test-internal-token");
    }

    @MockitoBean
    ExchangeConnector connector;

    @Autowired
    InstrumentService instrumentService;

    @Autowired
    InstrumentRepository instruments;

    @Autowired
    OrderRepository orders;

    @Autowired
    FillRepository fills;

    @Autowired
    JdbcClient jdbc;

    @Value("${local.server.port}")
    int port;

    @BeforeEach
    void seed() {
        jdbc.sql("delete from fill").update();
        when(connector.venue()).thenReturn(Venue.DELTA_TESTNET);
        when(connector.instruments(any())).thenReturn(List.of(instrument("BTCUSD", 84), instrument("ETHUSD", 85)));
        instrumentService.refresh();
    }

    @Test
    void fillsListedNewestFirstWithStringDecimals() throws Exception {
        UUID order = order("BTCUSD", Side.BUY);
        Fill older = fill(order, "v-1", "59834.5", T0);
        Fill newer = fill(order, "v-2", "59840", T0.plusSeconds(60));

        JsonNode body = get("/api/v1/fills?symbol=BTCUSD&from=2026-11-21T00:00:00Z&to=2026-11-22T00:00:00Z");

        assertThat(body).hasSize(2);
        JsonNode first = body.get(0);
        assertThat(first.propertyNames()).containsExactlyInAnyOrder("fillId", "orderId", "venue", "symbol", "side", "size",
                "price", "fee", "filledAt");
        assertThat(first.get("fillId").asString()).isEqualTo(newer.id().toString());
        assertThat(first.get("orderId").asString()).isEqualTo(order.toString());
        assertThat(first.get("venue").asString()).isEqualTo("DELTA_TESTNET");
        assertThat(first.get("symbol").asString()).isEqualTo("BTCUSD");
        assertThat(first.get("side").asString()).isEqualTo("BUY");
        assertThat(first.get("size").isNumber()).isTrue();
        assertThat(first.get("size").asLong()).isEqualTo(3);
        assertThat(first.get("price").isString()).isTrue();
        assertThat(first.get("price").asString()).isEqualTo("59840");
        assertThat(first.get("fee").isString()).isTrue();
        assertThat(first.get("fee").asString()).isEqualTo("0.25");
        assertThat(Instant.parse(first.get("filledAt").asString())).isEqualTo(T0.plusSeconds(60));
        assertThat(body.get(1).get("fillId").asString()).isEqualTo(older.id().toString());
        assertThat(body.get(1).get("price").asString()).isEqualTo("59834.5");
    }

    @Test
    void fillsFilteredBySymbolAndWindow() throws Exception {
        UUID btc = order("BTCUSD", Side.SELL);
        UUID eth = order("ETHUSD", Side.BUY);
        fill(btc, "w-before", "1", T0.minusSeconds(1));
        Fill atFrom = fill(btc, "w-from", "2", T0);
        Fill inside = fill(btc, "w-inside", "3", T0.plusSeconds(30));
        fill(btc, "w-to", "4", T0.plusSeconds(60));
        fill(eth, "w-eth", "5", T0.plusSeconds(30));

        JsonNode body = get("/api/v1/fills?symbol=BTCUSD&from=2026-11-21T10:00:00Z&to=2026-11-21T10:01:00Z");

        assertThat(body).hasSize(2);
        assertThat(body.get(0).get("fillId").asString()).isEqualTo(inside.id().toString());
        assertThat(body.get(0).get("side").asString()).isEqualTo("SELL");
        assertThat(body.get(1).get("fillId").asString()).isEqualTo(atFrom.id().toString());
        assertThat(get("/api/v1/fills?symbol=NOPE&from=2026-11-21T10:00:00Z&to=2026-11-21T10:01:00Z")).isEmpty();
    }

    @Test
    void fillsCappedAt500() throws Exception {
        UUID order = order("BTCUSD", Side.BUY);
        for (int i = 0; i < 501; i++) {
            fill(order, "cap-" + i, "1", T0.plusSeconds(i));
        }

        JsonNode body = get("/api/v1/fills?symbol=BTCUSD&from=2026-11-21T00:00:00Z&to=2026-11-22T00:00:00Z");

        assertThat(body).hasSize(500);
        assertThat(Instant.parse(body.get(0).get("filledAt").asString())).isEqualTo(T0.plusSeconds(500));
    }

    @Test
    void fillsMissingParamIs400() throws Exception {
        for (String query : List.of("from=2026-11-21T00:00:00Z&to=2026-11-22T00:00:00Z", "symbol=BTCUSD&to=2026-11-22T00:00:00Z",
                "symbol=BTCUSD&from=2026-11-21T00:00:00Z")) {
            HttpResponse<String> response = HttpTestClient.get(port, "/api/v1/fills?" + query);
            assertThat(response.statusCode()).as(query).isEqualTo(400);
        }
    }

    @Test
    void fillsFromAfterToIs400() throws Exception {
        HttpResponse<String> after = HttpTestClient.get(port,
                "/api/v1/fills?symbol=BTCUSD&from=2026-11-22T00:00:00Z&to=2026-11-21T00:00:00Z");
        HttpResponse<String> equal = HttpTestClient.get(port,
                "/api/v1/fills?symbol=BTCUSD&from=2026-11-21T00:00:00Z&to=2026-11-21T00:00:00Z");

        assertThat(after.statusCode()).isEqualTo(400);
        assertThat(equal.statusCode()).isEqualTo(400);
    }

    private JsonNode get(String path) throws Exception {
        HttpResponse<String> response = HttpTestClient.get(port, path);
        assertThat(response.statusCode()).isEqualTo(200);
        JsonNode body = JsonMapper.builder().build().readTree(response.body());
        assertThat(body.isArray()).isTrue();
        return body;
    }

    private UUID order(String symbol, Side side) {
        long instrumentId = instruments.idOf(Venue.DELTA_TESTNET, symbol).orElseThrow();
        String clientOrderId = "fill-it-" + UUID.randomUUID();
        Order o = new Order(UUID.randomUUID(), clientOrderId, "key-" + clientOrderId, Venue.DELTA_TESTNET, instrumentId,
                symbol, side, OrderType.LIMIT, 5, new BigDecimal("100"), TimeInForce.GTC, false, OrderState.NEW, 0, null,
                BigDecimal.ZERO, null, OrderSource.MANUAL, null, T0, T0, 0);
        orders.insert(o, "hash", null);
        return o.id();
    }

    private Fill fill(UUID orderId, String venueFillId, String price, Instant at) {
        Fill f = new Fill(UUID.randomUUID(), orderId, Venue.DELTA_TESTNET, venueFillId, new BigDecimal(price), 3,
                new BigDecimal("0.25"), "taker", at);
        fills.insertIfNew(f);
        return f;
    }

    private static Instrument instrument(String symbol, long productId) {
        return new Instrument(Venue.DELTA_TESTNET, symbol, productId, "perpetual_futures", new BigDecimal("0.001"),
                new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"), new BigDecimal("0.0005"), true,
                Instant.parse("2026-11-21T10:00:00Z"));
    }
}
