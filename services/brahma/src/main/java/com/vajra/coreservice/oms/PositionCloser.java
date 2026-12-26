package com.vajra.coreservice.oms;

import com.vajra.coreservice.position.Position;
import java.util.List;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/** Cancels orders and closes positions for the kill switch and the stop loss. */
@Component
class PositionCloser {

    private static final Logger log = LoggerFactory.getLogger(PositionCloser.class);

    private final OrderService orderService;

    PositionCloser(OrderService orderService) {
        this.orderService = orderService;
    }

    /** {@code count} orders cancelled; {@code clean} false when the venue did not confirm one of them. */
    record Cancelled(int count, boolean clean) {}

    /** One order that fails never stops the others. */
    Cancelled cancel(List<Order> open) {
        int count = 0;
        boolean clean = true;
        for (Order order : open) {
            try {
                Order result = orderService.cancel(order.id());
                if (result.state() == OrderState.CANCELLED) {
                    count++;
                } else {
                    log.error("Cancel before closing: order {} left {}", order.id(), result.state());
                    clean = false;
                }
            } catch (RuntimeException e) {
                // e.g. 409: the order filled or changed meanwhile; the caller looks at the position again.
                log.warn("Cancel before closing: order {} failed: {}", order.id(), e.toString());
            }
        }
        return new Cancelled(count, clean);
    }

    /**
     * One reduce-only MARKET order for the whole position, on the venue where it sits. Each call gets a fresh
     * idempotency key, so a retry after a rejected order (e.g. stale quote) places a new one instead of replaying it.
     */
    Order close(Position position, OrderSource source) {
        Side side = position.size() > 0 ? Side.SELL : Side.BUY;
        String prefix = source == OrderSource.KILL_SWITCH ? "kill-" : "stop-";
        return orderService.place(new OrderIntent(prefix + UUID.randomUUID(), position.symbol(), side, OrderType.MARKET,
                Math.abs(position.size()), null, null, true, source, null, position.venue())).order();
    }
}
