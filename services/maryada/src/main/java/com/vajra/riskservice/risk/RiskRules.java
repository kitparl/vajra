package com.vajra.riskservice.risk;

import java.math.BigDecimal;
import java.util.Set;

/** Deterministic, pure risk checks. No I/O, no clock, no randomness. */
public final class RiskRules {

    private static final Set<String> ALLOWED_VENUES = Set.of("PAPER", "DELTA_TESTNET");
    private static final Set<String> SOURCES = Set.of("MANUAL", "SIGNAL", "KILL_SWITCH", "STOP_LOSS");

    private RiskRules() {}

    public static Verdict evaluate(ApprovalRequest r, RiskLimits limits, boolean halted, long approvedLastMinute) {
        if (r.size() < 1 || r.openBuySize() < 0 || r.openSellSize() < 0
                || r.side() == null || !(r.side().equals("BUY") || r.side().equals("SELL"))
                || r.source() == null || !SOURCES.contains(r.source())) {
            return Verdict.reject("INVALID_REQUEST");
        }
        if (r.venue() == null || !ALLOWED_VENUES.contains(r.venue())) {
            return Verdict.reject("VENUE_NOT_ALLOWED");
        }
        if (r.source().equals("KILL_SWITCH") && r.reduceOnly()) {
            return Verdict.approve();
        }
        if (halted) {
            return Verdict.reject("HALTED");
        }
        if (r.source().equals("STOP_LOSS") && r.reduceOnly() && onlyCloses(r)) {
            return Verdict.approve();
        }
        if (!onlyCloses(r)) {
            if (r.dayPnl() == null) {
                return Verdict.reject("DAILY_PNL_UNKNOWN");
            }
            if (lossLimitReached(r.dayPnl(), limits)) {
                return Verdict.reject("DAILY_LOSS_LIMIT");
            }
        }
        if (r.size() > limits.maxOrderSize()) {
            return Verdict.reject("ORDER_SIZE_LIMIT");
        }
        try {
            long before = worstCase(r.currentPosition(), r.openBuySize(), r.openSellSize());
            long after = r.side().equals("BUY")
                    ? worstCase(r.currentPosition(), Math.addExact(r.openBuySize(), r.size()), r.openSellSize())
                    : worstCase(r.currentPosition(), r.openBuySize(), Math.addExact(r.openSellSize(), r.size()));
            if (after > before) {
                if (after > limits.maxAbsPosition()) {
                    return Verdict.reject("POSITION_LIMIT");
                }
                if (r.contractUsd() == null || r.otherExposureUsd() == null) {
                    return Verdict.reject("EXPOSURE_UNKNOWN");
                }
                BigDecimal total = r.otherExposureUsd().add(r.contractUsd().multiply(BigDecimal.valueOf(after)));
                if (total.compareTo(BigDecimal.valueOf(limits.maxTotalExposureUsd())) > 0) {
                    return Verdict.reject("TOTAL_EXPOSURE_LIMIT");
                }
            }
        } catch (ArithmeticException overflow) {
            return Verdict.reject("INVALID_REQUEST");
        }
        if (approvedLastMinute >= limits.maxOrdersPerMinute()) {
            return Verdict.reject("ORDER_RATE_LIMIT");
        }
        return Verdict.approve();
    }

    /** One definition for the approval rule and the monitor that presses the kill switch. */
    public static boolean lossLimitReached(BigDecimal dayPnl, RiskLimits limits) {
        return dayPnl.compareTo(BigDecimal.valueOf(limits.maxDailyLossUsd()).negate()) <= 0;
    }

    /** Contracts open, long or short, when all unfilled orders of one side fill and none of the other. */
    private static long worstCase(long position, long openBuys, long openSells) {
        return Math.max(Math.absExact(Math.addExact(position, openBuys)),
                Math.absExact(Math.subtractExact(position, openSells)));
    }

    /** The order makes the open position smaller or flat, and never turns it around. */
    private static boolean onlyCloses(ApprovalRequest r) {
        long closable = r.side().equals("BUY") ? -Math.max(r.currentPosition(), -Long.MAX_VALUE) : r.currentPosition();
        return r.size() <= closable;
    }
}
