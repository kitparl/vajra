package com.vajra.gatewaybff.alert;

import com.vajra.contracts.common.v1.EventEnvelope;
import java.time.DateTimeException;
import java.time.Duration;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.kafka.autoconfigure.ConcurrentKafkaListenerContainerFactoryConfigurer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.kafka.config.ConcurrentKafkaListenerContainerFactory;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.ExponentialBackOff;

/**
 * Error handling for the {@code alert.raised} listener only (other listeners keep the default). A storage failure is
 * retried 1 s, then every 5 s, for at most an hour without committing the offset, so a database outage does not
 * lose alerts. After that, and at once for errors that retrying cannot fix, the record is logged at ERROR with its
 * position and event id and skipped, so one bad record never blocks the partition forever.
 */
@Configuration
class AlertKafkaConfig {

    static final String CONTAINER_FACTORY = "alertKafkaListenerContainerFactory";

    private static final Logger log = LoggerFactory.getLogger(AlertKafkaConfig.class);

    static ExponentialBackOff backOff() {
        ExponentialBackOff backOff = new ExponentialBackOff(1000, 5);
        backOff.setMaxInterval(5000);
        backOff.setMaxElapsedTime(Duration.ofHours(1).toMillis());
        return backOff;
    }

    static DefaultErrorHandler errorHandler() {
        DefaultErrorHandler handler = new DefaultErrorHandler(AlertKafkaConfig::skipAndLog, backOff());
        handler.addNotRetryableExceptions(DataIntegrityViolationException.class, DateTimeException.class);
        return handler;
    }

    @Bean(CONTAINER_FACTORY)
    ConcurrentKafkaListenerContainerFactory<Object, Object> alertKafkaListenerContainerFactory(
            ConcurrentKafkaListenerContainerFactoryConfigurer configurer, ConsumerFactory<Object, Object> consumers) {
        ConcurrentKafkaListenerContainerFactory<Object, Object> factory = new ConcurrentKafkaListenerContainerFactory<>();
        configurer.configure(factory, consumers);
        factory.setCommonErrorHandler(errorHandler());
        return factory;
    }

    private static void skipAndLog(ConsumerRecord<?, ?> record, Exception failure) {
        log.error("Giving up on alert record {}-{}@{} (event_id {}): {}", record.topic(), record.partition(),
                record.offset(), eventId(record), failure.toString());
    }

    private static String eventId(ConsumerRecord<?, ?> record) {
        try {
            return EventEnvelope.parseFrom((byte[]) record.value()).getEventId();
        } catch (Exception e) {
            return "unknown";
        }
    }
}
