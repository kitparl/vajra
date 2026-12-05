package com.vajra.gatewaybff.api;

import com.vajra.gatewaybff.auth.AuditEventRepository;
import com.vajra.gatewaybff.upstream.RiskClient;
import com.vajra.gatewaybff.upstream.UpstreamRejectedException;
import com.vajra.gatewaybff.upstream.UpstreamUnavailableException;
import java.security.Principal;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

/**
 * Forwards the terminal's kill-switch and resume to risk, which owns the switch. The gateway only attaches who asked,
 * forwards once (no retry) and audits the outcome, including when risk is unreachable.
 */
@RestController
class KillSwitchWriteController {

    private static final Set<String> ALLOWED_KEYS = Set.of("reason");
    /** Risk rejects reasons over 200 characters. */
    private static final int MAX_REASON_CHARS = 200;
    private static final String NO_REASON = "no reason given";

    private final RiskClient risk;
    private final AuditEventRepository audit;

    KillSwitchWriteController(RiskClient risk, AuditEventRepository audit) {
        this.risk = risk;
        this.audit = audit;
    }

    @PostMapping(value = "/api/v1/risk/kill", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<?> kill(@RequestBody(required = false) String rawBody, Principal principal) {
        return forward(AuditEventRepository.KILL_SWITCH_KILL, rawBody, principal.getName(), risk::kill);
    }

    @PostMapping(value = "/api/v1/risk/resume", consumes = MediaType.APPLICATION_JSON_VALUE)
    ResponseEntity<?> resume(@RequestBody(required = false) String rawBody, Principal principal) {
        return forward(AuditEventRepository.KILL_SWITCH_RESUME, rawBody, principal.getName(), risk::resume);
    }

    private ResponseEntity<?> forward(String kind, String rawBody, String username, Function<String, JsonNode> call) {
        String reason = "";
        if (rawBody != null && !rawBody.isBlank()) {
            WriteRequests.Checked checked = WriteRequests.check(rawBody, ALLOWED_KEYS);
            if (checked.error() != null) {
                return checked.error();
            }
            JsonNode value = checked.body().get("reason");
            if (value != null && !value.isNull()) {
                if (!value.isString()) {
                    return WriteRequests.badRequest("reason must be a string");
                }
                reason = value.asString().trim();
            }
        }
        String sent = WriteRequests.cap(
                "terminal (" + username + "): " + (reason.isEmpty() ? NO_REASON : reason), MAX_REASON_CHARS);
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("username", username);
        detail.put("reason", sent);
        try {
            JsonNode body = call.apply(sent);
            detail.put("status", HttpStatus.OK.value());
            if (body.hasNonNull("halted")) {
                detail.put("halted", body.get("halted").asBoolean());
            }
            if (body.hasNonNull("flattened")) {
                detail.put("flattened", body.get("flattened").asBoolean());
            }
            WriteRequests.recordAudit(audit, kind, detail);
            return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON).body(body);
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
}
