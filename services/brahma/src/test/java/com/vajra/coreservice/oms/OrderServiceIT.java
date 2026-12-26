package com.vajra.coreservice.oms;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.vajra.contracts.common.v1.EventEnvelope;
import com.vajra.contracts.events.v1.AlertRaised;
import com.vajra.contracts.events.v1.AlertSeverity;
import com.vajra.coreservice.api.ApiException;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.TradingVenue;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.connector.VenueResult;
import com.vajra.coreservice.risk.RiskDecision;
import com.vajra.coreservice.connector.delta.DeltaTradingVenue;
import com.vajra.coreservice.connector.delta.DeltaFill;
import com.vajra.coreservice.connector.delta.DeltaOrder;
import com.vajra.coreservice.connector.delta.DeltaPrivateClient;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.position.Position;
import com.vajra.coreservice.position.PositionRepository;
import com.vajra.coreservice.position.PositionService;
import com.vajra.coreservice.risk.TradingStateRepository;
import com.vajra.coreservice.testsupport.ApprovingRiskGate;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.stream.IntStream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.context.annotation.Primary;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers
@SpringBootTest(properties = "vajra.scheduling.enabled=false")
@Import(OrderServiceIT.RiskOverride.class)
class OrderServiceIT {

    private static final String ETH = "ETH_USDC-PERPETUAL";

    @TestConfiguration
    static class RiskOverride {
        @Bean
        @Primary
        ApprovingRiskGate approvingRiskGate() {
            return new ApprovingRiskGate();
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
    OrderService orderService;

    @Autowired
    OpenOrderChecker matcher;

    @Autowired
    InstrumentRepository instruments;

    @Autowired
    PositionRepository positions;

    @Autowired
    PositionService positionService;

    @Autowired
    QuoteCache quotes;

    @Autowired
    Clock clock;

    @Autowired
    JdbcClient jdbc;

    @Autowired
    ApprovingRiskGate riskGate;

    @Autowired
    TradingStateRepository tradingState;

    long btcId;

    @BeforeEach
    void resetData() {
        for (String table : List.of("audit_event", "fill", "order_transition", "orders", "position")) {
            jdbc.sql("delete from " + table).update();
        }
        Instant now = clock.instant();
        tradingState.setHalted(false, null, now);
        riskGate.reset();
        instruments.upsertAll(List.of(
                instrument("BTCUSD", true, now),
                instrument("XRPUSD", false, now)));
        btcId = instruments.idOf(Venue.DELTA_TESTNET, "BTCUSD").orElseThrow();
        quote("50000", "50010", now);
    }

    @Test
    void marketBuyFillsAndUpdatesPosition() {
        PlaceOrderResult result = orderService.place(market("mkt-1", Side.BUY, 2));

        assertThat(result.created()).isTrue();
        Order order = result.order();
        assertThat(order.state()).isEqualTo(OrderState.FILLED);
        assertThat(order.venue()).isEqualTo(Venue.PAPER);
        assertThat(order.instrumentId()).isEqualTo(btcId);
        assertThat(order.clientOrderId()).isEqualTo(ClientOrderIds.fromKey("mkt-1"));
        assertThat(order.timeInForce()).isEqualTo(TimeInForce.IOC);
        assertThat(order.filledSize()).isEqualTo(2);
        assertThat(order.avgFillPrice()).isEqualByComparingTo("50010");
        assertThat(order.fees()).isEqualByComparingTo("0.050010");
        assertThat(states(order.id())).containsExactly(
                OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.ACKED, OrderState.FILLED);
        assertThat(fills(order.id())).hasSize(1);
        Position position = positions.find(Venue.PAPER, btcId).orElseThrow();
        assertThat(position.size()).isEqualTo(2);
        assertThat(position.avgEntryPrice()).isEqualByComparingTo("50010");
        assertThat(position.feesPaid()).isEqualByComparingTo("0.050010");
        assertThat(auditCount("order.updated")).isEqualTo(5);
        assertThat(auditCount("fill.created")).isEqualTo(1);
        assertThat(auditCount("position.updated")).isEqualTo(1);
    }

    @Test
    void riskDecisionIdIsStored() {
        Order order = orderService.place(market("rid-1", Side.BUY, 1)).order();

        assertThat(orderService.details(order.id()).orElseThrow().riskDecisionId())
                .isEqualTo(ApprovingRiskGate.DECISION_ID);
        assertThat(riskGate.calls()).isEqualTo(1);
    }

    @Test
    void failedRiskCheckRejectsAndRaisesAnAlert() {
        riskGate.answerWith(RiskDecision.reject(RiskDecision.RISK_CHECK_FAILED));

        Order order = orderService.place(market("rcf-1", Side.BUY, 1)).order();

        assertThat(order.state()).isEqualTo(OrderState.RISK_REJECTED);
        assertThat(order.reason()).isEqualTo("RISK_CHECK_FAILED");
        assertThat(fills(order.id())).isEmpty();
        assertThat(alertKeys()).containsExactly("RISK_CHECK_FAILED");
        AlertRaised alert = alerts().get(0);
        assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_WARN);
        assertThat(alert.getMessage()).contains(order.id().toString(), "BTCUSD", "BUY");
    }

