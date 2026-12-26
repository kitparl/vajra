package com.vajra.coreservice.oms;

import com.vajra.coreservice.alert.AlertCode;
import com.vajra.coreservice.alert.AlertPublisher;
import com.vajra.coreservice.connector.Quote;
import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.marketdata.QuoteCache;
import com.vajra.coreservice.position.Position;
import com.vajra.coreservice.position.PositionRepository;
import com.vajra.coreservice.position.StopLoss;
import com.vajra.coreservice.risk.TradingStateRepository;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * Every second, closes each open position whose mark price has been beyond its {@link StopLoss} for {@link #HOLD}. One
 * false price therefore closes nothing. What it has seen is kept in memory only: after a restart the time starts again.
 * One position that fails never stops the others. While trading is halted it does nothing, the kill switch closes.
 */
@Component
class StopLossMonitor {

    /** Between the first and the newest quote beyond the stop, and between two tries to close. */
    static final Duration HOLD = Duration.ofSeconds(10);

    private static final Duration ALERT_WINDOW = Duration.ofHours(1);
    private static final Logger log = LoggerFactory.getLogger(StopLossMonitor.class);

    private record Key(Venue venue, long instrumentId) {}

    /** {@code since} and {@code newest}: when quotes beyond the stop were received; {@code tried} is null before the first try. */
    private record Beyond(boolean isLong, Instant since, Instant newest, Instant tried) {}

    private final StopLoss stopLoss;
    private final PositionCloser closer;
    private final OrderRepository orders;
    private final PositionRepository positions;
    private final TradingStateRepository tradingState;
    private final QuoteCache quotes;
    private final AlertPublisher alerts;
    private final Clock clock;
    /** Used by the one scheduler thread only. */
    private final Map<Key, Beyond> beyond = new HashMap<>();

    StopLossMonitor(StopLoss stopLoss, PositionCloser closer, OrderRepository orders, PositionRepository positions,
            TradingStateRepository tradingState, QuoteCache quotes, AlertPublisher alerts, Clock clock) {
        this.stopLoss = stopLoss;
        this.closer = closer;
        this.orders = orders;
        this.positions = positions;
        this.tradingState = tradingState;
        this.quotes = quotes;
        this.alerts = alerts;
        this.clock = clock;
    }

    @Scheduled(fixedDelayString = "PT1S")
    void run() {
        if (tradingState.halted()) {
            beyond.clear();
            return;
        }
        Set<Key> open = new HashSet<>();
        for (Position position : positions.findAll()) {
            if (position.size() == 0) {
                continue;
            }
            Key key = new Key(position.venue(), position.instrumentId());
            open.add(key);
            try {
                check(key, position);
            } catch (RuntimeException e) {
                log.error("Stop loss check of {} on {} failed", position.symbol(), position.venue(), e);
            }
        }
        beyond.keySet().retainAll(open);
    }

    private void check(Key key, Position position) {
        Optional<Quote> quote = quotes.fresh(position.symbol(), QuoteCache.MAX_AGE)
                .filter(q -> q.markPrice() != null && q.markPrice().signum() > 0)
                .filter(q -> stopLoss.reached(position, q.markPrice()));
        if (quote.isEmpty()) {
            beyond.remove(key);
            return;
        }
        Beyond seen = seen(beyond.get(key), position.size() > 0, quote.get().receivedAt());
        beyond.put(key, seen);
        if (Duration.between(seen.since(), seen.newest()).compareTo(HOLD) < 0) {
            return;
        }
        Instant now = clock.instant();
        if (seen.tried() != null && now.isBefore(seen.tried().plus(HOLD)) || hasUnfinishedStop(key)) {
            return;
        }
        beyond.put(key, new Beyond(seen.isLong(), seen.since(), seen.newest(), now));
        close(key, position, quote.get().markPrice());
    }

    /** Starts again when the position changed its side, or when there was no quote for a while (the laptop slept). */
    private static Beyond seen(Beyond before, boolean isLong, Instant receivedAt) {
        if (before == null || before.isLong() != isLong
                || Duration.between(before.newest(), receivedAt).compareTo(QuoteCache.MAX_AGE) > 0) {
            return new Beyond(isLong, receivedAt, receivedAt, null);
        }
        return new Beyond(isLong, before.since(), receivedAt, before.tried());
    }

    /** An earlier stop order can still fill (UNKNOWN included), so a second one could close more than is open. */
    private boolean hasUnfinishedStop(Key key) {
        return orders.findNotTerminal().stream().anyMatch(o -> o.source() == OrderSource.STOP_LOSS
                && o.venue() == key.venue() && o.instrumentId() == key.instrumentId());
    }

    private void close(Key key, Position seen, BigDecimal mark) {
        List<Order> open = orders.findCheckable(key.venue()).stream()
                .filter(o -> o.instrumentId() == key.instrumentId()).toList();
        closer.cancel(open);
        // Read again: an order may have filled before it was cancelled.
        Optional<Position> position = stillOpen(key).filter(p -> stopLoss.reached(p, mark));
        if (position.isEmpty()) {
            return;
        }
        Position p = position.get();
        BigDecimal stop = stopLoss.priceOf(p).orElseThrow();
        log.warn("Stop loss: {} is beyond {} (mark {}), closing", describe(p), plain(stop), plain(mark));
        String reason;
        try {
            Order order = closer.close(p, OrderSource.STOP_LOSS);
            if (order.state() == OrderState.FILLED) {
                alerts.raiseThrottled(AlertCode.STOP_LOSS, throttleKey(p), describe(p) + " closed at "
                        + plain(order.avgFillPrice()) + ": stop " + plain(stop) + ", entry "
                        + plain(p.avgEntryPrice().setScale(stop.scale(), RoundingMode.HALF_UP)), Duration.ZERO);
                return;
            }
            reason = order.reason() == null ? order.state().name() : order.reason();
        } catch (RuntimeException e) {
            log.error("Stop loss: closing {} on {} failed", p.symbol(), p.venue(), e);
            reason = "INTERNAL_ERROR";
        }
        reportStillOpen(key, stop, reason);
    }

    /** Silent when something else closed the position meanwhile, or when the kill switch has taken over. */
    private void reportStillOpen(Key key, BigDecimal stop, String reason) {
        if (tradingState.halted()) {
            return;
        }
        stillOpen(key).ifPresent(p -> {
            log.error("Stop loss: {} on {} is still open: {}", describe(p), p.venue(), reason);
            alerts.raiseThrottled(AlertCode.STOP_LOSS_NOT_CLOSED, throttleKey(p), describe(p) + " is beyond its stop "
                    + plain(stop) + " but still open: " + reason + ". Trying again every 10 seconds", ALERT_WINDOW);
        });
    }

    private Optional<Position> stillOpen(Key key) {
        return positions.find(key.venue(), key.instrumentId()).filter(p -> p.size() != 0);
    }

    private static String describe(Position p) {
        return p.symbol() + (p.size() > 0 ? " long " : " short ") + Math.abs(p.size());
    }

    private static String throttleKey(Position p) {
        return p.venue() + "/" + p.symbol();
    }

    private static String plain(BigDecimal value) {
        return value.stripTrailingZeros().toPlainString();
    }
}
