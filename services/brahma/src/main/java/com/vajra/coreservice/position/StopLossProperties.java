package com.vajra.coreservice.position;

import java.math.BigDecimal;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * {@code vajra.stop-loss.*}. {@code distance}: how far the price may move against a position, as a part of its average
 * entry price (0.10 is 10%).
 */
@ConfigurationProperties("vajra.stop-loss")
public record StopLossProperties(BigDecimal distance) {

    public StopLossProperties {
        if (distance == null || distance.signum() <= 0 || distance.compareTo(BigDecimal.ONE) >= 0) {
            throw new IllegalArgumentException("vajra.stop-loss.distance must be above 0 and below 1: " + distance);
        }
    }
}
