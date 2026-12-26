package com.vajra.coreservice.connector.deribit;

import java.net.http.HttpClient;
import java.time.Clock;
import java.time.Duration;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

/** The Deribit connector exists only with {@code DERIBIT_TESTNET=enabled}. Same timeouts as Delta. */
@Configuration
class DeribitConfig {

    DeribitConfig(@Value("${vajra.deribit.testnet:disabled}") String setting) {
        if (!Set.of("enabled", "disabled").contains(setting)) {
            throw new IllegalStateException("DERIBIT_TESTNET must be enabled or disabled, but is '" + setting + "'");
        }
    }

    @Bean
    @ConditionalOnProperty(name = "vajra.deribit.testnet", havingValue = "enabled")
    DeribitConnector deribitConnector(Clock clock) {
        HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(Duration.ofSeconds(5));
        return new DeribitConnector(new DeribitPublicClient(RestClient.builder().requestFactory(factory), clock), clock);
    }
}
