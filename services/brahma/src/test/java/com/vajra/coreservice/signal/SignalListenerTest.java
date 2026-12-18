package com.vajra.coreservice.signal;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.vajra.coreservice.api.ApiException;
import com.vajra.coreservice.oms.TradingMode;
import com.vajra.coreservice.oms.TradingProperties;
import com.vajra.coreservice.oms.OrderIntent;
import com.vajra.coreservice.oms.OrderService;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.oms.OrderSource;
import com.vajra.coreservice.oms.OrderState;
import com.vajra.coreservice.oms.OrderType;
import com.vajra.coreservice.oms.PlaceOrderResult;
import com.vajra.coreservice.oms.Side;
import com.vajra.coreservice.oms.TimeInForce;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.extension.ExtendWith;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.Test;
import org.springframework.kafka.support.Acknowledgment;

@ExtendWith(OutputCaptureExtension.class)
class SignalListenerTest {

    private static final Clock CLOCK = SignalMapperTest.CLOCK;

    private final OrderService orders = mock(OrderService.class);
    private final Acknowledgment ack = mock(Acknowledgment.class);
    private final SignalListener listener = listenerFor(TradingMode.PAPER);

    private SignalListener listenerFor(TradingMode mode) {
        return new SignalListener(new SignalMapper(CLOCK), orders, new SignalProperties(Duration.ofMinutes(5)),
                CLOCK, new TradingProperties(mode));
    }

    private static ConsumerRecord<String, byte[]> paperRecord() {
        var signal = SignalMapperTest.signal(SIGNAL_ID, "BTCUSD", "BUY", "MARKET", 1, CLOCK.instant())
                .toBuilder().setPaperOnly(true).build();
        return new ConsumerRecord<>("signal.generated", 0, 7L, "BTCUSD", SignalMapperTest.envelope(signal));
    }

    @Test
    void paperOnlyReplayCannotTradeOnTestnet() {
        when(orders.rejectWithoutRisk(any(), eq("PAPER_ONLY_SIGNAL")))
                .thenReturn(new PlaceOrderResult(order(OrderState.RISK_REJECTED), true));
        listenerFor(TradingMode.DELTA_TESTNET).onMessage(paperRecord(), ack);
        verify(orders, never()).place(any());
        verify(orders).rejectWithoutRisk(any(), eq("PAPER_ONLY_SIGNAL"));
        verify(ack).acknowledge();
    }

    @Test
    void paperOnlyUsesNormalOrderPathInPaper() {
        when(orders.place(any())).thenReturn(new PlaceOrderResult(order(OrderState.FILLED), true));
        listener.onMessage(paperRecord(), ack);
        verify(orders).place(any());
    }

    @Test
    void unflaggedSignalStillTradesOnTestnet() {
        when(orders.place(any())).thenReturn(new PlaceOrderResult(order(OrderState.FILLED), true));
        listenerFor(TradingMode.DELTA_TESTNET).onMessage(record(), ack);
        verify(orders).place(any());
    }

    @Test
    void retryableConflictIsNotAcknowledged() {
        ApiException transientConflict = ApiException.retryableConflict("order changed, retry");
        when(orders.place(any(OrderIntent.class))).thenThrow(transientConflict);

        assertThatThrownBy(() -> listener.onMessage(record(), ack)).isSameAs(transientConflict);
        verify(ack, never()).acknowledge();
    }

    @Test
    void duplicateKeyWithDifferentBodyIsSkippedAndAcknowledged() {
        when(orders.place(any(OrderIntent.class)))
                .thenThrow(ApiException.conflict("Idempotency-Key already used for a different order"));

        listener.onMessage(record(), ack);

        verify(ack).acknowledge();
    }

    @Test
    void unexpectedExceptionIsNotAcknowledged() {
        when(orders.place(any(OrderIntent.class))).thenThrow(new IllegalStateException("db down"));

        assertThat(org.junit.jupiter.api.Assertions.assertThrows(
                IllegalStateException.class, () -> listener.onMessage(record(), ack))).hasMessage("db down");
        verify(ack, never()).acknowledge();
    }

