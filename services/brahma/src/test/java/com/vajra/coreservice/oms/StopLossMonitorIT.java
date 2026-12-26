package com.vajra.coreservice.oms;

import static org.assertj.core.api.Assertions.assertThat;

import com.google.protobuf.InvalidProtocolBufferException;
import com.vajra.contracts.common.v1.EventEnvelope;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import com.vajra.coreservice.alert.AlertPublisher;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.position.Position;
import com.vajra.coreservice.position.PositionRepository;
import com.vajra.coreservice.position.StopLoss;
import com.vajra.coreservice.risk.RiskDecision;
import com.vajra.coreservice.risk.RiskGate;
import com.vajra.coreservice.risk.TradingStateRepository;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

/** Both positions start at 50000 (BTC) and 1000 (ETH), so the stops are 45000 and 900 long, 55000 and 1100 short. */
@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE, properties = "vajra.scheduling.enabled=false")
@Import(StopLossMonitorIT.Overrides.class)
class StopLossMonitorIT {

    private static final String BTC = "BTCUSD";
    private static final String ETH = "ETHUSD";

    /** Approves everything; stop orders can be refused, or something else can happen while they are being checked. */
    static class StopRiskGate implements RiskGate {

        private RiskDecision stopAnswer;
        private Runnable duringStopCheck;

        @Override
        public RiskDecision approve(Order order) {
            if (order.source() == OrderSource.STOP_LOSS) {
                duringStopCheck.run();
                return stopAnswer;
            }
            return approved();
        }

        void reset() {
            stopAnswer = approved();
            duringStopCheck = () -> { };
        }

        private static RiskDecision approved() {
            return new RiskDecision(true, null, UUID.randomUUID());
        }
    }

    @TestConfiguration
    static class Overrides {
        @Bean
        @Primary
        MutableClock testClock() {
            return new MutableClock(Instant.parse("2026-12-26T10:00:00Z"));
        }

        @Bean
        @Primary
        StopRiskGate stopRiskGate() {
            StopRiskGate gate = new StopRiskGate();
            gate.reset();
            return gate;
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
    StopLoss stopLoss;

    @Autowired
    PositionCloser closer;

    @Autowired
    OrderRepository orders;

    @Autowired
    AlertPublisher alerts;

    @Autowired
    OrderService orderService;

    @Autowired
    KillService killService;

    @Autowired
    PositionRepository positions;

    @Autowired
    InstrumentRepository instruments;

    @Autowired
    TradingStateRepository tradingState;

    @Autowired
    QuoteCache quotes;

    @Autowired
    MutableClock clock;

    @Autowired
    StopRiskGate riskGate;

    @Autowired
    JdbcClient jdbc;

    private StopLossMonitor monitor;

    @BeforeEach
    void resetData() {
        for (String table : List.of("audit_event", "fill", "order_transition", "orders", "position")) {
            jdbc.sql("delete from " + table).update();
        }
        clock.advance(Duration.ofHours(2)); // quotes and alerts of an earlier test are long gone
        riskGate.reset();
        tradingState.setHalted(false, null, clock.instant());
        instruments.upsertAll(List.of(instrument(BTC, 84, "0.001"), instrument(ETH, 1699, "0.01")));
        monitor = newMonitor();
    }

    @Test
    void aLongIsClosedAfterTenSecondsBeyondItsStopAndNotBefore() throws Exception {
        position(BTC, 1, "50000");

        beyondFor(9, BTC, "45000");
        assertThat(size(BTC)).isEqualTo(1);
        assertThat(stopOrders()).isEmpty();

        beyondFor(1, BTC, "44900");

        assertThat(size(BTC)).isZero();
        Order stop = stopOrders().getFirst();
        assertThat(stop.state()).isEqualTo(OrderState.FILLED);
        assertThat(stop.side()).isEqualTo(Side.SELL);
        assertThat(stop.type()).isEqualTo(OrderType.MARKET);
        assertThat(stop.reduceOnly()).isTrue();
        assertThat(stop.venue()).isEqualTo(Venue.PAPER);
        assertThat(stop.idempotencyKey()).startsWith("stop-");
        AlertRaised alert = onlyAlert();
        assertThat(alert.getCode()).isEqualTo("STOP_LOSS");
        assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_CRITICAL);
        assertThat(alert.getMessage()).isEqualTo("BTCUSD long 1 closed at 44900: stop 45000, entry 50000");
    }

