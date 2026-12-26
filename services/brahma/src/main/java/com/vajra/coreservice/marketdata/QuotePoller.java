package com.vajra.coreservice.marketdata;

import com.vajra.coreservice.connector.ExchangeConnector;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/**
 * Polls the quotes of an exchange into {@link QuoteCache}, see {@link MarketDataSchedule}. A failed poll keeps the last
 * quote (it turns stale on its own).
 */
@Component
public class QuotePoller {

    private static final Logger log = LoggerFactory.getLogger(QuotePoller.class);

    private final QuoteCache cache;

    public QuotePoller(QuoteCache cache) {
        this.cache = cache;
    }

    public void poll(ExchangeConnector connector) {
        try {
            connector.quotes().stream()
                    .filter(q -> connector.symbols().contains(q.symbol()))
                    .forEach(cache::put);
        } catch (RuntimeException e) {
            log.warn("Quote poll of {} failed: {}", connector.venue(), e.getMessage());
        }
    }
}