    /** gateway-bff already alerts on a real veto (LIMIT_BREACH), so core must not alert a second time. */
    @Test
    void riskVetoRaisesNoCoreAlert() {
        riskGate.answerWith(new RiskDecision(false, "POSITION_LIMIT", ApprovingRiskGate.DECISION_ID));

        Order order = orderService.place(market("veto-1", Side.BUY, 1)).order();

        assertThat(order.reason()).isEqualTo("POSITION_LIMIT");
        assertThat(alertKeys()).isEmpty();
    }

    @Test
    void localHaltRejectsWithoutCallingRisk() {
        tradingState.setHalted(true, "kill switch", clock.instant());

        Order order = orderService.place(market("halt-1", Side.BUY, 1)).order();

        assertThat(order.state()).isEqualTo(OrderState.RISK_REJECTED);
        assertThat(order.reason()).isEqualTo("HALTED");
        assertThat(states(order.id())).containsExactly(OrderState.NEW, OrderState.RISK_REJECTED);
        assertThat(orderService.details(order.id()).orElseThrow().riskDecisionId()).isNull();
        assertThat(riskGate.calls()).isZero();
        assertThat(fills(order.id())).isEmpty();
    }

    @Test
    void localHaltRejectsReduceOnlyManualOrder() {
        orderService.place(market("halt-open", Side.BUY, 2));
        tradingState.setHalted(true, "kill switch", clock.instant());

        Order order = orderService.place(new OrderIntent("halt-ro", "BTCUSD", Side.SELL, OrderType.MARKET, 1, null,
                null, true, OrderSource.MANUAL, null)).order();

        assertThat(order.state()).isEqualTo(OrderState.RISK_REJECTED);
        assertThat(order.reason()).isEqualTo("HALTED");
    }

    @Test
    void killSwitchFlattenPassesLocalHalt() {
        orderService.place(market("flat-open", Side.BUY, 2));
        tradingState.setHalted(true, "kill switch", clock.instant());

        Order order = orderService.place(new OrderIntent("flat-1", "BTCUSD", Side.SELL, OrderType.MARKET, 2, null,
                null, true, OrderSource.KILL_SWITCH, null)).order();

        assertThat(order.state()).isEqualTo(OrderState.FILLED);
        assertThat(order.source()).isEqualTo(OrderSource.KILL_SWITCH);
        assertThat(riskGate.calls()).isEqualTo(2);
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isZero();
    }

