package com.vajra.coreservice.position;

import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Optional;
import org.springframework.stereotype.Component;

/** Where a position must be closed. The same distance for every position, whoever opened it. */
@Component
public class StopLoss {

    private final BigDecimal distance;
    private final InstrumentRepository instruments;

    public StopLoss(StopLossProperties properties, InstrumentRepository instruments) {
        this.distance = properties.distance();
        this.instruments = instruments;
    }

    /** Below the average entry of a long, above that of a short, on a whole tick; empty when flat. */
    public Optional<BigDecimal> priceOf(Position p) {
        if (p.size() == 0) {
            return Optional.empty();
        }
        BigDecimal factor = p.size() > 0 ? BigDecimal.ONE.subtract(distance) : BigDecimal.ONE.add(distance);
        BigDecimal exact = p.avgEntryPrice().multiply(factor);
        return instruments.find(p.instrumentId()).map(Instrument::tickSize)
                .map(tick -> exact.divide(tick, 0, RoundingMode.HALF_UP).multiply(tick));
    }

    public boolean reached(Position p, BigDecimal mark) {
        return priceOf(p).map(stop -> p.size() > 0 ? mark.compareTo(stop) <= 0 : mark.compareTo(stop) >= 0).orElse(false);
    }
}
