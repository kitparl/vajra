package com.vajra.coreservice.connector;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.function.Function;

/** After an exchange said "too many requests", blocks every call to it until the pause ends. One guard per exchange. */
public class RateLimitGuard {

    private final Clock clock;
    private final Function<Instant, RuntimeException> paused;
    private volatile Instant pausedUntil = Instant.MIN;

    /** @param paused makes the exchange's own exception from the end of the pause */
    public RateLimitGuard(Clock clock, Function<Instant, RuntimeException> paused) {
        this.clock = clock;
        this.paused = paused;
    }

    public void checkAllowed() {
        Instant until = pausedUntil;
        if (clock.instant().isBefore(until)) {
            throw paused.apply(until);
        }
    }

    /** Non-throwing form of {@link #checkAllowed()}. */
    public boolean isPaused() {
        return clock.instant().isBefore(pausedUntil);
    }

    public void pauseFor(Duration duration) {
        pausedUntil = clock.instant().plus(duration);
    }
}
