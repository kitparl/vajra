package com.vajra.coreservice.connector.deribit;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import com.vajra.coreservice.connector.RateLimitGuard;
import java.math.BigDecimal;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.function.Function;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.http.HttpHeaders;
import org.springframework.web.client.HttpClientErrorException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.util.UriBuilder;

/** Public (no API key) Deribit calls. Testnet only: core does not know the address of the real exchange. */
class DeribitPublicClient {

    private static final String TESTNET_BASE_URL = "https://test.deribit.com/api/v2/public";
    /** Deribit sends no Retry-After; its burst allowance refills within seconds (measured 2026-12-26, 0055). */
    private static final Duration RATE_LIMIT_PAUSE = Duration.ofSeconds(5);
    private static final int TOO_MANY_REQUESTS = 10028;

    private final RestClient rest;
    private final RateLimitGuard guard;

    DeribitPublicClient(RestClient.Builder builder, Clock clock) {
        this.rest = builder.baseUrl(TESTNET_BASE_URL).defaultHeader(HttpHeaders.USER_AGENT, "vajra").build();
        this.guard = new RateLimitGuard(clock,
                until -> new DeribitApiException("Deribit calls paused by rate limit until " + until));
    }

    Instrument instrument(String name) {
        return call(uri -> uri.path("/get_instrument").queryParam("instrument_name", name).build(),
                new ParameterizedTypeReference<>() {});
    }

    Ticker ticker(String name) {
        return call(uri -> uri.path("/ticker").queryParam("instrument_name", name).build(),
                new ParameterizedTypeReference<>() {});
    }

    /** 1-minute candles with open time in {@code [from, to]}, one list per column. */
    Chart chart1m(String name, Instant from, Instant to) {
        return call(uri -> uri.path("/get_tradingview_chart_data")
                        .queryParam("instrument_name", name)
                        .queryParam("start_timestamp", from.toEpochMilli())
                        .queryParam("end_timestamp", to.toEpochMilli())
                        .queryParam("resolution", 1)
                        .build(),
                new ParameterizedTypeReference<>() {});
    }

    private <T> T call(Function<UriBuilder, URI> uri, ParameterizedTypeReference<Answer<T>> type) {
        guard.checkAllowed();
        Answer<T> answer;
        try {
            answer = rest.get().uri(uri).retrieve().body(type);
        } catch (HttpClientErrorException.TooManyRequests e) {
            throw rateLimited(e);
        } catch (RestClientException e) {
            throw new DeribitApiException("Deribit call failed: " + e.getMessage(), e);
        }
        if (answer != null && answer.error() != null) {
            if (answer.error().code() == TOO_MANY_REQUESTS) {
                throw rateLimited(null);
            }
            throw new DeribitApiException("Deribit refused the call: " + answer.error().code() + " " + answer.error().message());
        }
        if (answer == null || answer.result() == null) {
            throw new DeribitApiException("Deribit returned no result");
        }
        return answer.result();
    }

    private DeribitApiException rateLimited(Throwable cause) {
        guard.pauseFor(RATE_LIMIT_PAUSE);
        return new DeribitApiException("Deribit rate limit hit", cause);
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    private record Answer<T>(@JsonProperty("result") T result, @JsonProperty("error") ErrorInfo error) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    private record ErrorInfo(@JsonProperty("code") int code, @JsonProperty("message") String message) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Instrument(
            @JsonProperty("instrument_id") long id,
            @JsonProperty("state") String state,
            @JsonProperty("is_active") boolean active,
            @JsonProperty("tick_size") BigDecimal tickSize,
            @JsonProperty("maker_commission") BigDecimal makerFee,
            @JsonProperty("taker_commission") BigDecimal takerFee) {

        boolean isOpen() {
            return active && "open".equals(state);
        }
    }

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Ticker(
            @JsonProperty("best_bid_price") BigDecimal bestBid,
            @JsonProperty("best_ask_price") BigDecimal bestAsk,
            @JsonProperty("mark_price") BigDecimal markPrice,
            @JsonProperty("timestamp") long timestampMillis) {}

    @JsonIgnoreProperties(ignoreUnknown = true)
    record Chart(
            @JsonProperty("ticks") List<Long> openMillis,
            @JsonProperty("open") List<BigDecimal> open,
            @JsonProperty("high") List<BigDecimal> high,
            @JsonProperty("low") List<BigDecimal> low,
            @JsonProperty("close") List<BigDecimal> close,
            @JsonProperty("volume") List<BigDecimal> volume) {

        /** A missing or shorter column would silently put prices on the wrong minute. */
        Chart {
            for (List<?> column : new List<?>[] {openMillis, open, high, low, close, volume}) {
                if (column == null || column.size() != openMillis.size()) {
                    throw new IllegalArgumentException("candle columns of different length");
                }
            }
        }
    }
}
