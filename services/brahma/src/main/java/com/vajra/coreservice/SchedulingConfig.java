package com.vajra.coreservice;

import com.vajra.coreservice.connector.ExchangeConnectors;
import com.vajra.coreservice.marketdata.MarketDataSchedule;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;

/**
 * Background jobs. One thread per job, so a slow candle backfill never delays the 2 s quote poller
 * (Spring's default scheduler runs all fixed-delay jobs on one thread). Tests turn jobs off with
 * {@code vajra.scheduling.enabled=false}.
 */
@Configuration
@EnableScheduling
@ConditionalOnProperty(name = "vajra.scheduling.enabled", havingValue = "true", matchIfMissing = true)
class SchedulingConfig {

    /** Open-order checker, reconciler, outbox publisher, daily P&L, stop loss. */
    private static final int COMMON_JOBS = 5;

    @Bean
    ThreadPoolTaskScheduler taskScheduler(ExchangeConnectors connectors) {
        ThreadPoolTaskScheduler scheduler = new ThreadPoolTaskScheduler();
        scheduler.setPoolSize(COMMON_JOBS + MarketDataSchedule.JOBS * connectors.all().size());
        scheduler.setThreadNamePrefix("vajra-job-");
        return scheduler;
    }
}
