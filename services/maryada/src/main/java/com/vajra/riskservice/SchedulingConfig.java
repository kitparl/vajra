package com.vajra.riskservice;

import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;

/** Background jobs. Tests turn them off with {@code vajra.scheduling.enabled=false}. */
@Configuration
@EnableScheduling
@ConditionalOnProperty(name = "vajra.scheduling.enabled", havingValue = "true", matchIfMissing = true)
class SchedulingConfig {}