    @Test
    void aShortIsClosedAboveItsStop() throws Exception {
        position(BTC, -2, "50000");

        beyondFor(20, BTC, "54999.9");
        assertThat(size(BTC)).isEqualTo(-2);

        beyondFor(11, BTC, "55000");

        assertThat(size(BTC)).isZero();
        assertThat(stopOrders()).singleElement().satisfies(o -> {
            assertThat(o.side()).isEqualTo(Side.BUY);
            assertThat(o.size()).isEqualTo(2);
        });
        assertThat(onlyAlert().getMessage()).isEqualTo("BTCUSD short 2 closed at 55000: stop 55000, entry 50000");
    }

    @Test
    void oneFalsePriceBetweenGoodOnesClosesNothing() {
        position(BTC, 1, "50000");

        for (int i = 0; i < 10; i++) {
            quoteAndRun(BTC, "50100");
            quoteAndRun(BTC, "1");
        }

        assertThat(size(BTC)).isEqualTo(1);
        assertThat(stopOrders()).isEmpty();
    }

    @Test
    void aFalsePriceThatIsNeverRefreshedClosesNothing() {
        position(BTC, 1, "50000");
        quote(BTC, "1");

        for (int i = 0; i < 30; i++) {
            monitor.run();
            clock.advance(Duration.ofSeconds(1));
        }

        assertThat(stopOrders()).isEmpty();
    }

    @Test
    void theTenSecondsStartAgainAfterAStaleQuote() {
        position(BTC, 1, "50000");
        beyondFor(8, BTC, "44000");
        clock.advance(QuoteCache.MAX_AGE.plusSeconds(1));
        monitor.run();

        beyondFor(9, BTC, "44000");
        assertThat(stopOrders()).isEmpty();

        beyondFor(2, BTC, "44000");
        assertThat(size(BTC)).isZero();
    }

    @Test
    void aPauseBetweenTwoPricesIsNotTenSecondsBeyondTheStop() {
        position(BTC, 1, "50000");
        quoteAndRun(BTC, "1");
        clock.advance(Duration.ofHours(3)); // the laptop slept, no check ran

        quoteAndRun(BTC, "1");

        assertThat(stopOrders()).isEmpty();
    }

    @Test
    void theTenSecondsStartAgainWhenThePositionChangesSide() {
        position(BTC, 1, "50000");
        beyondFor(9, BTC, "44000");

        position(BTC, -1, "40000");
        beyondFor(5, BTC, "44000");

        assertThat(size(BTC)).isEqualTo(-1);
        assertThat(stopOrders()).isEmpty();
    }

    @Test
    void onlyTheSymbolThatReachedItsStopIsTouched() {
        position(BTC, 3, "50000");
        position(ETH, 1, "1000");
        quote(BTC, "50000");
        quote(ETH, "1000");
        Order btcBuy = resting("btc-buy", BTC, "40000");
        Order ethBuy = resting("eth-buy", ETH, "800");

        for (int i = 0; i <= 10; i++) {
            quote(ETH, "1000");
            quoteAndRun(BTC, "44000");
        }

        assertThat(size(BTC)).isZero();
        assertThat(stopOrders()).singleElement().satisfies(o -> assertThat(o.size()).isEqualTo(3));
        assertThat(state(btcBuy)).isEqualTo(OrderState.CANCELLED);
        assertThat(size(ETH)).isEqualTo(1);
        assertThat(state(ethBuy)).isEqualTo(OrderState.ACKED);
    }

