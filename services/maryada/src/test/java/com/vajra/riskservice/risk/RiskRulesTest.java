package com.vajra.riskservice.risk;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import org.junit.jupiter.api.Test;

class RiskRulesTest {

    private static final RiskLimits LIMITS = new RiskLimits(1, 5, 10, 10, 150);

    private static ApprovalRequest req(String venue, String side, long size, String source, boolean reduceOnly, long position) {
        return req(venue, side, size, source, reduceOnly, position, "0");
    }

    private static ApprovalRequest req(String venue, String side, long size, String source, boolean reduceOnly,
            long position, String dayPnl) {
        return new ApprovalRequest("c1", venue, "BTCUSD", side, size, "MARKET", BigDecimal.ONE, reduceOnly, source,
                position, dayPnl == null ? null : new BigDecimal(dayPnl), 0L, 0L, BigDecimal.ONE, BigDecimal.ZERO);
    }

    /** {@code resting}: contracts of unfilled BUY and SELL orders of the same symbol; larger orders are allowed here. */
    private static String around(String side, long size, long position, long[] resting, String contractUsd,
            String otherUsd) {
        ApprovalRequest r = new ApprovalRequest("c1", "PAPER", "BTCUSD", side, size, "MARKET", null, false, "SIGNAL",
                position, BigDecimal.ZERO, resting[0], resting[1], contractUsd == null ? null : new BigDecimal(contractUsd),
                otherUsd == null ? null : new BigDecimal(otherUsd));
        Verdict v = RiskRules.evaluate(r, new RiskLimits(10, 5, 10, 10, 150), false, 0);
        return v.approved() ? "APPROVED" : v.reason();
    }

    private static final long[] NONE = {0, 0};

    private static ApprovalRequest manual(String side, long size, long position, String dayPnl) {
        return req("PAPER", side, size, "MANUAL", false, position, dayPnl);
    }

    private static Verdict eval(ApprovalRequest r, boolean halted, long approved) {
        return RiskRules.evaluate(r, LIMITS, halted, approved);
    }

    private static ApprovalRequest buy(long position) {
        return req("PAPER", "BUY", 1, "MANUAL", false, position);
    }

    @Test
    void approvesWithinLimits() {
        Verdict v = eval(buy(0), false, 0);
        assertThat(v.approved()).isTrue();
        assertThat(v.reason()).isNull();
    }

    @Test
    void haltedRejectsNormalOrders() {
        assertThat(eval(buy(0), true, 0)).isEqualTo(new Verdict(false, "HALTED"));
    }

    @Test
    void flattenIsApprovedWhileHaltedAndIgnoresSizeAndRate() {
        Verdict v = eval(req("PAPER", "SELL", 5, "KILL_SWITCH", true, 5), true, 10);
        assertThat(v.approved()).isTrue();
    }

    @Test
    void killSwitchSourceWithoutReduceOnlyIsNotExempt() {
        assertThat(eval(req("PAPER", "BUY", 1, "KILL_SWITCH", false, 0), true, 0).reason()).isEqualTo("HALTED");
    }

    @Test
    void unknownVenueRejected() {
        assertThat(eval(req("BINANCE", "BUY", 1, "MANUAL", false, 0), false, 0))
                .isEqualTo(new Verdict(false, "VENUE_NOT_ALLOWED"));
    }

    @Test
    void deltaTestnetAllowed() {
        assertThat(eval(req("DELTA_TESTNET", "BUY", 1, "MANUAL", false, 0), false, 0).approved()).isTrue();
    }

