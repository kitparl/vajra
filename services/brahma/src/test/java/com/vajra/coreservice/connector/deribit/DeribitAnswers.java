package com.vajra.coreservice.connector.deribit;

import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import java.time.Instant;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;

/** The Deribit calls core makes. The host is written out so that a change of it fails the tests. */
final class DeribitAnswers {

    static final String NO_CANDLES = "{\"jsonrpc\":\"2.0\",\"result\":{\"close\":[],\"high\":[],\"low\":[],\"open\":[],"
            + "\"status\":\"no_data\",\"cost\":[],\"ticks\":[],\"volume\":[]}}";
    private static final String BASE = "https://test.deribit.com/api/v2/public/";

    private DeribitAnswers() {}

    static void instrument(MockRestServiceServer server, String coin, String body) {
        answer(server, "get_instrument?instrument_name=" + coin + "_USDC-PERPETUAL", body);
    }

    static void ticker(MockRestServiceServer server, String coin, String body) {
        answer(server, "ticker?instrument_name=" + coin + "_USDC-PERPETUAL", body);
    }

    static void candles(MockRestServiceServer server, Instant from, Instant to, String body) {
        answer(server, "get_tradingview_chart_data?instrument_name=BTC_USDC-PERPETUAL&start_timestamp=" + from.toEpochMilli()
                + "&end_timestamp=" + to.toEpochMilli() + "&resolution=1", body);
    }

    private static void answer(MockRestServiceServer server, String call, String body) {
        server.expect(requestTo(BASE + call)).andRespond(withSuccess(body, MediaType.APPLICATION_JSON));
    }
}
