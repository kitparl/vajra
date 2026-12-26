package com.vajra.coreservice.connector;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.client.ExpectedCount.manyTimes;
import static org.springframework.test.web.client.ExpectedCount.once;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.anything;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withStatus;

import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.testsupport.MutableClock;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

/** What every exchange must do, checked with its own recorded answers. A new exchange adds a subclass. */
public abstract class ExchangeConnectorContract {

    private static final Instant NOW = Instant.parse("2026-12-26T06:00:00Z");

    private final MutableClock clock = new MutableClock(NOW);
    private MockRestServiceServer server;
    private ExchangeConnector connector;

    protected abstract ExchangeConnector connector(RestClient.Builder builder, Clock clock);

    protected abstract void answerInstruments(MockRestServiceServer server);

    protected abstract void answerQuotes(MockRestServiceServer server);

    /** Candles of {@link #candleSymbol()} for {@code [candlesFrom, candlesTo]}. */
    protected abstract void answerCandles(MockRestServiceServer server);

    protected abstract void answerNoCandles(MockRestServiceServer server);

    protected abstract String candleSymbol();

    protected abstract Instant candlesFrom();

    protected abstract Instant candlesTo();

    /** How long the exchange pauses after a 429 without a hint. */
    protected abstract Duration defaultPause();

    @BeforeEach
    void connect() {
        RestClient.Builder builder = RestClient.builder();
        server = MockRestServiceServer.bindTo(builder).ignoreExpectOrder(true).build();
        connector = connector(builder, clock);
    }

    @Test
    void instrumentsAreCompleteAndOnItsVenue() {
        answerInstruments(server);

        List<Instrument> instruments = connector.instruments();

        assertThat(instruments).filteredOn(Instrument::tradingEnabled).extracting(Instrument::symbol)
                .containsExactlyInAnyOrderElementsOf(connector.symbols());
        assertThat(instruments).allSatisfy(i -> {
            assertThat(i.venue()).isEqualTo(connector.venue());
            assertThat(i.contractType()).isEqualTo("perpetual_futures");
            assertThat(i.contractValue()).isPositive();
            assertThat(i.tickSize()).isPositive();
            assertThat(i.minSize()).isPositive();
            assertThat(i.makerFee()).isNotNull();
            assertThat(i.takerFee()).isPositive();
            assertThat(i.updatedAt()).isEqualTo(NOW);
        });
    }

    @Test
    void quotesCoverItsSymbolsAndUseOurClock() {
        answerQuotes(server);

        List<Quote> quotes = connector.quotes();

        assertThat(quotes).extracting(Quote::symbol).containsAll(connector.symbols());
        assertThat(quotes).filteredOn(q -> connector.symbols().contains(q.symbol())).allSatisfy(q -> {
            assertThat(q.bestBid()).isPositive().isLessThanOrEqualTo(q.bestAsk());
            assertThat(q.markPrice()).isPositive();
            assertThat(q.venueTime()).isAfter(Instant.parse("2026-01-01T00:00:00Z"));
            assertThat(q.receivedAt()).isEqualTo(NOW);
        });
    }

    @Test
    void candlesAreAscendingFullMinutesInsideTheRange() {
        answerCandles(server);

        List<Candle> candles = connector.candles1m(candleSymbol(), candlesFrom(), candlesTo());

        assertThat(candles).isNotEmpty().allSatisfy(c -> {
            assertThat(c.symbol()).isEqualTo(candleSymbol());
            assertThat(c.openTime().getEpochSecond() % 60).isZero();
            assertThat(c.openTime()).isBetween(candlesFrom(), candlesTo());
            assertThat(c.low()).isPositive().isLessThanOrEqualTo(c.open().min(c.close()));
            assertThat(c.high()).isGreaterThanOrEqualTo(c.open().max(c.close()));
            assertThat(c.volume()).isGreaterThanOrEqualTo(BigDecimal.ZERO);
        });
        assertThat(candles).extracting(Candle::openTime).isSorted().doesNotHaveDuplicates();
    }

    @Test
    void noCandlesIsAnEmptyList() {
        answerNoCandles(server);

        assertThat(connector.candles1m(candleSymbol(), candlesFrom(), candlesTo())).isEmpty();
    }

    @Test
    void aServerErrorIsThrown() {
        server.expect(manyTimes(), anything()).andRespond(withServerError());

        assertThatThrownBy(connector::instruments).isInstanceOf(RuntimeException.class);
        assertThatThrownBy(connector::quotes).isInstanceOf(RuntimeException.class);
        assertThatThrownBy(() -> connector.candles1m(candleSymbol(), candlesFrom(), candlesTo()))
                .isInstanceOf(RuntimeException.class);
    }

    @Test
    void nothingIsAskedWhileRateLimited() {
        server.expect(once(), anything()).andRespond(withStatus(HttpStatus.TOO_MANY_REQUESTS));
        assertThatThrownBy(connector::quotes).isInstanceOf(RuntimeException.class);

        clock.advance(defaultPause().minusMillis(1));
        assertThatThrownBy(connector::quotes).isInstanceOf(RuntimeException.class).hasMessageContaining("paused");
        assertThatThrownBy(connector::instruments).isInstanceOf(RuntimeException.class).hasMessageContaining("paused");
        server.verify();

        server.reset();
        answerQuotes(server);
        clock.advance(Duration.ofMillis(1));
        assertThat(connector.quotes()).isNotEmpty();
    }

    @Test
    void describesItself() {
        assertThat(connector.symbols()).isNotEmpty();
        assertThat(connector.maxCandleWindow()).isPositive();
        // One failed poll must not make a quote older than QuoteCache.MAX_AGE (10 s).
        assertThat(connector.quoteInterval()).isPositive().isLessThan(Duration.ofSeconds(5));
    }

    protected static String fixture(String path) {
        try (InputStream in = ExchangeConnectorContract.class.getResourceAsStream(path)) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }
}
