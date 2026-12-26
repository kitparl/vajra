package com.vajra.riskservice.killswitch;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Map;
import org.springframework.http.HttpHeaders;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/** Calls core-service internal endpoints: cancel open orders and flatten positions, and today's P&L. */
public class CoreClient {

    public record KillResult(int cancelledOrders, int flattenOrders, boolean flattened) {}

    /** {@code pnl} is null when core does not know it. */
    public record DailyPnl(LocalDate day, BigDecimal pnl) {}

    private final RestClient http;

    public CoreClient(RestClient.Builder builder, String baseUrl, String token) {
        this.http = builder
                .baseUrl(baseUrl)
                .defaultHeader(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                .build();
    }

    public KillResult kill(String reason) {
        try {
            KillResult result = http.post().uri("/internal/v1/kill").body(Map.of("reason", reason))
                    .retrieve().body(KillResult.class);
            if (result == null) {
                throw new CoreUnavailableException("core kill returned an empty body", null);
            }
            return result;
        } catch (RestClientException e) {
            throw new CoreUnavailableException("core kill failed", e);
        }
    }

    public DailyPnl dailyPnl() {
        try {
            DailyPnl today = http.get().uri("/internal/v1/daily-pnl").retrieve().body(DailyPnl.class);
            if (today == null) {
                throw new CoreUnavailableException("core daily P&L returned an empty body", null);
            }
            return today;
        } catch (RestClientException e) {
            throw new CoreUnavailableException("core daily P&L failed", e);
        }
    }

    public void resume() {
        try {
            http.post().uri("/internal/v1/resume").retrieve().toBodilessEntity();
        } catch (RestClientException e) {
            throw new CoreUnavailableException("core resume failed", e);
        }
    }
}