    @Test
    void aRefusedStopIsTriedAgainEveryTenSecondsWithOneAlert() throws Exception {
        position(BTC, 1, "50000");
        riskGate.stopAnswer = RiskDecision.reject(RiskDecision.RISK_CHECK_FAILED);

        beyondFor(25, BTC, "44000");

        List<Order> refused = stopOrders();
        assertThat(refused).hasSize(2).allMatch(o -> o.state() == OrderState.RISK_REJECTED);
        assertThat(Duration.between(refused.get(1).createdAt(), refused.get(0).createdAt())).isEqualTo(Duration.ofSeconds(10));
        AlertRaised alert = onlyAlert();
        assertThat(alert.getCode()).isEqualTo("STOP_LOSS_NOT_CLOSED");
        assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_CRITICAL);
        assertThat(alert.getMessage()).isEqualTo(
                "BTCUSD long 1 is beyond its stop 45000 but still open: RISK_CHECK_FAILED. Trying again every 10 seconds");

        riskGate.reset();
        beyondFor(10, BTC, "44000");

        assertThat(size(BTC)).isZero();
        assertThat(alerts()).extracting(AlertRaised::getCode).containsExactly("STOP_LOSS_NOT_CLOSED", "STOP_LOSS");
    }

    @Test
    void aPositionThatStaysOpenIsReportedAgainAfterAnHour() throws Exception {
        position(BTC, 1, "50000");
        riskGate.stopAnswer = RiskDecision.reject("ORDER_SIZE_LIMIT");
        beyondFor(15, BTC, "44000");
        clock.advance(Duration.ofMinutes(61));

        beyondFor(15, BTC, "44000");

        assertThat(alerts()).extracting(AlertRaised::getCode).containsExactly("STOP_LOSS_NOT_CLOSED", "STOP_LOSS_NOT_CLOSED");
    }

    @Test
    void aStopOrderWithoutAClearAnswerBlocksASecondOne() {
        position(BTC, 1, "50000");
        riskGate.stopAnswer = RiskDecision.reject("X");
        beyondFor(11, BTC, "44000");
        riskGate.reset();
        jdbc.sql("update orders set state = 'UNKNOWN'").update();

        beyondFor(25, BTC, "44000");
        assertThat(stopOrders()).hasSize(1);

        jdbc.sql("update orders set state = 'REJECTED'").update();
        beyondFor(1, BTC, "44000");
        assertThat(size(BTC)).isZero();
    }

    @Test
    void nothingHappensWhileHalted() {
        position(BTC, 1, "50000");
        tradingState.setHalted(true, "test", clock.instant());

        beyondFor(30, BTC, "44000");

        assertThat(size(BTC)).isEqualTo(1);
        assertThat(stopOrders()).isEmpty();
        assertThat(alertRows()).isZero();
    }

    @Test
    void aRestartStartsTheTenSecondsAgainAndThenCloses() {
        position(BTC, 1, "50000");
        beyondFor(9, BTC, "44000");

        monitor = newMonitor();
        beyondFor(9, BTC, "44000");
        assertThat(stopOrders()).isEmpty();

        beyondFor(2, BTC, "44000");
        assertThat(size(BTC)).isZero();
    }

    @Test
    void aSellAtTheSameMomentNeverMakesThePositionShort() {
        position(BTC, 1, "50000");
        riskGate.duringStopCheck = () -> orderService.place(new OrderIntent("sell-race", BTC, Side.SELL,
                OrderType.MARKET, 1, null, null, true, OrderSource.SIGNAL, UUID.randomUUID()));

        beyondFor(11, BTC, "44000");

        assertThat(size(BTC)).isZero();
        assertThat(stopOrders()).singleElement().satisfies(o -> assertThat(o.state()).isEqualTo(OrderState.REJECTED));
        assertThat(alertRows()).isZero();
    }

