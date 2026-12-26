package com.vajra.riskservice.risk;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;
import java.math.BigDecimal;

/**
 * Order approval request from core-service. {@code side}: BUY/SELL;
 * {@code source}: MANUAL/SIGNAL/KILL_SWITCH/STOP_LOSS;
 * {@code dayPnl}: what the venue earned or lost since the UTC day began, null when core cannot know it;
 * {@code openBuySize} and {@code openSellSize}: contracts that other unfilled orders of this symbol can still fill;
 * {@code contractUsd}: value of one contract of this symbol; {@code otherExposureUsd}: worst case of all other symbols
 * on the venue. The two amounts are null when a price is missing.
 */
public record ApprovalRequest(
        @NotBlank @Size(max = 32) String clientOrderId,
        @NotBlank String venue,
        @NotBlank String symbol,
        @NotNull String side,
        @Min(1) long size,
        @NotBlank String orderType,
        BigDecimal limitPrice,
        boolean reduceOnly,
        @NotBlank String source,
        long currentPosition,
        BigDecimal dayPnl,
        @Min(0) Long openBuySize,
        @Min(0) Long openSellSize,
        @PositiveOrZero BigDecimal contractUsd,
        @PositiveOrZero BigDecimal otherExposureUsd) {

    /** A caller that does not send the open orders sends no amounts either, so it can still close but not open. */
    public ApprovalRequest {
        openBuySize = openBuySize == null ? 0L : openBuySize;
        openSellSize = openSellSize == null ? 0L : openSellSize;
    }
}