    @Test
    void duplicateWithStuckOrderIsLoggedAtErrorAndAcknowledged(CapturedOutput output) {
        Order stuck = order(OrderState.APPROVED);
        when(orders.place(any(OrderIntent.class))).thenReturn(new PlaceOrderResult(stuck, false));

        listener.onMessage(record(), ack);

        verify(ack).acknowledge();
        assertThat(output.getAll()).contains("ERROR")
                .contains("signal " + SIGNAL_ID + ": order " + stuck.id() + " stuck in APPROVED, not re-processed");
    }

    @Test
    void duplicateWithTerminalOrderIsAcknowledgedWithoutError(CapturedOutput output) {
        when(orders.place(any(OrderIntent.class))).thenReturn(new PlaceOrderResult(order(OrderState.FILLED), false));

        listener.onMessage(record(), ack);

        verify(ack).acknowledge();
        assertThat(output.getAll()).doesNotContain("ERROR").doesNotContain("stuck");
    }

    @Test
    void signalOlderThanMaxAgeIsRejectedWithoutPlacingAndLoggedAtWarn(CapturedOutput output) {
        Order rejected = order(OrderState.RISK_REJECTED);
        when(orders.rejectWithoutRisk(any(OrderIntent.class), eq(OrderService.STALE_SIGNAL)))
                .thenReturn(new PlaceOrderResult(rejected, true));

        listener.onMessage(record(CLOCK.instant().minus(Duration.ofMinutes(6))), ack);

        verify(orders, never()).place(any(OrderIntent.class));
        verify(ack).acknowledge();
        assertThat(output.getAll()).contains("WARN").contains("Stale signal " + SIGNAL_ID).contains("age PT6M");
    }

    @Test
    void staleRedeliveryOfFilledOrderLogsAlreadyPlaced(CapturedOutput output) {
        stubStaleResult(new PlaceOrderResult(order(OrderState.FILLED), false));

        listener.onMessage(record(CLOCK.instant().minus(Duration.ofMinutes(6))), ack);

        verify(ack).acknowledge();
        assertThat(output.getAll()).contains("already placed").doesNotContain("Stale signal");
    }

    @Test
    void staleRedeliveryOfStuckNewOrderLogsError(CapturedOutput output) {
        stubStaleResult(new PlaceOrderResult(order(OrderState.NEW), false));

        listener.onMessage(record(CLOCK.instant().minus(Duration.ofMinutes(6))), ack);

        verify(ack).acknowledge();
        assertThat(output.getAll()).contains("ERROR").contains("stuck in NEW").doesNotContain("Stale signal");
    }

    private void stubStaleResult(PlaceOrderResult result) {
        when(orders.rejectWithoutRisk(any(OrderIntent.class), eq(OrderService.STALE_SIGNAL))).thenReturn(result);
    }

    @Test
    void signalExactlyAtMaxAgeIsPlaced() {
        when(orders.place(any(OrderIntent.class))).thenReturn(new PlaceOrderResult(order(OrderState.FILLED), true));

        listener.onMessage(record(CLOCK.instant().minus(Duration.ofMinutes(5))), ack);

        verify(orders).place(any(OrderIntent.class));
        verify(orders, never()).rejectWithoutRisk(any(OrderIntent.class), any());
        verify(ack).acknowledge();
    }

    private static final String SIGNAL_ID = UUID.randomUUID().toString();

    private static Order order(OrderState state) {
        Instant now = Instant.parse("2026-11-22T10:00:00Z");
        return new Order(UUID.randomUUID(), "cid", "signal-" + SIGNAL_ID, Venue.PAPER, 1, "BTCUSD", Side.BUY,
                OrderType.MARKET, 1, null, TimeInForce.IOC, false, state, 0, null, BigDecimal.ZERO, null,
                OrderSource.SIGNAL, null, now, now, 0);
    }

    private static ConsumerRecord<String, byte[]> record() {
        return record(CLOCK.instant());
    }

    private static ConsumerRecord<String, byte[]> record(Instant generatedAt) {
        byte[] value = SignalMapperTest.envelope(
                SignalMapperTest.signal(SIGNAL_ID, "BTCUSD", "BUY", "MARKET", 1, generatedAt));
        return new ConsumerRecord<>("signal.generated", 0, 7L, "BTCUSD", value);
    }
}
