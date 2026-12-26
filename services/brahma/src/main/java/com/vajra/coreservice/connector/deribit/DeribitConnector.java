package com.vajra.coreservice.connector.deribit;

import com.vajra.coreservice.connector.Candle;
import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.connector.deribit.DeribitPublicClient.Chart;
import com.vajra.coreservice.connector.deribit.DeribitPublicClient.Ticker;
import com.vajra.coreservice.instrument.Instrument;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.IntStream;

/** Maps Deribit testnet data to the common model (0055). */
class DeribitConnector implements ExchangeConnector {

    /**
     * Size of one contract, the same as on Delta. Deribit's own (0.0001 of a coin) is so small that a paper trade within
     * the risk limits would mean nothing. Ours are whole multiples of it.
     */
    private static final Map<String, BigDecimal> CONTRACT_VALUES = Map.of(
            "BTC_USDC-PERPETUAL", new BigDecimal("0.001"),
            "ETH_USDC-PERPETUAL", new BigDecimal("0.01"));

    /** Deribit returns at most 5001 candles per call and drops the oldest ones beyond that. */
    private static final Duration MAX_CANDLE_WINDOW = Duration.ofMinutes(5000);

    /** One call per symbol: every 4 s is half of the 1 call per second that Deribit allows. */
    private static final Duration QUOTE_INTERVAL = Duration.ofSeconds(4);

    private final DeribitPublicClient client;
    private final Clock clock;

    DeribitConnector(DeribitPublicClient client, Clock clock) {
        this.client = client;
        this.clock = clock;
    }

    @Override
    public Venue venue() {
        return Venue.DERIBIT_TESTNET;
    }

    @Override
    public Set<String> symbols() {
        return CONTRACT_VALUES.keySet();
    }

    @Override
    public Duration maxCandleWindow() {
        return MAX_CANDLE_WINDOW;
    }

    @Override
    public Duration quoteInterval() {
        return QUOTE_INTERVAL;
    }

    @Override
    public List<Instrument> instruments() {
        return symbols().stream().map(this::instrument).toList();
    }

    @Override
    public List<Quote> quotes() {
        return symbols().stream().map(this::quote).toList();
    }

    @Override
    public List<Candle> candles1m(String symbol, Instant from, Instant to) {
        Chart chart = client.chart1m(symbol, from, to);
        return IntStream.range(0, chart.openMillis().size())
                .mapToObj(i -> new Candle(symbol, Instant.ofEpochMilli(chart.openMillis().get(i)), chart.open().get(i),
                        chart.high().get(i), chart.low().get(i), chart.close().get(i), chart.volume().get(i)))
                .toList();
    }

    private Instrument instrument(String symbol) {
        DeribitPublicClient.Instrument i = client.instrument(symbol);
        return new Instrument(venue(), symbol, i.id(), "perpetual_futures", CONTRACT_VALUES.get(symbol), i.tickSize(),
                BigDecimal.ONE, i.makerFee(), i.takerFee(), i.isOpen(), clock.instant());
    }

    private Quote quote(String symbol) {
        Ticker t = client.ticker(symbol);
        return new Quote(symbol, priceOrNull(t.bestBid()), priceOrNull(t.bestAsk()), t.markPrice(),
                Instant.ofEpochMilli(t.timestampMillis()), clock.instant());
    }

    /** An empty side of the book comes as 0 or is missing. */
    private static BigDecimal priceOrNull(BigDecimal price) {
        return price == null || price.signum() <= 0 ? null : price;
    }
}
