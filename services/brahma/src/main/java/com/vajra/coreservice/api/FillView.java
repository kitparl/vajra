package com.vajra.coreservice.api;

import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.oms.Side;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/** A fill joined with its order's side and its instrument's symbol, as the chart's fill markers need it. */
public record FillView(UUID fillId, UUID orderId, Venue venue, String symbol, Side side, long size, BigDecimal price,
        BigDecimal fee, Instant filledAt) {}
