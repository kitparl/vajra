package com.vajra.gatewaybff.alert;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** The stored alerts, newest first. */
@RestController
class AlertController {

    private static final int DEFAULT_LIMIT = 50;
    private static final int MAX_LIMIT = 200;

    private final AlertRepository repository;

    AlertController(AlertRepository repository) {
        this.repository = repository;
    }

    @GetMapping("/api/v1/alerts")
    ResponseEntity<?> alerts(@RequestParam(required = false) String limit) {
        int parsed;
        try {
            parsed = limit == null ? DEFAULT_LIMIT : Integer.parseInt(limit);
        } catch (NumberFormatException e) {
            return badLimit();
        }
        if (parsed < 1 || parsed > MAX_LIMIT) {
            return badLimit();
        }
        List<Alert> alerts = repository.newest(parsed);
        return ResponseEntity.ok(alerts);
    }

    private static ResponseEntity<Map<String, String>> badLimit() {
        Map<String, String> body = new LinkedHashMap<>();
        body.put("error", "BAD_REQUEST");
        body.put("detail", "limit must be 1 to " + MAX_LIMIT);
        return ResponseEntity.badRequest().body(body);
    }
}
