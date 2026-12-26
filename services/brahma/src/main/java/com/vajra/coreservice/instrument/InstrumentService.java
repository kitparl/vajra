package com.vajra.coreservice.instrument;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.Venue;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

/** Keeps {@code core.instrument} in sync with the product list of each exchange. */
@Service
public class InstrumentService {

    static final Duration REFRESH_INTERVAL = Duration.ofHours(6);

    private static final Logger log = LoggerFactory.getLogger(InstrumentService.class);

    private final InstrumentRepository repository;
    private final Clock clock;
    private final Map<Venue, Instant> lastSuccess = new ConcurrentHashMap<>();

    public InstrumentService(InstrumentRepository repository, Clock clock) {
        this.repository = repository;
        this.clock = clock;
    }

    public void refresh(ExchangeConnector connector) {
        List<Instrument> instruments = connector.instruments();
        repository.upsertAll(instruments);
        Set<String> found = instruments.stream().map(Instrument::symbol).collect(Collectors.toSet());
        connector.symbols().stream()
                .filter(symbol -> !found.contains(symbol))
                .forEach(symbol -> log.warn("Enabled symbol {} not found on {}; it will not be traded", symbol, connector.venue()));
        log.info("Instrument refresh: {} products from {}", instruments.size(), connector.venue());
    }

    public List<Instrument> all() {
        return repository.findAll();
    }

    /** Runs every minute per exchange but refreshes only every 6 h; until a refresh has succeeded it retries every minute. */
    public void scheduledRefresh(ExchangeConnector connector) {
        Instant now = clock.instant();
        Instant last = lastSuccess.get(connector.venue());
        if (last != null && Duration.between(last, now).compareTo(REFRESH_INTERVAL) < 0) {
            return;
        }
        try {
            refresh(connector);
            lastSuccess.put(connector.venue(), now);
        } catch (RuntimeException e) {
            log.warn("Instrument refresh of {} failed, will retry in a minute: {}", connector.venue(), e.getMessage());
        }
    }
}
