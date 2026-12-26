package com.vajra.coreservice.api;

import com.vajra.coreservice.oms.KillResult;
import com.vajra.coreservice.oms.KillService;
import com.vajra.coreservice.position.DailyPnl;
import com.vajra.coreservice.position.DailyPnlService;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** Called only by risk-service with CORE_INTERNAL_TOKEN ({@link InternalTokenFilter}). Not under /api. */
@RestController
class InternalController {

    record KillRequest(@NotBlank String reason) {}

    private final KillService killService;
    private final DailyPnlService dailyPnl;

    InternalController(KillService killService, DailyPnlService dailyPnl) {
        this.killService = killService;
        this.dailyPnl = dailyPnl;
    }

    @PostMapping("/internal/v1/kill")
    KillResult kill(@Valid @RequestBody KillRequest request) {
        return killService.kill(request.reason());
    }

    @PostMapping("/internal/v1/resume")
    ResponseEntity<Void> resume() {
        killService.resume();
        return ResponseEntity.noContent().build();
    }

    /** Today's P&L on the venue that is being traded; {@code pnl} is null when it cannot be known. */
    @GetMapping("/internal/v1/daily-pnl")
    DailyPnl dailyPnl() {
        return dailyPnl.today();
    }
}
