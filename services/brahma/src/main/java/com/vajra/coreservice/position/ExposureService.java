package com.vajra.coreservice.position;

import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.instrument.Instrument;
import com.vajra.coreservice.instrument.InstrumentRepository;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.oms.OrderRepository;
import com.vajra.coreservice.oms.Side;
import java.math.BigDecimal;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.springframework.stereotype.Service;

/** What is open around an order, in contracts and USD. risk-service decides what is too much. */
@Service
public class ExposureService {

    /** Position and unfilled orders of one instrument; long positive, short negative. */
    private record Open(String symbol, long position, long buys, long sells) {

        /** All resting orders of one side fill and none of the other. */
        long worstCase() {
            return Math.max(Math.absExact(Math.addExact(position, buys)), Math.absExact(Math.subtractExact(position, sells)));
        }
    }

    private final OrderRepository orders;
    private final PositionRepository positions;
    private final InstrumentRepository instruments;
    private final QuoteCache quotes;

    ExposureService(OrderRepository orders, PositionRepository positions, InstrumentRepository instruments,
            QuoteCache quotes) {
        this.orders = orders;
        this.positions = positions;
        this.instruments = instruments;
        this.quotes = quotes;
    }

    /**
     * Reads orders before positions: a fill in between is then counted twice for a moment instead of not at all.
     * Resting reduce-only orders are left out, because core cancels them at the fill when they would open something.
     */
    public Exposure around(Order order) {
        List<Order> unfilled = orders.findNotTerminal().stream()
                .filter(o -> o.venue() == order.venue() && !o.reduceOnly() && !o.id().equals(order.id()))
                .toList();
        Map<Long, Open> byInstrument = new HashMap<>();
        for (Position p : positions.findAll()) {
            if (p.venue() == order.venue()) {
                byInstrument.put(p.instrumentId(), new Open(p.symbol(), p.size(), 0, 0));
            }
        }
        for (Order o : unfilled) {
            byInstrument.merge(o.instrumentId(), of(o), ExposureService::add);
        }
        Open own = byInstrument.remove(order.instrumentId());
        return new Exposure(own == null ? 0 : own.buys(), own == null ? 0 : own.sells(),
                contractUsd(order.instrumentId(), order.symbol()).orElse(null), total(byInstrument).orElse(null));
    }

    private static Open of(Order o) {
        long left = o.size() - o.filledSize();
        return o.side() == Side.BUY ? new Open(o.symbol(), 0, left, 0) : new Open(o.symbol(), 0, 0, left);
    }

    private static Open add(Open a, Open b) {
        return new Open(a.symbol(), a.position() + b.position(), Math.addExact(a.buys(), b.buys()),
                Math.addExact(a.sells(), b.sells()));
    }

    /** Empty when a symbol with something open has no fresh price. */
    private Optional<BigDecimal> total(Map<Long, Open> byInstrument) {
        BigDecimal sum = BigDecimal.ZERO;
        for (Map.Entry<Long, Open> entry : byInstrument.entrySet()) {
            long size = entry.getValue().worstCase();
            if (size == 0) {
                continue;
            }
            Optional<BigDecimal> contract = contractUsd(entry.getKey(), entry.getValue().symbol());
            if (contract.isEmpty()) {
                return Optional.empty();
            }
            sum = sum.add(contract.get().multiply(BigDecimal.valueOf(size)));
        }
        return Optional.of(sum);
    }

    private Optional<BigDecimal> contractUsd(long instrumentId, String symbol) {
        return quotes.fresh(symbol, QuoteCache.MAX_AGE).map(Quote::markPrice)
                .flatMap(mark -> instruments.find(instrumentId).map(Instrument::contractValue).map(mark::multiply));
    }
}
