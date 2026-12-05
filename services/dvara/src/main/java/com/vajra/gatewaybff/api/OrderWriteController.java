package com.vajra.gatewaybff.api;

import com.vajra.gatewaybff.auth.AuditEventRepository;
import com.vajra.gatewaybff.upstream.CoreClient;
import com.vajra.gatewaybff.upstream.CoreClient.CoreReply;
import com.vajra.gatewaybff.upstream.UpstreamRejectedException;
import com.vajra.gatewaybff.upstream.UpstreamUnavailableException;
import java.security.Principal;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Supplier;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

/**
 * Forwards order placement and cancel to core. Only the shape is checked here; every value rule (size, price,
 * venue, risk) belongs to core and risk. Each call is audited once core has answered, or failed.
 */
@RestController
class OrderWriteController {

    private static final Set<String> ALLOWED_KEYS =
            Set.of("symbol", "side", "type", "size", "limitPrice", "timeInForce", "reduceOnly");

    /** Audited strings come from the client unvalidated; core owns the real value rules. */
    private static final int MAX_AUDITED_CHARS = 32;

    private final CoreClient core;
    private final AuditEventRepository audit;

    OrderWriteController(CoreClient core, AuditEventRepository audit) {
        this.core = core;
        this.audit = audit;
    }

    @PostMapping(value = "/api/v1/orders", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<?> place(
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            @RequestBody String rawBody,
            Principal principal) {
        if (!isCanonicalUuid(idempotencyKey)) {
            return WriteRequests.badRequest("Idempotency-Key header must be a UUID");
        }
        WriteRequests.Checked checked = WriteRequests.check(rawBody, ALLOWED_KEYS);
        if (checked.error() != null) {
            return checked.error();
        }
        JsonNode body = checked.body();
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("username", principal.getName());
        detail.put("idempotencyKey", idempotencyKey);
        for (String field : new String[] {"symbol", "side", "type", "size"}) {
            if (body.hasNonNull(field)) {
                String value = body.get(field).asString();
                detail.put(field, WriteRequests.cap(value, MAX_AUDITED_CHARS));
            }
        }
        return forward(AuditEventRepository.ORDER_SUBMIT, detail, () -> core.placeOrder(idempotencyKey, rawBody));
    }

    @PostMapping("/api/v1/orders/{id}/cancel")
    ResponseEntity<?> cancel(@PathVariable UUID id, Principal principal) {
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("username", principal.getName());
        detail.put("orderId", id.toString());
        return forward(AuditEventRepository.ORDER_CANCEL, detail, () -> core.cancelOrder(id));
    }

    private ResponseEntity<?> forward(String kind, Map<String, Object> detail, Supplier<CoreReply> call) {
        try {
            CoreReply reply = call.get();
            if (reply.body().hasNonNull("id")) {
                detail.put("orderId", reply.body().get("id").asString());
            }
            if (reply.body().hasNonNull("state")) {
                detail.put("state", reply.body().get("state").asString());
            }
            detail.put("status", reply.status());
            WriteRequests.recordAudit(audit, kind, detail);
            return ResponseEntity.status(reply.status()).contentType(MediaType.APPLICATION_JSON).body(reply.body());
        } catch (UpstreamRejectedException e) {
            detail.put("status", e.status().value());
            WriteRequests.recordAudit(audit, kind, detail);
            throw e;
        } catch (UpstreamUnavailableException e) {
            detail.put("status", HttpStatus.SERVICE_UNAVAILABLE.value());
            WriteRequests.recordAudit(audit, kind, detail);
            throw e;
        }
    }

    private static boolean isCanonicalUuid(String value) {
        if (value == null || value.length() != 36) {
            return false;
        }
        try {
            return UUID.fromString(value).toString().equalsIgnoreCase(value);
        } catch (IllegalArgumentException e) {
            return false;
        }
    }
}
