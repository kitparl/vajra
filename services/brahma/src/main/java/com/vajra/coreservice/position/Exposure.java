package com.vajra.coreservice.position;

import java.math.BigDecimal;

/**
 * What is open around one order, on its venue and without the order itself. {@code openBuySize} and
 * {@code openSellSize}: contracts of its symbol that resting orders can still fill. {@code contractUsd}: value of one
 * contract of its symbol. {@code otherExposureUsd}: worst case of all other symbols. The amounts are null when a fresh
 * price is missing.
 */
public record Exposure(long openBuySize, long openSellSize, BigDecimal contractUsd, BigDecimal otherExposureUsd) {

    public static Exposure unknown() {
        return new Exposure(0, 0, null, null);
    }
}