    @Test
    void dailyLossLimitStopsOrdersThatOpen() {
        assertThat(eval(manual("BUY", 1, 0, "-9.99"), false, 0).approved()).isTrue();
        assertThat(eval(manual("BUY", 1, 0, "-10"), false, 0)).isEqualTo(new Verdict(false, "DAILY_LOSS_LIMIT"));
        assertThat(eval(manual("BUY", 1, 0, "-10.00"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
        assertThat(eval(manual("SELL", 1, 0, "-11"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
        assertThat(eval(manual("BUY", 1, 1, "-50"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
        assertThat(eval(manual("SELL", 1, -1, "-50"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
    }

    @Test
    void unknownDailyPnlStopsOrdersThatOpen() {
        assertThat(eval(manual("BUY", 1, 0, null), false, 0)).isEqualTo(new Verdict(false, "DAILY_PNL_UNKNOWN"));
    }

    @Test
    void closingIsAllowedWhateverTheDailyPnl() {
        for (String pnl : new String[] {"-50", null}) {
            assertThat(eval(manual("SELL", 1, 1, pnl), false, 0).approved()).isTrue();
            assertThat(eval(manual("BUY", 1, -3, pnl), false, 0).approved()).isTrue();
            assertThat(eval(req("PAPER", "SELL", 5, "KILL_SWITCH", true, 5, pnl), true, 0).approved()).isTrue();
        }
    }

    @Test
    void sellingMoreThanIsHeldIsNotClosing() {
        assertThat(eval(manual("SELL", 2, 1, "-50"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
        assertThat(eval(manual("SELL", 2, 1, null), false, 0).reason()).isEqualTo("DAILY_PNL_UNKNOWN");
    }

    @Test
    void haltedIsReportedBeforeTheDailyLoss() {
        assertThat(eval(manual("BUY", 1, 0, "-50"), true, 0).reason()).isEqualTo("HALTED");
    }

    @Test
    void orderSizeLimit() {
        assertThat(eval(req("PAPER", "BUY", 2, "MANUAL", false, 0), false, 0).reason()).isEqualTo("ORDER_SIZE_LIMIT");
    }

    @Test
    void positionLimit() {
        assertThat(eval(buy(5), false, 0).reason()).isEqualTo("POSITION_LIMIT");
        assertThat(eval(req("PAPER", "SELL", 1, "MANUAL", false, -5), false, 0).reason()).isEqualTo("POSITION_LIMIT");
        assertThat(eval(req("PAPER", "SELL", 1, "MANUAL", false, 5), false, 0).approved()).isTrue();
        assertThat(eval(buy(0), false, 0).approved()).isTrue();
    }

    @Test
    void totalExposureUpToTheLimitIsAllowed() {
        assertThat(around("BUY", 1, 0, NONE, "50", "100")).isEqualTo("APPROVED");
        assertThat(around("BUY", 1, 0, NONE, "50.01", "100")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
        assertThat(around("SELL", 1, 0, NONE, "50.01", "100")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
        assertThat(around("BUY", 1, 2, NONE, "50", "0")).isEqualTo("APPROVED");
        assertThat(around("BUY", 1, 2, NONE, "50", "0.01")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
    }

    @Test
    void anOrderThatDoesNotRaiseTheExposurePassesAboveTheLimit() {
        assertThat(around("SELL", 1, 1, NONE, "50", "200")).isEqualTo("APPROVED");
        assertThat(around("SELL", 1, 3, NONE, "60", "0")).isEqualTo("APPROVED");
        assertThat(around("BUY", 1, -3, NONE, "60", "0")).isEqualTo("APPROVED");
        assertThat(around("SELL", 2, 1, NONE, "50", "200")).isEqualTo("APPROVED"); // as much short as it was long
        assertThat(around("SELL", 3, 1, NONE, "50", "200")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
        assertThat(around("BUY", 1, 3, NONE, "60", "0")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
    }

    @Test
    void unfilledOrdersOfTheSameSymbolCount() {
        assertThat(around("BUY", 1, 0, new long[] {2, 0}, "50", "0")).isEqualTo("APPROVED");
        assertThat(around("BUY", 1, 0, new long[] {3, 0}, "50", "0")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
        assertThat(around("BUY", 1, 0, new long[] {0, 3}, "50", "0")).isEqualTo("APPROVED"); // still 3 short at worst
        assertThat(around("SELL", 1, 1, new long[] {0, 1}, "50", "200")).isEqualTo("APPROVED");
        assertThat(around("SELL", 1, 1, new long[] {0, 2}, "50", "200")).isEqualTo("TOTAL_EXPOSURE_LIMIT");
    }

    @Test
    void positionLimitCountsUnfilledOrders() {
        assertThat(around("BUY", 1, 1, new long[] {3, 0}, "1", "0")).isEqualTo("APPROVED");
        assertThat(around("BUY", 1, 1, new long[] {4, 0}, "1", "0")).isEqualTo("POSITION_LIMIT");
        assertThat(around("SELL", 1, 0, new long[] {0, 5}, "1", "0")).isEqualTo("POSITION_LIMIT");
    }

    @Test
    void unknownExposureStopsOnlyOrdersThatRaiseIt() {
        assertThat(around("BUY", 1, 0, NONE, null, "0")).isEqualTo("EXPOSURE_UNKNOWN");
        assertThat(around("BUY", 1, 0, NONE, "50", null)).isEqualTo("EXPOSURE_UNKNOWN");
        assertThat(around("SELL", 1, 1, NONE, null, null)).isEqualTo("APPROVED");
        assertThat(around("BUY", 2, -3, NONE, null, null)).isEqualTo("APPROVED");
    }

    @Test
    void impossibleOpenOrderSizesAreRejected() {
        assertThat(around("BUY", 1, 0, new long[] {Long.MAX_VALUE, 0}, "50", "0")).isEqualTo("INVALID_REQUEST");
        assertThat(around("SELL", 1, 0, new long[] {0, Long.MAX_VALUE}, "50", "0")).isEqualTo("INVALID_REQUEST");
        assertThat(around("BUY", 1, 0, new long[] {-1, 0}, "50", "0")).isEqualTo("INVALID_REQUEST");
        assertThat(around("BUY", 1, 0, new long[] {0, -1}, "50", "0")).isEqualTo("INVALID_REQUEST");
    }

    @Test
    void theOrderRateIsCheckedAfterTheExposure() {
        ApprovalRequest r = new ApprovalRequest("c1", "PAPER", "BTCUSD", "BUY", 1, "MARKET", null, false, "MANUAL", 0,
                BigDecimal.ZERO, 0L, 0L, new BigDecimal("200"), BigDecimal.ZERO);

        assertThat(eval(r, false, 10).reason()).isEqualTo("TOTAL_EXPOSURE_LIMIT");
    }

    @Test
    void orderRateLimit() {
        assertThat(eval(buy(0), false, 10).reason()).isEqualTo("ORDER_RATE_LIMIT");
        assertThat(eval(buy(0), false, 9).approved()).isTrue();
    }

    @Test
    void invalidSideRejected() {
        assertThat(eval(req("PAPER", "HOLD", 1, "MANUAL", false, 0), false, 0).reason()).isEqualTo("INVALID_REQUEST");
    }

    @Test
    void invalidSourceAndNullSideRejected() {
        assertThat(eval(req("PAPER", "BUY", 1, "BOT", false, 0), false, 0).reason()).isEqualTo("INVALID_REQUEST");
        assertThat(eval(req("PAPER", null, 1, "MANUAL", false, 0), false, 0).reason()).isEqualTo("INVALID_REQUEST");
    }

    @Test
    void positionOverflowIsRejected() {
        assertThat(eval(buy(Long.MAX_VALUE), false, 0)).isEqualTo(new Verdict(false, "INVALID_REQUEST"));
        assertThat(eval(req("PAPER", "SELL", 1, "MANUAL", false, Long.MIN_VALUE), false, 0))
                .isEqualTo(new Verdict(false, "INVALID_REQUEST"));
    }

    @Test
    void nonPositiveSizeIsRejected() {
        assertThat(eval(req("PAPER", "BUY", 0, "MANUAL", false, 0), false, 0).reason()).isEqualTo("INVALID_REQUEST");
        assertThat(eval(req("PAPER", "BUY", -5, "MANUAL", false, 5), false, 0).reason()).isEqualTo("INVALID_REQUEST");
    }

    /** Everything a closing order may lack or exceed: day P&L, the two amounts, size and order rate. */
    private static ApprovalRequest stopLoss(String side, long size, boolean reduceOnly, long position, String dayPnl) {
        return new ApprovalRequest("c1", "PAPER", "BTCUSD", side, size, "MARKET", null, reduceOnly, "STOP_LOSS",
                position, dayPnl == null ? null : new BigDecimal(dayPnl), 0L, 0L, null, null);
    }

    @Test
    void stopLossClosesWhateverTheLimitsSay() {
        for (String pnl : new String[] {"-50", null}) {
            assertThat(eval(stopLoss("SELL", 5, true, 5, pnl), false, 10).approved()).isTrue();
            assertThat(eval(stopLoss("BUY", 5, true, -5, pnl), false, 10).approved()).isTrue();
        }
    }

    @Test
    void stopLossIsRefusedWhileHalted() {
        assertThat(eval(stopLoss("SELL", 1, true, 1, "0"), true, 0).reason()).isEqualTo("HALTED");
    }

    @Test
    void stopLossThatOpensGetsTheNormalRules() {
        assertThat(eval(stopLoss("SELL", 2, true, 1, "0"), false, 0).reason()).isEqualTo("ORDER_SIZE_LIMIT");
        assertThat(eval(stopLoss("BUY", 1, true, 1, "-50"), false, 0).reason()).isEqualTo("DAILY_LOSS_LIMIT");
        assertThat(eval(stopLoss("SELL", 5, false, 5, "0"), false, 0).reason()).isEqualTo("ORDER_SIZE_LIMIT");
    }
}
