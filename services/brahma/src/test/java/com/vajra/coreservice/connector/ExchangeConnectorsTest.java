package com.vajra.coreservice.connector;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.vajra.coreservice.testsupport.StubConnector;
import java.util.List;
import org.junit.jupiter.api.Test;

class ExchangeConnectorsTest {

    private final StubConnector delta = new StubConnector(Venue.DELTA_TESTNET, "BTCUSD", "ETHUSD");

    @Test
    void holdsEveryConnector() {
        StubConnector other = new StubConnector(Venue.DERIBIT_TESTNET, "BTC_USDC-PERPETUAL");

        assertThat(new ExchangeConnectors(List.of(delta, other)).all()).containsExactly(delta, other);
    }

    @Test
    void refusesASymbolOnTwoExchanges() {
        StubConnector other = new StubConnector(Venue.DERIBIT_TESTNET, "ETHUSD");

        assertThatThrownBy(() -> new ExchangeConnectors(List.of(delta, other)))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("ETHUSD").hasMessageContaining("DELTA_TESTNET").hasMessageContaining("DERIBIT_TESTNET");
    }

    @Test
    void refusesTwoConnectorsForOneVenue() {
        assertThatThrownBy(() -> new ExchangeConnectors(List.of(delta, new StubConnector(Venue.DELTA_TESTNET, "SOLUSD"))))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("DELTA_TESTNET");
    }
}
