package com.vajra.coreservice.connector;

import java.util.EnumSet;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.stereotype.Component;

/** Every exchange that is switched on. A symbol belongs to one exchange only, because orders name just the symbol. */
@Component
public class ExchangeConnectors {

    private final List<ExchangeConnector> connectors;

    public ExchangeConnectors(List<ExchangeConnector> connectors) {
        Set<Venue> venues = EnumSet.noneOf(Venue.class);
        Map<String, Venue> owners = new HashMap<>();
        for (ExchangeConnector connector : connectors) {
            if (!venues.add(connector.venue())) {
                throw new IllegalStateException("two connectors for " + connector.venue());
            }
            for (String symbol : connector.symbols()) {
                Venue owner = owners.putIfAbsent(symbol, connector.venue());
                if (owner != null) {
                    throw new IllegalStateException(
                            "symbol " + symbol + " is configured on both " + owner + " and " + connector.venue());
                }
            }
        }
        this.connectors = List.copyOf(connectors);
    }

    public List<ExchangeConnector> all() {
        return connectors;
    }
}
