package com.vajra.coreservice.instrument;

import static org.assertj.core.api.Assertions.assertThat;

import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.testsupport.TestDatabase;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Set;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers
class InstrumentRepositoryIT {

    @Container
    static final PostgreSQLContainer POSTGRES = TestDatabase.create();

    static InstrumentRepository repository;

    @BeforeAll
    static void migrate() {
        repository = new InstrumentRepository(JdbcClient.create(TestDatabase.migratedDataSource(POSTGRES)));
    }

    @Test
    void upsertUpdatesExistingRow() {
        repository.upsertAll(List.of(instrument("BTCUSD", "0.5", true), instrument("SOLUSD", "0.01", false)));
        repository.upsertAll(List.of(instrument("BTCUSD", "1.0", true)));

        List<Instrument> btc = repository.findAll().stream().filter(i -> i.symbol().equals("BTCUSD")).toList();
        assertThat(btc).hasSize(1);
        assertThat(btc.getFirst().tickSize()).isEqualByComparingTo("1.0");
        assertThat(btc.getFirst().contractValue()).isEqualByComparingTo("0.001");
        assertThat(repository.findTradingEnabled()).extracting(Instrument::symbol).containsExactly("BTCUSD");
        assertThat(repository.find(Venue.DELTA_TESTNET, "SOLUSD")).isPresent();
        assertThat(repository.find(Venue.DELTA_TESTNET, "NOPE")).isEmpty();
    }

    @Test
    void disableOtherVenuesStopsOnlyTheirInstruments() {
        repository.upsertAll(List.of(instrument("BTCUSD", "0.5", true),
                instrument(Venue.DERIBIT_TESTNET, "BTC_USDC-PERPETUAL", "0.1", true)));

        repository.disableOtherVenues(Set.of(Venue.DELTA_TESTNET, Venue.DERIBIT_TESTNET));
        assertThat(repository.findTradingEnabled()).extracting(Instrument::symbol)
                .containsExactlyInAnyOrder("BTCUSD", "BTC_USDC-PERPETUAL");

        repository.disableOtherVenues(Set.of(Venue.DELTA_TESTNET));
        assertThat(repository.findTradingEnabled()).extracting(Instrument::symbol).containsExactly("BTCUSD");
        assertThat(repository.find(Venue.DERIBIT_TESTNET, "BTC_USDC-PERPETUAL")).isPresent();
    }

    /** Orders name only a symbol; if two exchanges list it, the one that is switched on counts. */
    @Test
    void findBySymbolPrefersTheTradableOne() {
        repository.upsertAll(List.of(instrument("SAMEUSD", "0.5", false), instrument(Venue.DERIBIT_TESTNET, "SAMEUSD", "0.1", true)));
        assertThat(repository.findBySymbol("SAMEUSD")).map(Instrument::venue).contains(Venue.DERIBIT_TESTNET);

        repository.upsertAll(List.of(instrument("SAMEUSD", "0.5", true), instrument(Venue.DERIBIT_TESTNET, "SAMEUSD", "0.1", false)));
        assertThat(repository.findBySymbol("SAMEUSD")).map(Instrument::venue).contains(Venue.DELTA_TESTNET);
        assertThat(repository.findBySymbol("NOPE")).isEmpty();
        repository.upsertAll(List.of(instrument("SAMEUSD", "0.5", false)));
    }

    @Test
    void findByIdReturnsThatInstrument() {
        repository.upsertAll(List.of(instrument("IDUSD", "0.5", false)));
        long id = repository.idOf(Venue.DELTA_TESTNET, "IDUSD").orElseThrow();

        assertThat(repository.find(id)).map(Instrument::symbol).contains("IDUSD");
        assertThat(repository.find(-1)).isEmpty();
    }

    private static Instrument instrument(String symbol, String tick, boolean enabled) {
        return instrument(Venue.DELTA_TESTNET, symbol, tick, enabled);
    }

    private static Instrument instrument(Venue venue, String symbol, String tick, boolean enabled) {
        return new Instrument(venue, symbol, symbol.hashCode(), "perpetual_futures",
                new BigDecimal("0.001"), new BigDecimal(tick), BigDecimal.ONE, new BigDecimal("0.0002"),
                new BigDecimal("0.0005"), enabled, Instant.parse("2026-11-21T10:00:00Z"));
    }
}
