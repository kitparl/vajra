package com.vajra.gatewaybff.upstream;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/** {@code vajra.upstream.*}: where core, risk and signal live. {@code writeTimeout} is the read budget of order writes to core; {@code riskWriteTimeout} is the one for kill and resume on risk, longer because risk itself waits up to 1 s + 10 s for core's cancel and flatten. The risk token is a secret and is never logged. */
@ConfigurationProperties("vajra.upstream")
public record UpstreamProperties(
        String coreBaseUrl,
        String riskBaseUrl,
        String signalBaseUrl,
        String riskApiToken,
        @DefaultValue("PT3S") Duration timeout,
        @DefaultValue("PT10S") Duration writeTimeout,
        @DefaultValue("PT15S") Duration riskWriteTimeout) {

    public UpstreamProperties {
        if (coreBaseUrl == null || coreBaseUrl.isBlank()) {
            throw new IllegalArgumentException("vajra.upstream.core-base-url (CORE_BASE_URL) must be set");
        }
        if (riskBaseUrl == null || riskBaseUrl.isBlank()) {
            throw new IllegalArgumentException("vajra.upstream.risk-base-url (RISK_BASE_URL) must be set");
        }
        if (signalBaseUrl == null || signalBaseUrl.isBlank()) {
            throw new IllegalArgumentException("vajra.upstream.signal-base-url (SIGNAL_BASE_URL) must be set");
        }
        if (riskApiToken == null || riskApiToken.isBlank()) {
            throw new IllegalArgumentException("vajra.upstream.risk-api-token (RISK_API_TOKEN) must be set");
        }
        if (writeTimeout == null || writeTimeout.isZero() || writeTimeout.isNegative()) {
            throw new IllegalArgumentException("vajra.upstream.write-timeout must be positive");
        }
        if (riskWriteTimeout == null || riskWriteTimeout.isZero() || riskWriteTimeout.isNegative()) {
            throw new IllegalArgumentException("vajra.upstream.risk-write-timeout must be positive");
        }
    }

    @Override
    public String toString() {
        return "UpstreamProperties[coreBaseUrl=" + coreBaseUrl + ", riskBaseUrl=" + riskBaseUrl + ", signalBaseUrl="
                + signalBaseUrl + ", timeout="
                + timeout + ", writeTimeout=" + writeTimeout + ", riskWriteTimeout=" + riskWriteTimeout + "]";
    }
}
