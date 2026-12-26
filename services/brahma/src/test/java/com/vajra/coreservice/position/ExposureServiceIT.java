package com.vajra.coreservice.position;

import static org.assertj.core.api.Assertions.assertThat;

import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.oms.OrderRepository;
import com.vajra.coreservice.oms.OrderSource;
import com.vajra.coreservice.oms.OrderState;
import com.vajra.coreservice.oms.OrderType;
import com.vajra.coreservice.oms.Side;
import com.vajra.coreservice.oms.TimeInForce;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.EnumSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

/** One BTC contract is worth 50 USD here, one ETH contract 20 USD, one SOL contract 100 USD. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE, properties = "vajra.scheduling.enabled=false")
class ExposureServiceIT {

    private static final Instant START = Instant.parse("2026-12-26T12:00:00Z");

    @TestConfiguration
    static class ClockOverride {
        @Bean
        @Primary
        MutableClock testClock() {
            return new MutableClock(START);
        }
    }

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("RISK_API_TOKEN", () -> "test-risk-token");
        registry.add("CORE_INTERNAL_TOKEN", () -> "test-internal-token");
    }

    @Autowired
    ExposureService exposure;

    @Autowired
    OrderRepository orders;

    @Autowired
    PositionRepository positions;

    @Autowired
    InstrumentRepository instruments;

    @Autowired
    QuoteCache quotes;

    @Autowired
    MutableClock clock;

    @Autowired
    JdbcClient jdbc;

    @BeforeEach
    void resetData() {
        jdbc.sql("delete from orders").update();
        jdbc.sql("delete from position").update();
        clock.advance(Duration.between(clock.instant(), START));
        instruments.upsertAll(List.of(
                instrument("BTCUSD", 84, "0.001"), instrument("ETHUSD", 1699, "0.01"), instrument("SOLUSD", 92, "1")));
        mark("BTCUSD", "50000");
        mark("ETHUSD", "2000");
        mark("SOLUSD", "100");
    }

    @Test
    void nothingOpen() {
        assertExposure(newOrder("BTCUSD"), 0, 0, "50", "0");
    }

    @Test
    void longAndShortOfOtherSymbolsAddUp() {
        position("BTCUSD", 1);
        position("ETHUSD", -2);

        assertExposure(newOrder("SOLUSD"), 0, 0, "100", "90");
    }

    @Test
    void thePositionOfTheOrdersOwnSymbolIsNotInTheOthers() {
        position("BTCUSD", 3);

        assertExposure(newOrder("BTCUSD"), 0, 0, "50", "0");
    }

    @Test
    void theUnfilledPartOfRestingOrdersCounts() {
        open("BTCUSD", Side.BUY, 3, 1, OrderState.PARTIALLY_FILLED, false);
        open("BTCUSD", Side.SELL, 4, 0, OrderState.ACKED, false);

        assertExposure(newOrder("BTCUSD"), 2, 4, "50", "0");
    }

    @Test
    void anotherSymbolCountsWithTheWorseOfItsTwoSides() {
        open("ETHUSD", Side.BUY, 2, 0, OrderState.ACKED, false);
        open("ETHUSD", Side.SELL, 5, 0, OrderState.ACKED, false);
        assertExposure(newOrder("BTCUSD"), 0, 0, "50", "100");

        position("ETHUSD", 4); // 4 + 2 long, or 4 - 5 short
        assertExposure(newOrder("BTCUSD"), 0, 0, "50", "120");
    }

    @ParameterizedTest
    @EnumSource(OrderState.class)
    void everyOrderThatCanStillFillCounts(OrderState state) {
        open("BTCUSD", Side.BUY, 1, 0, state, false);

        assertExposure(newOrder("ETHUSD"), 0, 0, "20", state.isTerminal() ? "0" : "50");
    }

    @Test
    void reduceOnlyOrdersOtherVenuesAndTheOrderItselfDoNotCount() {
        open("ETHUSD", Side.SELL, 5, 0, OrderState.ACKED, true);
        Order elsewhere = order(Venue.DELTA_TESTNET, "ETHUSD", Side.BUY, 5, 0, OrderState.ACKED, false);
        orders.insert(elsewhere, "hash", null);
        positions.save(new Position(Venue.DELTA_TESTNET, id("ETHUSD"), "ETHUSD", 7, new BigDecimal("2000"),
                BigDecimal.ZERO, BigDecimal.ZERO, START, 0));
        Order self = open("BTCUSD", Side.BUY, 1, 0, OrderState.NEW, false);

        assertExposure(self, 0, 0, "50", "0");
    }

    @Test
    void aMissingPriceOfAnOpenSymbolIsUnknown() {
        position("ETHUSD", 1);
        clock.advance(QuoteCache.MAX_AGE.plusSeconds(1));
        mark("BTCUSD", "50000");

        Exposure found = exposure.around(newOrder("BTCUSD"));

        assertThat(found.contractUsd()).isEqualByComparingTo("50");
        assertThat(found.otherExposureUsd()).isNull();
    }

    @Test
    void aMissingPriceOfAFlatSymbolDoesNotMatter() {
        position("ETHUSD", 0);
        clock.advance(QuoteCache.MAX_AGE.plusSeconds(1));
        mark("BTCUSD", "50000");

        assertExposure(newOrder("BTCUSD"), 0, 0, "50", "0");
    }

    @Test
    void aMissingPriceOfTheOrdersOwnSymbolLeavesTheRestKnown() {
        position("ETHUSD", 1);
        open("BTCUSD", Side.BUY, 2, 0, OrderState.ACKED, false);
        clock.advance(QuoteCache.MAX_AGE.plusSeconds(1));
        mark("ETHUSD", "2000");

        Exposure found = exposure.around(newOrder("BTCUSD"));

        assertThat(found.openBuySize()).isEqualTo(2);
        assertThat(found.contractUsd()).isNull();
        assertThat(found.otherExposureUsd()).isEqualByComparingTo("20");
    }

    private void assertExposure(Order order, long buys, long sells, String contractUsd, String otherUsd) {
        Exposure found = exposure.around(order);
        assertThat(found.openBuySize()).isEqualTo(buys);
        assertThat(found.openSellSize()).isEqualTo(sells);
        assertThat(found.contractUsd()).isEqualByComparingTo(contractUsd);
        assertThat(found.otherExposureUsd()).isEqualByComparingTo(otherUsd);
    }

    private long id(String symbol) {
        return instruments.idOf(Venue.DELTA_TESTNET, symbol).orElseThrow();
    }

    private void position(String symbol, long size) {
        long version = positions.find(Venue.PAPER, id(symbol)).map(Position::version).orElse(0L);
        positions.save(new Position(Venue.PAPER, id(symbol), symbol, size,
                size == 0 ? BigDecimal.ZERO : new BigDecimal("1000"), BigDecimal.ZERO, BigDecimal.ZERO, START, version));
    }

    /** Not stored: the order that asks. */
    private Order newOrder(String symbol) {
        return order(Venue.PAPER, symbol, Side.BUY, 1, 0, OrderState.NEW, false);
    }

    private Order open(String symbol, Side side, long size, long filled, OrderState state, boolean reduceOnly) {
        Order order = order(Venue.PAPER, symbol, side, size, filled, state, reduceOnly);
        orders.insert(order, "hash", null);
        return order;
    }

    private Order order(Venue venue, String symbol, Side side, long size, long filled, OrderState state,
            boolean reduceOnly) {
        UUID id = UUID.randomUUID();
        return new Order(id, "c-" + id, "k-" + id, venue, id(symbol), symbol, side, OrderType.LIMIT, size,
                new BigDecimal("1000"), TimeInForce.GTC, reduceOnly, state, filled, null, BigDecimal.ZERO, null,
                OrderSource.MANUAL, null, START, START, 0);
    }

    private void mark(String symbol, String price) {
        BigDecimal p = new BigDecimal(price);
        quotes.put(new Quote(symbol, p, p, p, clock.instant(), clock.instant()));
    }

    private static Instrument instrument(String symbol, long productId, String contractValue) {
        return new Instrument(Venue.DELTA_TESTNET, symbol, productId, "perpetual_futures",
                new BigDecimal(contractValue), new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"),
                new BigDecimal("0.0005"), true, START);
    }
}