    @Test
    void paperTradesAnotherExchangeWithItsOwnContractTickAndPrice() {
        long ethId = deribitEth();

        Order buy = orderService.place(ethMarket("eth-buy", Side.BUY)).order();

        assertThat(buy.state()).isEqualTo(OrderState.FILLED);
        assertThat(buy.venue()).isEqualTo(Venue.PAPER);
        assertThat(buy.instrumentId()).isEqualTo(ethId);
        assertThat(buy.avgFillPrice()).isEqualByComparingTo("1559.06");
        // 1 contract = 0.01 ETH, taker 0.05%.
        assertThat(buy.fees()).isEqualByComparingTo("0.0077953");
        // An open BTCUSD position next to it: each one is valued with its own contract.
        orderService.place(market("btc-buy", Side.BUY, 2));
        assertThat(positionService.views()).filteredOn(p -> p.symbol().equals(ETH)).singleElement()
                .satisfies(p -> assertThat(p.unrealizedPnl()).isEqualByComparingTo("0.0094"));
        assertThat(positionService.views()).filteredOn(p -> p.symbol().equals("BTCUSD")).singleElement()
                .satisfies(p -> assertThat(p.unrealizedPnl()).isEqualByComparingTo("-0.02"));

        Order sell = orderService.place(ethMarket("eth-sell", Side.SELL)).order();

        assertThat(sell.avgFillPrice()).isEqualByComparingTo("1559.05");
        Position flat = positions.find(Venue.PAPER, ethId).orElseThrow();
        assertThat(flat.size()).isZero();
        assertThat(flat.realizedPnl()).isEqualByComparingTo("-0.0001");
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isEqualTo(2);
    }

    @Test
    void limitUsesTheTickOfItsOwnExchange() {
        deribitEth();

        assertBadRequest(ethLimit("eth-tick-1", "1500.005"));
        // 0.01 is a full tick here, but not on BTCUSD (0.1).
        Order resting = orderService.place(ethLimit("eth-tick-2", "1500.01")).order();
        assertThat(resting.state()).isEqualTo(OrderState.ACKED);

        ethQuote("1500.00", "1500.01");
        matcher.run();

        assertThat(orderService.details(resting.id()).orElseThrow().order().state()).isEqualTo(OrderState.FILLED);
    }

    @Test
    void sameKeyReturnsSameOrder() {
        PlaceOrderResult first = orderService.place(market("same-1", Side.BUY, 1));
        PlaceOrderResult second = orderService.place(market("same-1", Side.BUY, 1));

        assertThat(second.created()).isFalse();
        assertThat(second.order().id()).isEqualTo(first.order().id());
        assertThat(second.order().state()).isEqualTo(OrderState.FILLED);
        assertThat(orderCount()).isEqualTo(1);
        assertThat(fills(first.order().id())).hasSize(1);
    }

