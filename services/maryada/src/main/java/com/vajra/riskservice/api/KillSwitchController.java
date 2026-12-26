package com.vajra.riskservice.api;

import com.vajra.riskservice.killswitch.DailyLoss;
import com.vajra.riskservice.killswitch.DailyLossMonitor;
import com.vajra.riskservice.killswitch.KillSwitchService;
import com.vajra.riskservice.killswitch.KillSwitchStatus;
import com.vajra.riskservice.risk.KillSwitchEvent;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.List;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/kill-switch")
class KillSwitchController {

    private static final int EVENT_LIMIT = 20;

    record ReasonRequest(@NotBlank @Size(max = 200) String reason) {}

    /** {@code dailyLoss} is null until the first check after a start. */
    record KillSwitchView(boolean halted, List<KillSwitchEvent> events, DailyLoss dailyLoss) {}

    private final KillSwitchService service;
    private final DailyLossMonitor dailyLoss;

    KillSwitchController(KillSwitchService service, DailyLossMonitor dailyLoss) {
        this.service = service;
        this.dailyLoss = dailyLoss;
    }

    @PostMapping
    KillSwitchStatus kill(@Valid @RequestBody ReasonRequest request) {
        return service.kill(request.reason());
    }

    @PostMapping("/resume")
    KillSwitchStatus resume(@Valid @RequestBody ReasonRequest request) {
        return service.resume(request.reason());
    }

    @GetMapping
    KillSwitchView status() {
        return new KillSwitchView(
                service.status().halted(), service.recentEvents(EVENT_LIMIT), dailyLoss.newest());
    }
}
