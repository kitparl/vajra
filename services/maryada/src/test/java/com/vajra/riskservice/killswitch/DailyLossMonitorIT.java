package com.vajra.riskservice.killswitch;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.doReturn;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.vajra.riskservice.TestDatabase;
import com.vajra.riskservice.risk.KillSwitchRepository;
import com.vajra.riskservice.risk.RiskLimitRepository;
import java.math.BigDecimal;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.List;
import javax.sql.DataSource;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers
class DailyLossMonitorIT {

    private static final Instant NOON = Instant.parse("2026-12-26T12:00:00Z");
    private static final LocalDate TODAY = LocalDate.parse("2026-12-26");
    private static final String AUTO_KILL = "KILL|DAILY_LOSS_LIMIT: -10.42 USD on 2026-12-26, limit 10|null";
    private static final String CLOSED = "FLATTEN|DAILY_LOSS_LIMIT: -10.42 USD on 2026-12-26, limit 10|true";
    private static final String NOT_CLOSED = "FLATTEN|DAILY_LOSS_LIMIT: -10.42 USD on 2026-12-26, limit 10|false";

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    private static DataSource dataSource;

    private final MutableClock clock = new MutableClock();
    private final CoreClient core = mock(CoreClient.class);
    private JdbcClient jdbc;
    private KillSwitchService killSwitch;
    private DailyLossMonitor monitor;

    @BeforeAll
    static void migrate() {
        dataSource = TestDatabase.migratedDataSource(POSTGRES);
    }

    @BeforeEach
    void setUp() {
        jdbc = JdbcClient.create(dataSource);
        jdbc.sql("delete from kill_switch_event").update();
        jdbc.sql("update kill_switch set halted = false where id = 1").update();
        when(core.kill(anyString())).thenReturn(new CoreClient.KillResult(0, 1, true));
        restart();
    }

    /** A new object has no memory of its own, like the service after a restart. */
    private void restart() {
        KillSwitchRepository repository = new KillSwitchRepository(jdbc);
        killSwitch = new KillSwitchService(
                repository, core, new TransactionTemplate(new JdbcTransactionManager(dataSource)), clock);
        monitor = new DailyLossMonitor(core, killSwitch, repository, new RiskLimitRepository(jdbc), clock);
    }

    private void pnl(LocalDate day, String pnl) {
        doReturn(new CoreClient.DailyPnl(day, pnl == null ? null : new BigDecimal(pnl))).when(core).dailyPnl();
    }

    private void coreIsDown() {
        doThrow(new CoreUnavailableException("down", null)).when(core).dailyPnl();
    }

    private void checkEveryMinuteFor(int minutes) {
        for (int i = 0; i < minutes; i++) {
            clock.advance(Duration.ofMinutes(1));
            monitor.check();
        }
    }

    private List<String> events() {
        return jdbc.sql("select action || '|' || reason || '|' || coalesce(flattened::text, 'null')"
                + " from kill_switch_event order by id").query(String.class).list();
    }

    private boolean halted() {
        return killSwitch.status().halted();
    }

    @Test
    void smallerLossDoesNothing() {
        pnl(TODAY, "-9.999");

        monitor.check();

        assertThat(halted()).isFalse();
        assertThat(events()).isEmpty();
        // never shown as -10.00 before the limit is really reached
        assertThat(monitor.newest()).isEqualTo(new DailyLoss(TODAY, new BigDecimal("-9.99"), 10));
    }

    @Test
    void nothingIsShownBeforeTheFirstCheck() {
        assertThat(monitor.newest()).isNull();
    }

    @Test
    void lossAtTheLimitKillsOnce() {
        pnl(TODAY, "-10");

        monitor.check();
        monitor.check();

        assertThat(halted()).isTrue();
        assertThat(events()).containsExactly(
                "KILL|DAILY_LOSS_LIMIT: -10.00 USD on 2026-12-26, limit 10|null",
                "FLATTEN|DAILY_LOSS_LIMIT: -10.00 USD on 2026-12-26, limit 10|true");
        verify(core, times(1)).kill(anyString());
    }

    @Test
    void noSecondKillOnTheSameDayAfterResumeOrRestart() {
        pnl(TODAY, "-10.42");
        monitor.check();
        killSwitch.resume("I looked");

        monitor.check();
        restart();
        monitor.check();

        assertThat(halted()).isFalse();
        assertThat(events()).containsExactly(AUTO_KILL, CLOSED, "RESUME|I looked|null");
    }

