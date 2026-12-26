package com.vajra.coreservice.testsupport;

import com.vajra.coreservice.connector.Candle;
import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Set;

/** An exchange with no data; tests override what they need. */
public class StubConnector implements ExchangeConnector {

    private final Venue venue;
    private final Set<String> symbols;

    public StubConnector(Venue venue, String... symbols) {
        this.venue = venue;
        this.symbols = Set.of(symbols);
    }

    @Override
    public Venue venue() {
        return venue;
    }

    @Override
    public Set<String> symbols() {
        return symbols;
    }

    @Override
    public Duration maxCandleWindow() {
        return Duration.ofMinutes(2000);
    }

    @Override
    public Duration quoteInterval() {
        return Duration.ofSeconds(2);
    }

    @Override
    public List<Instrument> instruments() {
        return List.of();
    }

    @Override
    public List<Quote> quotes() {
        return List.of();
    }

    @Override
    public List<Candle> candles1m(String symbol, Instant from, Instant to) {
        return List.of();
    }
}
