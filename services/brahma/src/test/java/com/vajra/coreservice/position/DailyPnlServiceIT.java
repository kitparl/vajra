package com.vajra.coreservice.position;

import static org.assertj.core.api.Assertions.assertThat;

import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.NONE, properties = "vajra.scheduling.enabled=false")
class DailyPnlServiceIT {

    private static final Instant START = Instant.parse("2026-12-01T22:00:00Z");
    private static final LocalDate DAY = LocalDate.parse("2026-12-01");

    @TestConfiguration
    static class ClockOverride {
        @Bean
        @Primary
        MutableClock testClock() {
            return new MutableClock(START);
        }
    }

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    @DynamicPropertySource
    static void database(DynamicPropertyRegistry registry) {
        TestDatabase.registerAsServiceRole(POSTGRES, registry);
        registry.add("RISK_API_TOKEN", () -> "test-risk-token");
        registry.add("CORE_INTERNAL_TOKEN", () -> "test-internal-token");
    }

    @Autowired
    DailyPnlService daily;

    @Autowired
    PositionRepository positions;

    @Autowired
    InstrumentRepository instruments;

    @Autowired
    QuoteCache quotes;

    @Autowired
    MutableClock clock;

    @Autowired
    JdbcClient jdbc;

    private long instrumentId;

    @BeforeEach
    void resetData() {
        jdbc.sql("delete from pnl_day").update();
        jdbc.sql("delete from position").update();
        clock.advance(Duration.between(clock.instant(), START));
        instruments.upsertAll(List.of(new Instrument(Venue.DELTA_TESTNET, "BTCUSD", 84, "perpetual_futures",
                new BigDecimal("0.001"), new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"),
                new BigDecimal("0.0005"), true, START)));
        instrumentId = instruments.idOf(Venue.DELTA_TESTNET, "BTCUSD").orElseThrow();
    }

    @Test
    void theFirstDayStartsAtZeroWhateverWasLostBefore() {
        position(Venue.PAPER, 0, "-500", "4");

        assertPnl(DAY, "0");
        assertThat(daily.today(Venue.PAPER).venue()).isEqualTo(Venue.PAPER);
    }

    @Test
    void openLossRealisedLossAndFeesAllCount() {
        position(Venue.PAPER, 1, "0", "0");
        mark("50000");
        assertPnl(DAY, "0");

        mark("47000");
        assertPnl(DAY, "-3");

        position(Venue.PAPER, 0, "-4", "0.5");
        assertPnl(DAY, "-4.5");
    }

    @Test
    void theNextDayStartsFromTheLastValueOfTheDayBefore() {
        position(Venue.PAPER, 0, "0", "0");
        assertPnl(DAY, "0");
        position(Venue.PAPER, 0, "-7", "0");
        assertPnl(DAY, "-7");

        clock.advance(Duration.ofHours(2));

        assertPnl(DAY.plusDays(1), "0");
        position(Venue.PAPER, 0, "-9", "0");
        assertPnl(DAY.plusDays(1), "-2");
    }

    @Test
    void aLossWhileNobodyLookedCountsOnTheDayOfWaking() {
        position(Venue.PAPER, 1, "0", "0");
        mark("50000");
        assertPnl(DAY, "0");

        clock.advance(Duration.ofDays(4));
        mark("38000");

        assertPnl(DAY.plusDays(4), "-12");
    }

    @Test
    void aFlatBookNeedsNoQuote() {
        clock.advance(Duration.ofMinutes(5)); // any quote of an earlier test is stale now
        position(Venue.PAPER, 0, "-1", "0");

        assertPnl(DAY, "0");
    }

    @Test
    void anOpenPositionWithoutAFreshQuoteIsUnknownAndStoresNothing() {
        position(Venue.PAPER, 1, "0", "0");
        mark("50000");
        clock.advance(QuoteCache.MAX_AGE.plusSeconds(1));

        assertThat(daily.today(Venue.PAPER)).isEqualTo(new DailyPnl(Venue.PAPER, DAY, null));
        assertThat(rows()).isZero();
    }

    @Test
    void venuesDoNotMix() {
        position(Venue.DELTA_TESTNET, 0, "0", "0");
        position(Venue.PAPER, 0, "0", "0");
        assertPnl(DAY, "0");
        daily.today(Venue.DELTA_TESTNET);

        position(Venue.DELTA_TESTNET, 0, "-30", "0");

        assertPnl(DAY, "0");
        assertThat(daily.today(Venue.DELTA_TESTNET).pnl()).isEqualByComparingTo("-30");
    }

    @Test
    void theJobRecordsTheVenueOfTheTradingMode() {
        daily.record();

        assertThat(jdbc.sql("select venue from pnl_day").query(String.class).list()).containsExactly("PAPER");
    }

    private void assertPnl(LocalDate day, String expected) {
        DailyPnl found = daily.today(Venue.PAPER);
        assertThat(found.day()).isEqualTo(day);
        assertThat(found.pnl()).isEqualByComparingTo(expected);
    }

    private void position(Venue venue, long size, String realized, String fees) {
        long version = positions.find(venue, instrumentId).map(Position::version).orElse(0L);
        positions.save(new Position(venue, instrumentId, "BTCUSD", size,
                size == 0 ? BigDecimal.ZERO : new BigDecimal("50000"), new BigDecimal(realized), new BigDecimal(fees),
                clock.instant(), version));
    }

    private void mark(String price) {
        BigDecimal p = new BigDecimal(price);
        quotes.put(new Quote("BTCUSD", p, p, p, clock.instant(), clock.instant()));
    }

    private int rows() {
        return jdbc.sql("select count(*) from pnl_day").query(Integer.class).single();
    }
}
