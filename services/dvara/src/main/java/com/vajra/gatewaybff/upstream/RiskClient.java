package com.vajra.gatewaybff.upstream;

import java.util.Map;
import org.springframework.stereotype.Component;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** risk-service: reads, plus the kill-switch and resume writes. Every call carries the shared bearer token. */
@Component
public class RiskClient {

    private static final JsonMapper MAPPER = new JsonMapper();

    private final UpstreamCall call;

    RiskClient(UpstreamProperties properties) {
        this.call = new UpstreamCall("risk", properties.riskBaseUrl(), properties.timeout(), properties.riskWriteTimeout(), headers -> headers.setBearerAuth(properties.riskApiToken()));
    }

    public JsonNode killSwitch() {
        return call.get("/api/v1/kill-switch", Map.of(), Map.of());
    }

    public JsonNode limits() {
        return call.get("/api/v1/limits", Map.of(), Map.of());
    }

    public JsonNode rejections(String limit) {
        return call.get("/api/v1/rejections", Map.of(), limit == null ? Map.of() : Map.of("limit", limit));
    }

    /** Risk's {halted, flattened, detail}. One attempt only; the kill-switch is idempotent on risk's side. */
    public JsonNode kill(String reason) {
        return postReason("/api/v1/kill-switch", reason);
    }

    public JsonNode resume(String reason) {
        return postReason("/api/v1/kill-switch/resume", reason);
    }

    private JsonNode postReason(String path, String reason) {
        return call.post(path, Map.of(), Map.of(), MAPPER.writeValueAsString(Map.of("reason", reason))).body();
    }
}
