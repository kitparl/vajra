package com.vajra.coreservice.instrument;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.connector.delta.DeltaApiException;
import java.math.BigDecimal;
import com.vajra.coreservice.testsupport.MutableClock;
import com.vajra.coreservice.testsupport.StubConnector;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

@ExtendWith(OutputCaptureExtension.class)
class InstrumentServiceTest {

    private final InstrumentRepository repository = mock(InstrumentRepository.class);
    private final MutableClock clock = new MutableClock(Instant.parse("2026-11-21T10:00:00Z"));
    private final InstrumentService service = new InstrumentService(repository, clock);

    @Test
    @SuppressWarnings("unchecked")
    void missingEnabledSymbolIsSkipped(CapturedOutput output) {
        FakeConnector connector = new FakeConnector(List.of(btc()), null);

        service.refresh(connector);

        ArgumentCaptor<List<Instrument>> saved = ArgumentCaptor.forClass(List.class);
        verify(repository).upsertAll(saved.capture());
        assertThat(saved.getValue()).extracting(Instrument::symbol).containsExactly("BTCUSD");
        assertThat(output).contains("WARN").contains("ETHUSD");
    }

    @Test
    void refreshSwallowsDeltaErrors() {
        DeltaApiException boom = new DeltaApiException("down", false, null);
        FakeConnector connector = new FakeConnector(List.of(), boom);

        assertThatCode(() -> service.scheduledRefresh(connector)).doesNotThrowAnyException();
        verify(repository, never()).upsertAll(any());
    }

    @Test
    void failedRefreshRetriesOnTheNextRun() {
        FakeConnector connector = new FakeConnector(List.of(btc()), new DeltaApiException("blip", false, null));
        service.scheduledRefresh(connector);

        connector.failure = null;
        clock.advance(Duration.ofMinutes(1));
        service.scheduledRefresh(connector);

        verify(repository).upsertAll(any());
    }

    @Test
    void successfulRefreshIsNotRepeatedForSixHours() {
        FakeConnector connector = new FakeConnector(List.of(btc()), null);
        service.scheduledRefresh(connector);
        clock.advance(Duration.ofHours(5));
        service.scheduledRefresh(connector);
        assertThat(connector.calls).isEqualTo(1);

        clock.advance(Duration.ofHours(1));
        service.scheduledRefresh(connector);

        assertThat(connector.calls).isEqualTo(2);
    }

    @Test
    void scheduledRefreshSwallowsDatabaseErrors() {
        org.mockito.Mockito.doThrow(new org.springframework.dao.DataAccessResourceFailureException("db down"))
                .when(repository).upsertAll(any());
        FakeConnector connector = new FakeConnector(List.of(btc()), null);

        assertThatCode(() -> service.scheduledRefresh(connector)).doesNotThrowAnyException();
    }

    @Test
    void eachExchangeIsRefreshedOnItsOwn() {
        FakeConnector broken = new FakeConnector(List.of(), new DeltaApiException("down", false, null));
        StubConnector other = new StubConnector(Venue.DERIBIT_TESTNET, "BTC_USDC-PERPETUAL") {
            @Override
            public List<Instrument> instruments() {
                return List.of(btc());
            }
        };

        service.scheduledRefresh(broken);
        service.scheduledRefresh(other);
        service.scheduledRefresh(broken);

        verify(repository).upsertAll(any());
        assertThat(broken.calls).as("the other's success does not count for this one").isEqualTo(2);
    }

    private static Instrument btc() {
        return new Instrument(Venue.DELTA_TESTNET, "BTCUSD", 84, "perpetual_futures", new BigDecimal("0.001"),
                new BigDecimal("0.1"), BigDecimal.ONE, new BigDecimal("0.0002"), new BigDecimal("0.0005"), true,
                Instant.parse("2026-11-21T10:00:00Z"));
    }

    private static final class FakeConnector extends StubConnector {
        final List<Instrument> instruments;
        RuntimeException failure;
        int calls;

        FakeConnector(List<Instrument> instruments, RuntimeException failure) {
            super(Venue.DELTA_TESTNET, "BTCUSD", "ETHUSD");
            this.instruments = instruments;
            this.failure = failure;
        }

        @Override
        public List<Instrument> instruments() {
            calls++;
            if (failure != null) {
                throw failure;
            }
            return instruments;
        }
    }
}
