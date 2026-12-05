package com.vajra.gatewaybff.api;

import com.vajra.gatewaybff.auth.AuditEventRepository;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import tools.jackson.core.JacksonException;
import tools.jackson.core.StreamReadFeature;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Shape checks, error bodies and audit-safe recording shared by the controllers that forward writes. */
final class WriteRequests {

    private static final Logger log = LoggerFactory.getLogger(WriteRequests.class);
    private static final int MAX_BODY_BYTES = 16 * 1024;
    private static final JsonMapper MAPPER = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();

    private WriteRequests() {}

    /** Either a parsed object whose keys are allowed and whose values are scalars, or the error answer. */
    record Checked(JsonNode body, ResponseEntity<?> error) {}

    static Checked check(String rawBody, Set<String> allowedKeys) {
        if (rawBody.getBytes(StandardCharsets.UTF_8).length > MAX_BODY_BYTES) {
            return failed(ResponseEntity.status(HttpStatus.CONTENT_TOO_LARGE).body(Map.of("error", "PAYLOAD_TOO_LARGE")));
        }
        JsonNode body = parseObject(rawBody);
        if (body == null) {
            return failed(badRequest("body must be a JSON object without duplicate keys"));
        }
        for (String field : body.propertyNames()) {
            if (!allowedKeys.contains(field)) {
                return failed(badRequest("unknown field: " + field));
            }
            if (body.get(field).isContainer()) {
                return failed(badRequest("field must be a single value: " + field));
            }
        }
        return new Checked(body, null);
    }

    static ResponseEntity<Map<String, String>> badRequest(String detail) {
        Map<String, String> body = new LinkedHashMap<>();
        body.put("error", "BAD_REQUEST");
        body.put("detail", detail);
        return ResponseEntity.badRequest().body(body);
    }

    static String cap(String value, int maxChars) {
        if (value.length() <= maxChars) {
            return value;
        }
        int end = Character.isHighSurrogate(value.charAt(maxChars - 1)) ? maxChars - 1 : maxChars;
        return value.substring(0, end);
    }

    /** The call is already with the upstream by now, so a failed audit write is logged loudly but never changes the answer. */
    static void recordAudit(AuditEventRepository audit, String kind, Map<String, Object> detail) {
        try {
            audit.record(kind, detail);
        } catch (RuntimeException e) {
            Object orderId = detail.get("orderId");
            log.error("Audit write failed kind={} status={}{}: {}", kind, detail.get("status"),
                    orderId == null ? "" : " orderId=" + orderId, e.getClass().getSimpleName());
        }
    }

    private static Checked failed(ResponseEntity<?> error) {
        return new Checked(null, error);
    }

    private static JsonNode parseObject(String raw) {
        try {
            JsonNode node = MAPPER.readTree(raw);
            return node.isObject() ? node : null;
        } catch (JacksonException e) {
            return null;
        }
    }
}
