package com.vajra.coreservice.instrument;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.ExchangeConnectors;
import java.util.stream.Collectors;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

/** At start-up, stops trading on instruments of an exchange that was switched off; nothing refreshes them any more. */
@Component
class InactiveVenues implements ApplicationRunner {

    private final ExchangeConnectors connectors;
    private final InstrumentRepository instruments;

    InactiveVenues(ExchangeConnectors connectors, InstrumentRepository instruments) {
        this.connectors = connectors;
        this.instruments = instruments;
    }

    @Override
    public void run(ApplicationArguments args) {
        instruments.disableOtherVenues(
                connectors.all().stream().map(ExchangeConnector::venue).collect(Collectors.toSet()));
    }
}
