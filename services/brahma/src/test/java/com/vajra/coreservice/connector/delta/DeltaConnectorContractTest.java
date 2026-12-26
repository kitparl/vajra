package com.vajra.coreservice.connector.delta;

import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.ExchangeConnectorContract;
import com.vajra.coreservice.marketdata.MarketDataProperties;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Set;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

class DeltaConnectorContractTest extends ExchangeConnectorContract {

    private static final String BASE = DeltaPublicClient.TESTNET_BASE_URL;

    @Override
    protected ExchangeConnector connector(RestClient.Builder builder, Clock clock) {
        return new DeltaConnector(new DeltaPublicClient(builder, new DeltaRateLimitGuard(clock)),
                new MarketDataProperties(Set.of("BTCUSD", "ETHUSD")), clock);
    }

    @Override
    protected void answerInstruments(MockRestServiceServer server) {
        answer(server, "/v2/products?contract_types=perpetual_futures&states=live&page_size=100", fixture("/delta/products.json"));
    }

    @Override
    protected void answerQuotes(MockRestServiceServer server) {
        answer(server, "/v2/tickers?contract_types=perpetual_futures", fixture("/delta/tickers.json"));
    }

    @Override
    protected void answerCandles(MockRestServiceServer server) {
        answer(server, candlesPath(), fixture("/delta/candles.json"));
    }

    @Override
    protected void answerNoCandles(MockRestServiceServer server) {
        answer(server, candlesPath(), "{\"success\":true,\"result\":[]}");
    }

    @Override
    protected String candleSymbol() {
        return "BTCUSD";
    }

    @Override
    protected Instant candlesFrom() {
        return Instant.ofEpochSecond(1795260000);
    }

    @Override
    protected Instant candlesTo() {
        return Instant.ofEpochSecond(1795260300);
    }

    @Override
    protected Duration defaultPause() {
        return Duration.ofSeconds(60);
    }

    private static String candlesPath() {
        return "/v2/history/candles?resolution=1m&symbol=BTCUSD&start=1795260000&end=1795260300";
    }

    private static void answer(MockRestServiceServer server, String path, String body) {
        server.expect(requestTo(BASE + path)).andRespond(withSuccess(body, MediaType.APPLICATION_JSON));
    }
}
