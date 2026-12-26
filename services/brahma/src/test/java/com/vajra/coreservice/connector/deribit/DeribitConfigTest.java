package com.vajra.coreservice.connector.deribit;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Clock;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

class DeribitConfigTest {

    private final ApplicationContextRunner app = new ApplicationContextRunner()
            .withUserConfiguration(DeribitConfig.class)
            .withBean(Clock.class, Clock::systemUTC);

    @Test
    void offByDefault() {
        app.run(context -> assertThat(context).hasNotFailed().doesNotHaveBean(DeribitConnector.class));
    }

    @Test
    void disabledHasNoConnector() {
        app.withPropertyValues("vajra.deribit.testnet=disabled")
                .run(context -> assertThat(context).hasNotFailed().doesNotHaveBean(DeribitConnector.class));
    }

    @Test
    void enabledHasTheConnector() {
        app.withPropertyValues("vajra.deribit.testnet=enabled")
                .run(context -> assertThat(context).hasSingleBean(DeribitConnector.class));
    }

    @ParameterizedTest
    @ValueSource(strings = {"yes", "true", "ENABLED", ""})
    void anyOtherValueStopsTheStart(String value) {
        app.withPropertyValues("vajra.deribit.testnet=" + value).run(context -> assertThat(context).hasFailed()
                .getFailure().rootCause().hasMessageContaining("DERIBIT_TESTNET"));
    }
}
