package com.vajra.gatewaybff.upstream;

import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class UpstreamPropertiesTest {

    @Test
    void blankOrMissingRiskTokenFailsFast() {
        for (String token : new String[] {null, "", "  "}) {
            assertThatThrownBy(() -> new UpstreamProperties("http://core", "http://risk", "http://signal", token, Duration.ofSeconds(3), Duration.ofSeconds(10), Duration.ofSeconds(15)))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessageContaining("RISK_API_TOKEN");
        }
    }

    @Test
    void nonPositiveWriteTimeoutFailsFast() {
        for (Duration bad : new Duration[] {Duration.ZERO, Duration.ofSeconds(-1)}) {
            assertThatThrownBy(() -> new UpstreamProperties("http://core", "http://risk", "http://signal", "t", Duration.ofSeconds(3), bad, Duration.ofSeconds(15)))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessageContaining("write-timeout");
        }
    }

    @Test
    void nonPositiveRiskWriteTimeoutFailsFast() {
        for (Duration bad : new Duration[] {Duration.ZERO, Duration.ofSeconds(-1)}) {
            assertThatThrownBy(() -> new UpstreamProperties("http://core", "http://risk", "http://signal", "t", Duration.ofSeconds(3), Duration.ofSeconds(10), bad))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessageContaining("risk-write-timeout");
        }
    }

    @Test
    void blankOrMissingSignalBaseUrlFailsFast() {
        for (String url : new String[] {null, "", "  "}) {
            assertThatThrownBy(() -> new UpstreamProperties("http://core", "http://risk", url, "t", Duration.ofSeconds(3), Duration.ofSeconds(10), Duration.ofSeconds(15)))
                    .isInstanceOf(IllegalArgumentException.class)
                    .hasMessageContaining("SIGNAL_BASE_URL");
        }
    }
}