    @Test
    void theKillSwitchAtTheSameMomentNeverMakesThePositionShort() {
        position(BTC, 3, "50000");
        riskGate.duringStopCheck = () -> killService.kill("same moment");

        beyondFor(11, BTC, "44000");

        assertThat(size(BTC)).isZero();
        assertThat(stopOrders()).singleElement().satisfies(o -> assertThat(o.state()).isEqualTo(OrderState.REJECTED));
        assertThat(alertRows()).isZero();
    }

    @Test
    void aSymbolThatCanNoLongerBeTradedIsStillClosed() {
        position(BTC, 1, "50000");
        jdbc.sql("update instrument set trading_enabled = false where symbol = 'BTCUSD'").update();

        beyondFor(11, BTC, "44000");

        assertThat(size(BTC)).isZero();
    }

    /** A quote every second and a check on each; the first and the last are {@code seconds} apart. */
    private void beyondFor(int seconds, String symbol, String price) {
        for (int i = 0; i < seconds; i++) {
            quoteAndRun(symbol, price);
        }
        quote(symbol, price);
        monitor.run();
    }

    private void quoteAndRun(String symbol, String price) {
        quote(symbol, price);
        monitor.run();
        clock.advance(Duration.ofSeconds(1));
    }

    private void quote(String symbol, String price) {
        BigDecimal p = new BigDecimal(price);
        quotes.put(new Quote(symbol, p, p, p, clock.instant(), clock.instant()));
    }

    private void position(String symbol, long size, String avgEntry) {
        long id = instrumentId(symbol);
        long version = positions.find(Venue.PAPER, id).map(Position::version).orElse(0L);
        positions.save(new Position(Venue.PAPER, id, symbol, size, new BigDecimal(avgEntry), BigDecimal.ZERO,
                BigDecimal.ZERO, clock.instant(), version));
    }

    private Order resting(String key, String symbol, String price) {
        Order order = orderService.place(new OrderIntent(key, symbol, Side.BUY, OrderType.LIMIT, 1,
                new BigDecimal(price), TimeInForce.GTC, false, OrderSource.MANUAL, null)).order();
        assertThat(order.state()).isEqualTo(OrderState.ACKED);
        return order;
    }

    private OrderState state(Order order) {
        return orders.find(order.id()).orElseThrow().state();
    }

    /** Newest first. */
    private List<Order> stopOrders() {
        return orderService.list(Optional.empty()).stream().filter(o -> o.source() == OrderSource.STOP_LOSS).toList();
    }

    private long size(String symbol) {
        return positions.find(Venue.PAPER, instrumentId(symbol)).orElseThrow().size();
    }

    private long instrumentId(String symbol) {
        return instruments.idOf(Venue.DELTA_TESTNET, symbol).orElseThrow();
    }

    private int alertRows() {
        return jdbc.sql("select count(*) from audit_event where event_type = 'alert.raised'").query(Integer.class).single();
    }

    private AlertRaised onlyAlert() throws InvalidProtocolBufferException {
        assertThat(alerts()).hasSize(1);
        return alerts().getFirst();
    }

    private List<AlertRaised> alerts() throws InvalidProtocolBufferException {
        List<byte[]> payloads = jdbc.sql("select payload from audit_event where event_type = 'alert.raised' "
                + "order by occurred_at, id").query(byte[].class).list();
        List<AlertRaised> found = new ArrayList<>();
        for (byte[] payload : payloads) {
            found.add(EventEnvelope.parseFrom(payload).getPayload().unpack(AlertRaised.class));
        }
        return found;
    }

    private StopLossMonitor newMonitor() {
        return new StopLossMonitor(stopLoss, closer, orders, positions, tradingState, quotes, alerts, clock);
    }

    private Instrument instrument(String symbol, long productId, String contractValue) {
        return new Instrument(Venue.DELTA_TESTNET, symbol, productId, "perpetual_futures", new BigDecimal(contractValue),
                new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"), new BigDecimal("0.0005"), true,
                clock.instant());
    }
}