    @Test
    void nextUtcDayKillsAgain() {
        pnl(TODAY, "-10.42");
        monitor.check();
        killSwitch.resume("I looked");

        clock.advance(Duration.ofHours(13));
        pnl(TODAY.plusDays(1), "-12");
        monitor.check();

        assertThat(halted()).isTrue();
        assertThat(events()).contains("KILL|DAILY_LOSS_LIMIT: -12.00 USD on 2026-12-27, limit 10|null");
    }

    @Test
    void killWrittenJustAfterMidnightForTheOldDayDoesNotCoverTheNewDay() {
        clock.advance(Duration.ofHours(12).plusSeconds(1));
        pnl(TODAY, "-10.42");
        monitor.check();
        killSwitch.resume("I looked");

        pnl(TODAY.plusDays(1), "-12");
        monitor.check();

        assertThat(halted()).isTrue();
    }

    @Test
    void failedClosingIsTriedAgainUntilConfirmed() {
        pnl(TODAY, "-10.42");
        when(core.kill(anyString()))
                .thenThrow(new CoreUnavailableException("down", null))
                .thenThrow(new CoreUnavailableException("down", null))
                .thenReturn(new CoreClient.KillResult(0, 1, false))
                .thenReturn(new CoreClient.KillResult(0, 1, true));

        monitor.check();
        assertThat(halted()).isTrue();
        coreIsDown();
        monitor.check();
        restart();
        monitor.check();
        assertThat(events()).containsExactly(AUTO_KILL, NOT_CLOSED);

        monitor.check();
        monitor.check();

        assertThat(halted()).isTrue();
        assertThat(events()).containsExactly(AUTO_KILL, NOT_CLOSED, CLOSED);
        verify(core, times(4)).kill("DAILY_LOSS_LIMIT: -10.42 USD on 2026-12-26, limit 10");
    }

    @Test
    void resumeByAPersonEndsTheRetries() {
        pnl(TODAY, "-10.42");
        when(core.kill(anyString())).thenThrow(new CoreUnavailableException("down", null));
        monitor.check();
        killSwitch.resume("I close it myself");

        monitor.check();

        verify(core, times(1)).kill(anyString());
        assertThat(halted()).isFalse();
    }

    @Test
    void closingAgainAfterAResumeDoesNotReachCore() {
        assertThat(killSwitch.flattenAgain("late")).isFalse();

        verify(core, times(0)).kill(anyString());
        assertThat(events()).isEmpty();
    }

    @Test
    void killByAPersonIsNeverRetried() {
        pnl(TODAY, "-1");
        when(core.kill(anyString())).thenThrow(new CoreUnavailableException("down", null));
        killSwitch.kill("manual stop");

        monitor.check();

        verify(core, times(1)).kill(anyString());
        assertThat(halted()).isTrue();
    }

    @Test
    void shortOutageIsQuiet() {
        coreIsDown();
        monitor.check();

        checkEveryMinuteFor(4);

        assertThat(events()).isEmpty();
        assertThat(monitor.newest()).isEqualTo(new DailyLoss(null, null, 10));
    }

    @Test
    void longOutageIsReportedOncePerOutage() {
        coreIsDown();
        monitor.check();
        checkEveryMinuteFor(60);
        String unreachable = "DAILY_PNL_UNKNOWN|core-service does not answer|null";
        assertThat(events()).containsExactly(unreachable);

        pnl(TODAY, "-1");
        monitor.check();
        pnl(TODAY, null);
        monitor.check();
        checkEveryMinuteFor(60);

        assertThat(events()).containsExactly(
                unreachable, "DAILY_PNL_UNKNOWN|an open position has no fresh price|null");
        assertThat(monitor.newest()).isEqualTo(new DailyLoss(TODAY, null, 10));
        assertThat(halted()).isFalse();
    }

    @Test
    void unexpectedErrorCountsAsUnknownAndDoesNotEscape() {
        when(core.dailyPnl()).thenThrow(new IllegalStateException("bug"));
        monitor.check();

        checkEveryMinuteFor(5);

        assertThat(events()).containsExactly("DAILY_PNL_UNKNOWN|core-service does not answer|null");
    }

    @Test
    void failingDatabaseDoesNotEscape() {
        pnl(TODAY, "-10.42");
        jdbc.sql("alter table risk_limit rename to risk_limit_away").update();
        try {
            monitor.check();
        } finally {
            jdbc.sql("alter table risk_limit_away rename to risk_limit").update();
        }
        monitor.check();

        assertThat(halted()).isTrue();
    }

    private static final class MutableClock extends Clock {
        private Instant now = NOON;

        void advance(Duration by) {
            now = now.plus(by);
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }
}
