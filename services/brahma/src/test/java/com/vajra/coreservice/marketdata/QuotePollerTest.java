package com.vajra.coreservice.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;

import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.connector.delta.DeltaApiException;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.StubConnector;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;

class QuotePollerTest {

    private static final Instant T0 = Instant.parse("2026-11-21T10:00:00Z");
    private static final Duration MAX_AGE = Duration.ofSeconds(10);

    private final MutableClock clock = new MutableClock(T0);
    private final QuoteCache cache = new QuoteCache(clock);
    private final SwitchableConnector connector = new SwitchableConnector();
    private final QuotePoller poller = new QuotePoller(cache);

    @Test
    void keepsOnlyEnabledSymbols() {
        connector.quotes = List.of(QuoteCacheTest.quote("BTCUSD", T0), QuoteCacheTest.quote("ETHUSD", T0),
                QuoteCacheTest.quote("SOLUSD", T0));

        poller.poll(connector);

        assertThat(cache.fresh("BTCUSD", MAX_AGE)).isPresent();
        assertThat(cache.fresh("ETHUSD", MAX_AGE)).isPresent();
        assertThat(cache.fresh("SOLUSD", MAX_AGE)).isEmpty();
    }

    @Test
    void pollFailureKeepsLastQuoteAndDoesNotThrow() {
        connector.quotes = List.of(QuoteCacheTest.quote("BTCUSD", T0));
        poller.poll(connector);
        connector.failure = new DeltaApiException("down", false, null);
        clock.advance(Duration.ofSeconds(2));

        assertThatCode(() -> poller.poll(connector)).doesNotThrowAnyException();
        assertThat(cache.fresh("BTCUSD", MAX_AGE)).map(Quote::receivedAt).contains(T0);
    }

    private static final class SwitchableConnector extends StubConnector {
        List<Quote> quotes = List.of();
        RuntimeException failure;

        SwitchableConnector() {
            super(Venue.DELTA_TESTNET, "BTCUSD", "ETHUSD");
        }

        @Override
        public List<Quote> quotes() {
            if (failure != null) {
                throw failure;
            }
            return quotes;
        }
    }
}
