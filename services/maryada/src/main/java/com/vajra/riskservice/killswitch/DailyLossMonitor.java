package com.vajra.riskservice.killswitch;

import com.vajra.riskservice.risk.KillSwitchRepository;
import com.vajra.riskservice.risk.RiskLimitRepository;
import com.vajra.riskservice.risk.RiskLimits;
import com.vajra.riskservice.risk.RiskRules;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Presses the kill-switch when today's loss reaches the limit, once per UTC day: after a person has resumed, the
 * approval rule still refuses new positions, but nothing is halted again. What was pressed is read from the stored
 * events, so a restart changes nothing. An unknown P&L never kills; it is reported when it lasts.
 */
@Component
public class DailyLossMonitor {

    private static final Logger log = LoggerFactory.getLogger(DailyLossMonitor.class);
    private static final String REASON_PREFIX = "DAILY_LOSS_LIMIT: ";
    private static final Duration UNKNOWN_IS_REPORTED_AFTER = Duration.ofMinutes(5);

    private final CoreClient core;
    private final KillSwitchService killSwitch;
    private final KillSwitchRepository events;
    private final RiskLimitRepository limits;
    private final Clock clock;

    private volatile DailyLoss newest;
    private Instant unknownSince;
    private boolean unknownReported;

    public DailyLossMonitor(CoreClient core, KillSwitchService killSwitch, KillSwitchRepository events,
            RiskLimitRepository limits, Clock clock) {
        this.core = core;
        this.killSwitch = killSwitch;
        this.events = events;
        this.limits = limits;
        this.clock = clock;
    }

    /** Null before the first check. */
    public DailyLoss newest() {
        return newest;
    }

    @Scheduled(initialDelayString = "PT15S", fixedDelayString = "PT60S")
    public void check() {
        try {
            RiskLimits current = limits.load();
            CoreClient.DailyPnl today = askCore();
            newest = new DailyLoss(today.day(), rounded(today.pnl()), current.maxDailyLossUsd());
            if (today.pnl() == null) {
                noteUnknown(today);
            } else {
                unknownSince = null;
                unknownReported = false;
                if (RiskRules.lossLimitReached(today.pnl(), current) && !alreadyKilledFor(today.day())) {
                    killSwitch.kill(reason(today, current));
                    return;
                }
            }
            finishClosing();
        } catch (RuntimeException e) {
            log.error("Daily loss check failed; trying again at the next one", e);
        }
    }

    /** Any failure is an unknown P&L without a day. */
    private CoreClient.DailyPnl askCore() {
        try {
            return core.dailyPnl();
        } catch (RuntimeException e) {
            log.warn("Daily P&L not available: {}", e.getMessage());
            return new CoreClient.DailyPnl(null, null);
        }
    }

    private void noteUnknown(CoreClient.DailyPnl today) {
        Instant now = clock.instant();
        if (unknownSince == null) {
            unknownSince = now;
        }
        if (!unknownReported && !now.isBefore(unknownSince.plus(UNKNOWN_IS_REPORTED_AFTER))) {
            String why = today.day() == null
                    ? "core-service does not answer"
                    : "an open position has no fresh price";
            events.addEvent("DAILY_PNL_UNKNOWN", why, null, now);
            unknownReported = true;
        }
    }

    /** Only an automatic kill is finished automatically; a person who pressed or resumed decides alone. */
    private void finishClosing() {
        if (!events.halted()) {
            return;
        }
        events.unconfirmedKillReason()
                .filter(reason -> reason.startsWith(REASON_PREFIX))
                .ifPresent(killSwitch::flattenAgain);
    }

    private boolean alreadyKilledFor(LocalDate day) {
        return events.killExists(REASON_PREFIX + "% USD on " + day + ", %");
    }

    private static String reason(CoreClient.DailyPnl today, RiskLimits limits) {
        return REASON_PREFIX + rounded(today.pnl()).toPlainString() + " USD on " + today.day() + ", limit "
                + limits.maxDailyLossUsd();
    }

    /** Towards zero, so -9.999 is not shown as a reached limit of 10. */
    private static BigDecimal rounded(BigDecimal pnl) {
        return pnl == null ? null : pnl.setScale(2, RoundingMode.DOWN);
    }
}
