package com.vajra.gatewaybff.alert;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class AlertKafkaConfigTest {

    @Test
    void retryIsCappedAtOneHourWithBoundedIntervals() {
        var backOff = AlertKafkaConfig.backOff();

        assertThat(backOff.getInitialInterval()).isEqualTo(1000);
        assertThat(backOff.getMaxInterval()).isEqualTo(5000);
        assertThat(backOff.getMaxElapsedTime()).isEqualTo(Duration.ofHours(1).toMillis());
    }
}
