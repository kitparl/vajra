package com.vajra.coreservice.connector.delta;

import com.vajra.coreservice.connector.RateLimitGuard;
import java.time.Clock;

/** Shared by the public and the private Delta client: a 429 on one stops both. */
public class DeltaRateLimitGuard extends RateLimitGuard {

    public DeltaRateLimitGuard(Clock clock) {
        super(clock, until -> new DeltaApiException("Delta calls paused by rate limit until " + until, true, null));
    }
}
