package com.vajra.coreservice.connector.deribit;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.ExchangeConnectorContract;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

class DeribitConnectorContractTest extends ExchangeConnectorContract {

    @Override
    protected ExchangeConnector connector(RestClient.Builder builder, Clock clock) {
        return new DeribitConnector(new DeribitPublicClient(builder, clock), clock);
    }

    @Override
    protected void answerInstruments(MockRestServiceServer server) {
        DeribitAnswers.instrument(server, "BTC", fixture("/deribit/instrument-btc.json"));
        DeribitAnswers.instrument(server, "ETH", fixture("/deribit/instrument-eth.json"));
    }

    @Override
    protected void answerQuotes(MockRestServiceServer server) {
        DeribitAnswers.ticker(server, "BTC", fixture("/deribit/ticker-btc.json"));
        DeribitAnswers.ticker(server, "ETH", fixture("/deribit/ticker-eth.json"));
    }

    @Override
    protected void answerCandles(MockRestServiceServer server) {
        DeribitAnswers.candles(server, candlesFrom(), candlesTo(), fixture("/deribit/candles.json"));
    }

    @Override
    protected void answerNoCandles(MockRestServiceServer server) {
        DeribitAnswers.candles(server, candlesFrom(), candlesTo(), DeribitAnswers.NO_CANDLES);
    }

    @Override
    protected String candleSymbol() {
        return "BTC_USDC-PERPETUAL";
    }

    @Override
    protected Instant candlesFrom() {
        return Instant.ofEpochSecond(1798200000);
    }

    @Override
    protected Instant candlesTo() {
        return Instant.ofEpochSecond(1798200120);
    }

    @Override
    protected Duration defaultPause() {
        return Duration.ofSeconds(5);
    }
}
