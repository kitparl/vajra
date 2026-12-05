package com.vajra.coreservice.api;

import com.vajra.coreservice.oms.FillRepository;
import java.time.Instant;
import java.util.List;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
class FillController {

    static final int MAX_ROWS = 500;

    private final FillRepository fills;

    FillController(FillRepository fills) {
        this.fills = fills;
    }

    /** Fills of {@code symbol} with {@code from <= filledAt < to}, newest first, at most {@value #MAX_ROWS}. */
    @GetMapping("/api/v1/fills")
    List<FillView> list(@RequestParam String symbol, @RequestParam Instant from, @RequestParam Instant to) {
        if (!from.isBefore(to)) {
            throw ApiException.badRequest("from must be before to");
        }
        return fills.findRecent(symbol, from, to, MAX_ROWS);
    }
}