    @Test
    void sameKeyDifferentBodyIsConflict() {
        orderService.place(market("diff-1", Side.BUY, 1));

        assertThatThrownBy(() -> orderService.place(market("diff-1", Side.BUY, 3)))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.status()).isEqualTo(HttpStatus.CONFLICT));
        assertThat(orderCount()).isEqualTo(1);
    }

    @Test
    void concurrentDuplicateKeysCreateOneOrder() throws Exception {
        int threads = 8;
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        try {
            Callable<UUID> task = () -> {
                start.await();
                return orderService.place(market("race-1", Side.BUY, 1)).order().id();
            };
            List<Future<UUID>> futures = IntStream.range(0, threads).mapToObj(i -> pool.submit(task)).toList();
            start.countDown();

            List<UUID> ids = futures.stream().map(OrderServiceIT::await).distinct().toList();

            assertThat(ids).hasSize(1);
            assertThat(orderCount()).isEqualTo(1);
            assertThat(fills(ids.get(0))).hasSize(1);
            assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isEqualTo(1);
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    void staleQuoteRejectsOrder() {
        quote("50000", "50010", clock.instant().minus(Duration.ofSeconds(60)));

        Order order = orderService.place(market("stale-1", Side.BUY, 1)).order();

        assertThat(order.state()).isEqualTo(OrderState.REJECTED);
        assertThat(order.reason()).isEqualTo("STALE_PRICE");
        assertThat(states(order.id())).containsExactly(
                OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.REJECTED);
        assertThat(fills(order.id())).isEmpty();
        assertThat(positions.find(Venue.PAPER, btcId)).isEmpty();
    }

    @Test
    void disabledInstrumentIsBadRequest() {
        assertBadRequest(new OrderIntent("dis-1", "XRPUSD", Side.BUY, OrderType.MARKET, 1, null, null, false,
                OrderSource.MANUAL, null));
        assertBadRequest(new OrderIntent("dis-2", "NOPEUSD", Side.BUY, OrderType.MARKET, 1, null, null, false,
                OrderSource.MANUAL, null));
        assertThat(orderCount()).isZero();
    }

    @Test
    void limitPriceOffTickIsBadRequest() {
        assertBadRequest(limit("tick-1", Side.BUY, 1, "50000.05", TimeInForce.GTC));
        assertBadRequest(limit("tick-2", Side.BUY, 1, null, TimeInForce.GTC));
        assertBadRequest(limit("tick-3", Side.BUY, 1, "0", TimeInForce.GTC));
        assertBadRequest(limit("tick-4", Side.BUY, 0, "50000", TimeInForce.GTC));
        assertBadRequest(new OrderIntent("tick-5", "BTCUSD", Side.BUY, OrderType.MARKET, 1, new BigDecimal("50000"),
                null, false, OrderSource.MANUAL, null));
        assertBadRequest(new OrderIntent("tick-6", "BTCUSD", Side.BUY, OrderType.MARKET, 1, null, TimeInForce.GTC,
                false, OrderSource.MANUAL, null));
        assertBadRequest(new OrderIntent("bad key!", "BTCUSD", Side.BUY, OrderType.MARKET, 1, null, null, false,
                OrderSource.MANUAL, null));
        assertThat(orderCount()).isZero();
    }

    @Test
    void limitWithoutTimeInForceDefaultsToGtc() {
        Order order = orderService.place(limit("gtc-1", Side.BUY, 1, "49900", null)).order();

        assertThat(order.timeInForce()).isEqualTo(TimeInForce.GTC);
        assertThat(order.state()).isEqualTo(OrderState.ACKED);
    }

    @Test
    void reduceOnlyCannotIncrease() {
        Order order = orderService.place(new OrderIntent("ro-1", "BTCUSD", Side.SELL, OrderType.MARKET, 1, null, null,
                true, OrderSource.MANUAL, null)).order();

        assertThat(order.state()).isEqualTo(OrderState.REJECTED);
        assertThat(order.reason()).isEqualTo("REDUCE_ONLY_WOULD_INCREASE");
        assertThat(states(order.id())).containsExactly(
                OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.REJECTED);
        assertThat(fills(order.id())).isEmpty();
    }

    @Test
    void reduceOnlyMayReduce() {
        orderService.place(market("ro-open", Side.BUY, 2));

        Order order = orderService.place(new OrderIntent("ro-close", "BTCUSD", Side.SELL, OrderType.MARKET, 1, null,
                null, true, OrderSource.MANUAL, null)).order();

        assertThat(order.state()).isEqualTo(OrderState.FILLED);
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isEqualTo(1);
    }

    @Test
    void paperReduceOnlyStillCancelledLocally() {
        restingReduceOnlyDoesNotFlipOnFill();
    }

    @Test
    void venueOnNonKillIntentIsRejected() {
        assertBadRequest(new OrderIntent("venue-1", "BTCUSD", Side.BUY, OrderType.MARKET, 1, null, null, false,
                OrderSource.MANUAL, null, Venue.DELTA_TESTNET));
        assertBadRequest(new OrderIntent("venue-2", "BTCUSD", Side.SELL, OrderType.MARKET, 1, null, null, false,
                OrderSource.KILL_SWITCH, null, Venue.PAPER));
        assertBadRequest(new OrderIntent("venue-3", "BTCUSD", Side.SELL, OrderType.MARKET, 1, null, null, false,
                OrderSource.STOP_LOSS, null, Venue.PAPER));
        assertThat(orderCount()).isZero();
    }

    @Test
    void restingReduceOnlyDoesNotFlipOnFill() {
        orderService.place(market("rof-open", Side.BUY, 1));
        Order resting = orderService.place(new OrderIntent("rof-rest", "BTCUSD", Side.SELL, OrderType.LIMIT, 1,
                new BigDecimal("51000"), TimeInForce.GTC, true, OrderSource.MANUAL, null)).order();
        assertThat(resting.state()).isEqualTo(OrderState.ACKED);
        orderService.place(market("rof-close", Side.SELL, 1));
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isZero();

        quote("51100", "51110", clock.instant());
        matcher.run();

        Order after = orderService.details(resting.id()).orElseThrow().order();
        assertThat(after.state()).isEqualTo(OrderState.CANCELLED);
        assertThat(after.reason()).isEqualTo("REDUCE_ONLY_WOULD_INCREASE");
        assertThat(states(resting.id())).endsWith(OrderState.ACKED, OrderState.CANCEL_REQUESTED, OrderState.CANCELLED);
        assertThat(fills(resting.id())).isEmpty();
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isZero();
    }

    @Test
    void restingLimitFillsWhenMatcherRuns() {
        Order resting = orderService.place(limit("rest-1", Side.BUY, 1, "49900", TimeInForce.GTC)).order();
        assertThat(resting.state()).isEqualTo(OrderState.ACKED);
        assertThat(fills(resting.id())).isEmpty();

        quote("49880", "49890", clock.instant());
        matcher.run();

        Order filled = orderService.details(resting.id()).orElseThrow().order();
        assertThat(filled.state()).isEqualTo(OrderState.FILLED);
        assertThat(filled.avgFillPrice()).isEqualByComparingTo("49900");
        List<Fill> fills = fills(resting.id());
        assertThat(fills).hasSize(1);
        assertThat(fills.get(0).liquidity()).isEqualTo("MAKER");
        assertThat(fills.get(0).fee()).isEqualByComparingTo("0.00998");
        assertThat(states(resting.id())).containsExactly(OrderState.NEW, OrderState.APPROVED, OrderState.SENT,
                OrderState.ACKED, OrderState.FILLED);
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isEqualTo(1);
    }

    @Test
    void staleRestingCheckDoesNotFillTwice() {
        Order resting = orderService.place(limit("twice-1", Side.BUY, 1, "49900", TimeInForce.GTC)).order();
        quote("49880", "49890", clock.instant());
        matcher.run();

        orderService.onRestingCheck(resting);

        assertThat(fills(resting.id())).hasSize(1);
        assertThat(positions.find(Venue.PAPER, btcId).orElseThrow().size()).isEqualTo(1);
        assertThat(auditCount("fill.created")).isEqualTo(1);
    }

    @Test
    void iocLimitExpires() {
        Order order = orderService.place(limit("ioc-1", Side.BUY, 1, "49900", TimeInForce.IOC)).order();

        assertThat(order.state()).isEqualTo(OrderState.EXPIRED);
        assertThat(states(order.id())).containsExactly(OrderState.NEW, OrderState.APPROVED, OrderState.SENT,
                OrderState.ACKED, OrderState.EXPIRED);
        assertThat(fills(order.id())).isEmpty();
    }

    @Test
    void cancelRestingOrder() {
        Order resting = orderService.place(limit("cxl-1", Side.BUY, 1, "49900", TimeInForce.GTC)).order();

        Order cancelled = orderService.cancel(resting.id());

        assertThat(cancelled.state()).isEqualTo(OrderState.CANCELLED);
        assertThat(states(resting.id())).containsExactly(OrderState.NEW, OrderState.APPROVED, OrderState.SENT,
                OrderState.ACKED, OrderState.CANCEL_REQUESTED, OrderState.CANCELLED);
        assertThat(auditCount("order.updated")).isEqualTo(6);
    }

    @Test
    void cancelAfterFillIsConflict() {
        Order filled = orderService.place(market("cxl-2", Side.BUY, 1)).order();

        assertThatThrownBy(() -> orderService.cancel(filled.id()))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.status()).isEqualTo(HttpStatus.CONFLICT));
        assertThat(orderService.details(filled.id()).orElseThrow().order().state()).isEqualTo(OrderState.FILLED);
    }

    @Test
    void cancelUnknownOrderIsNotFound() {
        assertThatThrownBy(() -> orderService.cancel(UUID.randomUUID()))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.status()).isEqualTo(HttpStatus.NOT_FOUND));
    }

    @Test
    void detailsAndListReturnStoredOrders() {
        Order filled = orderService.place(market("list-1", Side.BUY, 1)).order();
        Order resting = orderService.place(limit("list-2", Side.BUY, 1, "49900", TimeInForce.GTC)).order();

        OrderDetails details = orderService.details(filled.id()).orElseThrow();
        assertThat(details.transitions()).hasSize(5);
        assertThat(details.fills()).hasSize(1);
        assertThat(orderService.details(UUID.randomUUID())).isEmpty();
        assertThat(orderService.list(Optional.empty())).extracting(Order::id).contains(filled.id(), resting.id());
        assertThat(orderService.list(Optional.of(OrderState.ACKED))).extracting(Order::id).containsExactly(resting.id());
    }

    @Nested
    @TestPropertySource(properties = {
        "vajra.trading.mode=DELTA_TESTNET", "vajra.delta.api-key=fake-test-key", "vajra.delta.api-secret=fake-test-secret"
    })
    class DeltaTestnetMode {

        /** Replaces the signed client so the startup check never calls Delta. */
        @MockitoBean
        DeltaPrivateClient deltaPrivateClient;

        @Autowired
        OrderService deltaOrderService;

        /** An order for Delta must never carry a symbol that Delta does not know. */
        @Test
        void anotherExchangesSymbolIsRefusedBeforeAnythingIsStored() {
            deribitEth();

            assertThatThrownBy(() -> deltaOrderService.place(ethMarket("eth-delta", Side.BUY)))
                    .isInstanceOfSatisfying(ApiException.class, e -> {
                        assertThat(e.status()).isEqualTo(HttpStatus.BAD_REQUEST);
                        assertThat(e.getMessage()).isEqualTo(ETH + " can only be traded on PAPER in this mode");
                    });

            assertThat(orderCount()).isZero();
            verify(deltaPrivateClient, never()).placeOrder(any());
        }

        @Test
        void deltaTestnetModeRoutesOrdersToTheDeltaVenue() {
            when(deltaPrivateClient.placeOrder(any())).thenReturn(new DeltaOrder(
                    777L, ClientOrderIds.fromKey("delta-1"), "closed", 1, 0, new BigDecimal("50010"), new BigDecimal("0.02"), 1));
            when(deltaPrivateClient.fills(any())).thenReturn(List.of(new DeltaFill(
                    "delta-fill-1", 777L, 1, new BigDecimal("50010"), new BigDecimal("0.02"), "taker", clock.instant())));

            Order order = deltaOrderService.place(market("delta-1", Side.BUY, 1)).order();

            assertThat(order.venue()).isEqualTo(Venue.DELTA_TESTNET);
            assertThat(order.state()).isEqualTo(OrderState.FILLED);
            assertThat(order.venueOrderId()).isEqualTo("777");
            assertThat(states(order.id())).containsExactly(
                    OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.ACKED, OrderState.FILLED);
            assertThat(fills(order.id())).hasSize(1);
            assertThat(fills(order.id()).get(0).liquidity()).isEqualTo("TAKER");
            assertThat(positions.find(Venue.DELTA_TESTNET, btcId).orElseThrow().size()).isEqualTo(1);
            assertThat(positions.find(Venue.PAPER, btcId)).isEmpty();
        }
    }

    @Nested
    class ThrowingVenue {

        @MockitoBean
        TradingVenue venue;

        @Autowired
        OrderService throwingOrderService;

        @Test
        void venueExceptionMarksUnknown() {
            when(venue.venue()).thenReturn(Venue.PAPER);
            when(venue.place(any(), any())).thenThrow(new IllegalStateException("connection reset"));

            Order order = throwingOrderService.place(market("unk-1", Side.BUY, 1)).order();

            assertThat(order.state()).isEqualTo(OrderState.UNKNOWN);
            assertThat(states(order.id())).containsExactly(
                    OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.UNKNOWN);
            assertThat(fills(order.id())).isEmpty();
            assertThat(positions.find(Venue.PAPER, btcId)).isEmpty();
        }

        @Test
        void orderToUnknownRaisesCritical() {
            when(venue.venue()).thenReturn(Venue.PAPER);
            when(venue.place(any(), any())).thenThrow(new IllegalStateException("connection reset"));

            Order order = throwingOrderService.place(market("unk-2", Side.BUY, 1)).order();

            assertThat(alertKeys()).containsExactly("ORDER_STUCK_UNKNOWN");
            AlertRaised alert = alerts().get(0);
            assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_CRITICAL);
            assertThat(alert.getSource()).isEqualTo("core");
            assertThat(alert.getMessage()).contains(order.id().toString(), "BTCUSD", "PAPER");
        }
    }

    @Test
    void staleSignalRaisesAlert() {
        Order order = orderService.rejectWithoutRisk(market("stale-1", Side.BUY, 1), OrderService.STALE_SIGNAL).order();

        assertThat(alertKeys()).containsExactly("STALE_SIGNAL");
        AlertRaised alert = alerts().get(0);
        assertThat(alert.getSeverity()).isEqualTo(AlertSeverity.ALERT_SEVERITY_WARN);
        assertThat(alert.getSource()).isEqualTo("core");
        assertThat(alert.getMessage()).contains(order.id().toString(), "BTCUSD");
    }

    @Test
    void ordinaryRejectionRaisesNoAlert() {
        tradingState.setHalted(true, "kill switch", clock.instant());

        orderService.place(market("plain-reject", Side.BUY, 1));

        assertThat(alertKeys()).isEmpty();
    }

    @Nested
    class HaltBetweenApprovedAndSent {

        @MockitoBean
        TradingVenue venue;

        @MockitoBean
        ApprovingRiskGate haltingGate;

        @Test
        void orderApprovedBeforeHaltIsNotSentAfterHalt() {
            when(venue.venue()).thenReturn(Venue.PAPER);
            when(haltingGate.approve(any())).thenAnswer(inv -> {
                tradingState.setHalted(true, "halted mid-flight", clock.instant());
                return new RiskDecision(true, null, ApprovingRiskGate.DECISION_ID);
            });

            Order order = orderService.place(market("halt-mid", Side.BUY, 1)).order();

            assertThat(order.state()).isEqualTo(OrderState.REJECTED);
            assertThat(order.reason()).isEqualTo("HALTED");
            assertThat(states(order.id())).containsExactly(
                    OrderState.NEW, OrderState.APPROVED, OrderState.SENT, OrderState.REJECTED);
            verify(venue, never()).place(any(), any());
        }
    }

    @Nested
    @TestPropertySource(properties = {
        "vajra.trading.mode=DELTA_TESTNET", "vajra.delta.api-key=fake-test-key", "vajra.delta.api-secret=fake-test-secret"
    })
    @ExtendWith(OutputCaptureExtension.class)
    class ReduceOnlyOnRealVenue {

        @MockitoBean
        DeltaPrivateClient deltaPrivateClient;

        @MockitoBean
        DeltaTradingVenue deltaVenue;

        @Test
        void realVenueReduceOnlyFillIsRecordedAndLoggedNotCancelled(CapturedOutput output) {
            Order resting = restingReduceOnlyThenFlatten();

            orderService.onRestingCheck(resting);

            Order after = orderService.details(resting.id()).orElseThrow().order();
            assertThat(after.state()).isEqualTo(OrderState.FILLED);
            assertThat(fills(resting.id())).hasSize(1);
            assertThat(positions.find(Venue.DELTA_TESTNET, btcId).orElseThrow().size()).isEqualTo(-1);
            assertThat(output.getOut()).contains("local and venue disagree, recorded venue fill");
            verify(deltaVenue, never()).cancel(any());
        }

        private Order restingReduceOnlyThenFlatten() {
            when(deltaVenue.venue()).thenReturn(Venue.DELTA_TESTNET);
            when(deltaVenue.place(any(), any())).thenReturn(new VenueResult.Resting("v-ro"));
            when(deltaVenue.checkResting(any(), any())).thenReturn(Optional.of(
                    new VenueResult.Filled("v-ro", "f-ro", new BigDecimal("51000"), new BigDecimal("0.02"), "MAKER")));
            positions.save(new Position(Venue.DELTA_TESTNET, btcId, "BTCUSD", 1, new BigDecimal("50000"),
                    BigDecimal.ZERO, BigDecimal.ZERO, clock.instant(), 0));
            Order resting = orderService.place(new OrderIntent("ro-venue", "BTCUSD", Side.SELL, OrderType.LIMIT, 1,
                    new BigDecimal("51000"), TimeInForce.GTC, true, OrderSource.MANUAL, null)).order();
            assertThat(resting.state()).isEqualTo(OrderState.ACKED);
            Position current = positions.find(Venue.DELTA_TESTNET, btcId).orElseThrow();
            positions.save(new Position(current.venue(), current.instrumentId(), current.symbol(), 0,
                    current.avgEntryPrice(), current.realizedPnl(), current.feesPaid(), clock.instant(),
                    current.version()));
            return resting;
        }
    }

    private void assertBadRequest(OrderIntent intent) {
        assertThatThrownBy(() -> orderService.place(intent))
                .isInstanceOfSatisfying(ApiException.class, e -> assertThat(e.status()).isEqualTo(HttpStatus.BAD_REQUEST));
    }

    private void quote(String bid, String ask, Instant receivedAt) {
        quotes.put(new Quote("BTCUSD", new BigDecimal(bid), new BigDecimal(ask), new BigDecimal(bid), receivedAt,
                receivedAt));
    }

    /** ETH on Deribit with a fresh quote: 1559.05 / 1559.06, mark 1560. Returns the instrument id. */
    private long deribitEth() {
        instruments.upsertAll(List.of(new Instrument(Venue.DERIBIT_TESTNET, ETH, 125057, "perpetual_futures",
                new BigDecimal("0.01"), new BigDecimal("0.01"), BigDecimal.ONE, BigDecimal.ZERO, new BigDecimal("0.0005"),
                true, clock.instant())));
        ethQuote("1559.05", "1559.06");
        return instruments.idOf(Venue.DERIBIT_TESTNET, ETH).orElseThrow();
    }

    private void ethQuote(String bid, String ask) {
        Instant now = clock.instant();
        quotes.put(new Quote(ETH, new BigDecimal(bid), new BigDecimal(ask), new BigDecimal("1560"), now, now));
    }

    private static OrderIntent ethMarket(String key, Side side) {
        return new OrderIntent(key, ETH, side, OrderType.MARKET, 1, null, null, false, OrderSource.MANUAL, null);
    }

    private static OrderIntent ethLimit(String key, String price) {
        return new OrderIntent(key, ETH, Side.BUY, OrderType.LIMIT, 1, new BigDecimal(price), TimeInForce.GTC, false,
                OrderSource.MANUAL, null);
    }

    private List<OrderState> states(UUID orderId) {
        return orderService.details(orderId).orElseThrow().transitions().stream().map(OrderTransition::to).toList();
    }

    private List<Fill> fills(UUID orderId) {
        return orderService.details(orderId).orElseThrow().fills();
    }

    private List<String> alertKeys() {
        return jdbc.sql("select event_key from audit_event where event_type = 'alert.raised' order by occurred_at, id")
                .query(String.class).list();
    }

    private List<AlertRaised> alerts() {
        return jdbc.sql("select payload from audit_event where event_type = 'alert.raised' order by occurred_at, id")
                .query(byte[].class).list().stream().map(OrderServiceIT::alertOf).toList();
    }

    private static AlertRaised alertOf(byte[] envelopeBytes) {
        try {
            return EventEnvelope.parseFrom(envelopeBytes).getPayload().unpack(AlertRaised.class);
        } catch (com.google.protobuf.InvalidProtocolBufferException e) {
            throw new AssertionError(e);
        }
    }

    private long orderCount() {
        return jdbc.sql("select count(*) from orders").query(Long.class).single();
    }

    private long auditCount(String eventType) {
        return jdbc.sql("select count(*) from audit_event where event_type = :type")
                .param("type", eventType)
                .query(Long.class)
                .single();
    }

    private static OrderIntent market(String key, Side side, long size) {
        return new OrderIntent(key, "BTCUSD", side, OrderType.MARKET, size, null, null, false, OrderSource.MANUAL, null);
    }

    private static OrderIntent limit(String key, Side side, long size, String price, TimeInForce tif) {
        return new OrderIntent(key, "BTCUSD", side, OrderType.LIMIT, size, price == null ? null : new BigDecimal(price),
                tif, false, OrderSource.MANUAL, null);
    }

    private static Instrument instrument(String symbol, boolean enabled, Instant now) {
        return new Instrument(Venue.DELTA_TESTNET, symbol, symbol.hashCode(), "perpetual_futures",
                new BigDecimal("0.001"), new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"),
                new BigDecimal("0.0005"), enabled, now);
    }

    private static <T> T await(Future<T> future) {
        try {
            return future.get();
        } catch (Exception e) {
            throw new AssertionError(e);
        }
    }
}
