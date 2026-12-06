package com.vajra.gatewaybff.upstream;

import java.util.Map;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;

/** Read-only view of signal-service's shadow-mode API (no auth header, same as core reads). */
@Component
public class SignalClient {

    private final UpstreamCall call;

    SignalClient(UpstreamProperties properties) {
        this.call = new UpstreamCall("signal", properties.signalBaseUrl(), properties.timeout(), properties.writeTimeout(), headers -> {});
    }

    public JsonNode shadowSummary() {
        return call.get("/api/v1/shadow/summary", Map.of(), Map.of());
    }

    public JsonNode shadowDecisions(String limit) {
        return call.get("/api/v1/shadow/decisions", Map.of(), limit == null ? Map.of() : Map.of("limit", limit));
    }
}
