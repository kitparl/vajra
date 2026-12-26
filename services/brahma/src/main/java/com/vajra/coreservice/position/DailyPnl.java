package com.vajra.coreservice.position;

import com.vajra.coreservice.connector.Venue;
import java.math.BigDecimal;
import java.time.LocalDate;

/** What a venue has earned or lost since the UTC {@code day} began; {@code pnl} is null when it cannot be known. */
public record DailyPnl(Venue venue, LocalDate day, BigDecimal pnl) {}
