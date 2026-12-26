package com.vajra.coreservice.position;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.Optional;
import org.junit.jupiter.api.Test;

class StopLossTest {

    private static final Instant NOW = Instant.parse("2026-12-26T10:00:00Z");

    private final InstrumentRepository instruments = mock(InstrumentRepository.class);
    private final StopLoss stopLoss = new StopLoss(new StopLossProperties(new BigDecimal("0.10")), instruments);

    StopLossTest() {
        tick("0.5");
    }

    @Test
    void longStopsTenPercentBelowTheEntryAndShortTenPercentAbove() {
        assertThat(stopLoss.priceOf(position(1, "49000")).orElseThrow()).isEqualByComparingTo("44100");
        assertThat(stopLoss.priceOf(position(-1, "49000")).orElseThrow()).isEqualByComparingTo("53900");
    }

    @Test
    void theStopIsRoundedToTheTickSize() {
        assertThat(stopLoss.priceOf(position(1, "49001")).orElseThrow()).isEqualByComparingTo("44101");
        assertThat(stopLoss.priceOf(position(1, "49000.5")).orElseThrow()).isEqualByComparingTo("44100.5");
        assertThat(stopLoss.priceOf(position(1, "49002.5")).orElseThrow()).isEqualByComparingTo("44102.5");
        assertThat(stopLoss.priceOf(position(1, "49000.2")).orElseThrow()).isEqualByComparingTo("44100");
    }

    @Test
    void aFlatPositionHasNoStop() {
        assertThat(stopLoss.priceOf(position(0, "0"))).isEmpty();
        assertThat(stopLoss.reached(position(0, "0"), new BigDecimal("1"))).isFalse();
    }

    @Test
    void theStopIsReachedExactlyAtItsPriceAndNotOneTickBefore() {
        assertThat(reached(1, "44100.5")).isFalse();
        assertThat(reached(1, "44100")).isTrue();
        assertThat(reached(1, "40000")).isTrue();
        assertThat(reached(-1, "53899.5")).isFalse();
        assertThat(reached(-1, "53900")).isTrue();
        assertThat(reached(-1, "60000")).isTrue();
    }

    @Test
    void theDistanceMustBeBetweenZeroAndOne() {
        for (String wrong : new String[] {"0", "-0.1", "1", "10"}) {
            assertThatThrownBy(() -> new StopLossProperties(new BigDecimal(wrong)))
                    .isInstanceOf(IllegalArgumentException.class);
        }
        assertThatThrownBy(() -> new StopLossProperties(null)).isInstanceOf(IllegalArgumentException.class);
    }

    private boolean reached(long size, String mark) {
        return stopLoss.reached(position(size, "49000"), new BigDecimal(mark));
    }

    private void tick(String tickSize) {
        when(instruments.find(7)).thenReturn(Optional.of(new Instrument(Venue.DELTA_TESTNET, "BTCUSD", 84,
                "perpetual_futures", new BigDecimal("0.001"), new BigDecimal(tickSize), BigDecimal.ONE,
                BigDecimal.ZERO, BigDecimal.ZERO, true, NOW)));
    }

    private static Position position(long size, String avgEntry) {
        return new Position(Venue.PAPER, 7, "BTCUSD", size, new BigDecimal(avgEntry), BigDecimal.ZERO, BigDecimal.ZERO,
                NOW, 1);
    }
}
