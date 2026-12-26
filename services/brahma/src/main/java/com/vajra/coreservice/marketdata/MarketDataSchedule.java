package com.vajra.coreservice.marketdata;

import com.vajra.coreservice.connector.ExchangeConnector;
import com.vajra.coreservice.connector.ExchangeConnectors;
import com.vajra.coreservice.instrument.InstrumentService;
import java.time.Duration;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.SchedulingConfigurer;
import org.springframework.scheduling.config.FixedDelayTask;
import org.springframework.scheduling.config.ScheduledTaskRegistrar;
import org.springframework.stereotype.Component;

/** Gives every exchange its own market data jobs, so one that hangs never delays the quotes of another. */
@Component
@ConditionalOnProperty(name = "vajra.scheduling.enabled", havingValue = "true", matchIfMissing = true)
public class MarketDataSchedule implements SchedulingConfigurer {

    /** Jobs per exchange; the scheduler has one thread for each. */
    public static final int JOBS = 3;

    private static final Duration CANDLES_FIRST = Duration.ofSeconds(5);
    private static final Duration CANDLES_EVERY = Duration.ofSeconds(60);
    private static final Duration INSTRUMENTS_EVERY = Duration.ofSeconds(60);

    private final ExchangeConnectors connectors;
    private final InstrumentService instruments;
    private final QuotePoller quotes;
    private final CandleSyncService candles;

    MarketDataSchedule(ExchangeConnectors connectors, InstrumentService instruments, QuotePoller quotes, CandleSyncService candles) {
        this.connectors = connectors;
        this.instruments = instruments;
        this.quotes = quotes;
        this.candles = candles;
    }

    @Override
    public void configureTasks(ScheduledTaskRegistrar registrar) {
        for (ExchangeConnector exchange : connectors.all()) {
            registrar.addFixedDelayTask(
                    new FixedDelayTask(() -> instruments.scheduledRefresh(exchange), INSTRUMENTS_EVERY, Duration.ZERO));
            registrar.addFixedDelayTask(new FixedDelayTask(() -> quotes.poll(exchange), exchange.quoteInterval(), Duration.ZERO));
            registrar.addFixedDelayTask(new FixedDelayTask(() -> candles.syncAll(exchange), CANDLES_EVERY, CANDLES_FIRST));
        }
    }
}
