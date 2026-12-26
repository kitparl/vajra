package com.vajra.coreservice.risk;

import com.vajra.coreservice.position.DailyPnlService;
import com.vajra.coreservice.position.ExposureService;
import com.vajra.coreservice.position.PositionRepository;
import java.net.http.HttpClient;
import java.time.Duration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

/**
 * risk-service client. A dead risk-service rejects after 500 ms (connect); a slow one gets 2 s to answer, because after
 * a long idle gap its first answer takes 0.6 to 1.2 s. No usable answer in time still rejects (fail closed).
 */
@Configuration
class RiskClientConfig {

    private static final Duration CONNECT_TIMEOUT = Duration.ofMillis(500);
    private static final Duration READ_TIMEOUT = Duration.ofSeconds(2);

    @Bean
    RiskServiceGate riskServiceGate(RiskProperties risk, PositionRepository positions, DailyPnlService dailyPnl,
            ExposureService exposure) {
        return new RiskServiceGate(timedClient(), risk.baseUrl(), risk.apiToken(), positions, dailyPnl, exposure);
    }

    static RestClient.Builder timedClient() {
        HttpClient http = HttpClient.newBuilder().connectTimeout(CONNECT_TIMEOUT).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(READ_TIMEOUT);
        return RestClient.builder().requestFactory(factory);
    }
}
