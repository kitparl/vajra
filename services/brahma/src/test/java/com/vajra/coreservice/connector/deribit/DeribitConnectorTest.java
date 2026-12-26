package com.vajra.coreservice.connector.deribit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.vajra.coreservice.connector.Candle;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.testsupport.MutableClock;
import java.io.IOException;
import java.io.InputStream;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

class DeribitConnectorTest {

    private static final String BTC = "BTC_USDC-PERPETUAL";
    private static final String ETH = "ETH_USDC-PERPETUAL";
    private static final Instant FROM = Instant.ofEpochSecond(1798200000);
    private static final Instant TO = Instant.ofEpochSecond(1798200120);

    private MockRestServiceServer server;
    private DeribitConnector connector;

    @BeforeEach
    void setUp() {
        RestClient.Builder builder = RestClient.builder();
        server = MockRestServiceServer.bindTo(builder).ignoreExpectOrder(true).build();
        MutableClock clock = new MutableClock(Instant.parse("2026-12-26T06:00:00Z"));
        connector = new DeribitConnector(new DeribitPublicClient(builder, clock), clock);
    }

    @Test
    void contractIsOursTickAndFeesAreDeribits() {
        DeribitAnswers.instrument(server, "BTC", fixture("instrument-btc.json"));
        DeribitAnswers.instrument(server, "ETH", fixture("instrument-eth.json"));

        List<Instrument> instruments = connector.instruments();

        Instrument btc = bySymbol(instruments, BTC);
        assertThat(btc.venue()).isEqualTo(Venue.DERIBIT_TESTNET);
        assertThat(btc.venueProductId()).isEqualTo(125191);
        assertThat(btc.contractValue()).isEqualByComparingTo("0.001");
        assertThat(btc.tickSize()).isEqualByComparingTo("0.1");
        assertThat(btc.minSize()).isEqualByComparingTo(BigDecimal.ONE);
        assertThat(btc.makerFee()).isEqualByComparingTo("0");
        assertThat(btc.takerFee()).isEqualByComparingTo("0.0005");
        assertThat(btc.tradingEnabled()).isTrue();
        Instrument eth = bySymbol(instruments, ETH);
        assertThat(eth.contractValue()).isEqualByComparingTo("0.01");
        assertThat(eth.tickSize()).isEqualByComparingTo("0.01");
    }

    @Test
    void aClosedOrInactiveInstrumentIsNotTradable() {
        DeribitAnswers.instrument(server, "BTC", fixture("instrument-btc.json").replace("\"state\": \"open\"", "\"state\": \"closed\""));
        DeribitAnswers.instrument(server, "ETH", fixture("instrument-eth.json").replace("\"is_active\": true", "\"is_active\": false"));

        assertThat(connector.instruments()).hasSize(2).noneMatch(Instrument::tradingEnabled);
    }

    @Test
    void quoteHasBookMarkAndVenueTime() {
        DeribitAnswers.ticker(server, "BTC", ticker(BTC, "48940.5", "48940.6"));
        DeribitAnswers.ticker(server, "ETH", ticker(ETH, "1559.05", "1559.06"));

        Quote btc = connector.quotes().stream().filter(q -> q.symbol().equals(BTC)).findFirst().orElseThrow();

        assertThat(btc.bestBid()).isEqualByComparingTo("48940.5");
        assertThat(btc.bestAsk()).isEqualByComparingTo("48940.6");
        assertThat(btc.markPrice()).isEqualByComparingTo("100");
        assertThat(btc.venueTime()).isEqualTo(Instant.ofEpochMilli(1798266051408L));
    }

    /** An empty book side must never become a price that an order could fill at. */
    @Test
    void anEmptyBookSideHasNoPrice() {
        DeribitAnswers.ticker(server, "BTC", ticker(BTC, "0.0", "48940.6"));
        DeribitAnswers.ticker(server, "ETH", ticker(ETH, "1559.05", "null"));

        List<Quote> quotes = connector.quotes();

        assertThat(quotes).filteredOn(q -> q.symbol().equals(BTC)).allSatisfy(q -> {
            assertThat(q.bestBid()).isNull();
            assertThat(q.bestAsk()).isEqualByComparingTo("48940.6");
        });
        assertThat(quotes).filteredOn(q -> q.symbol().equals(ETH)).allSatisfy(q -> assertThat(q.bestAsk()).isNull());
    }

    @Test
    void candlesAreReadFromTheColumns() {
        DeribitAnswers.candles(server, FROM, TO, fixture("candles.json"));

        List<Candle> candles = connector.candles1m(BTC, FROM, TO);

        assertThat(candles).hasSize(3);
        Candle first = candles.getFirst();
        assertThat(first.openTime()).isEqualTo(FROM);
        assertThat(first.open()).isEqualByComparingTo("50315.6");
        assertThat(first.high()).isEqualByComparingTo("50331.6");
        assertThat(first.low()).isEqualByComparingTo("50315.6");
        assertThat(first.close()).isEqualByComparingTo("50331.6");
        assertThat(first.volume()).isEqualByComparingTo("0.0028");
    }

    /** A shorter column would silently shift prices to other minutes. */
    @Test
    void candleColumnsOfDifferentLengthAreRefused() {
        DeribitAnswers.candles(server, FROM, TO, "{\"result\":{\"status\":\"ok\",\"ticks\":[1798200000000,1798200060000],"
                + "\"open\":[1,1],\"high\":[1,1],\"low\":[1,1],\"close\":[1],\"volume\":[1,1]}}");

        assertThatThrownBy(() -> connector.candles1m(BTC, FROM, TO)).isInstanceOf(DeribitApiException.class);
    }

    @Test
    void aRateLimitErrorInsideAnAnswerAlsoPauses() {
        DeribitAnswers.candles(server, FROM, TO, "{\"error\":{\"code\":10028,\"message\":\"too_many_requests\"}}");

        assertThatThrownBy(() -> connector.candles1m(BTC, FROM, TO)).isInstanceOf(DeribitApiException.class);
        assertThatThrownBy(connector::quotes).isInstanceOf(DeribitApiException.class).hasMessageContaining("paused");
    }

    @Test
    void anyOtherErrorAnswerIsThrownWithItsMessage() {
        DeribitAnswers.candles(server, FROM, TO, "{\"error\":{\"code\":-32602,\"message\":\"Invalid params\"}}");

        assertThatThrownBy(() -> connector.candles1m(BTC, FROM, TO)).isInstanceOf(DeribitApiException.class)
                .hasMessageContaining("Invalid params");
    }

    @Test
    void describesItself() {
        assertThat(connector.symbols()).containsExactlyInAnyOrder(BTC, ETH);
        assertThat(connector.maxCandleWindow()).isEqualTo(Duration.ofMinutes(5000));
        assertThat(connector.quoteInterval()).isEqualTo(Duration.ofSeconds(4));
    }

    private static String ticker(String symbol, String bid, String ask) {
        return "{\"result\":{\"instrument_name\":\"" + symbol + "\",\"timestamp\":1798266051408,\"mark_price\":100,"
                + "\"best_bid_price\":" + bid + ",\"best_ask_price\":" + ask + "}}";
    }

    private static Instrument bySymbol(List<Instrument> instruments, String symbol) {
        return instruments.stream().filter(i -> i.symbol().equals(symbol)).findFirst().orElseThrow();
    }

    private static String fixture(String name) {
        try (InputStream in = DeribitConnectorTest.class.getResourceAsStream("/deribit/" + name)) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }
}
