package com.vajra.coreservice.position;

import com.vajra.coreservice.connector.Venue;
import com.vajra.coreservice.oms.TradingProperties;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

/** Today's P&L per venue: realised, open positions and fees. risk-service decides what a loss means. */
@Service
public class DailyPnlService {

    private final PositionService positions;
    private final DailyPnlRepository days;
    private final TradingProperties trading;
    private final Clock clock;

    DailyPnlService(PositionService positions, DailyPnlRepository days, TradingProperties trading, Clock clock) {
        this.positions = positions;
        this.days = days;
        this.trading = trading;
        this.clock = clock;
    }

    /** Also stores the newest total. An unknown P&L (open position without a fresh quote) stores nothing. */
    public DailyPnl today(Venue venue) {
        Instant now = clock.instant();
        LocalDate day = LocalDate.ofInstant(now, ZoneOffset.UTC);
        return positions.net(venue)
                .map(net -> new DailyPnl(venue, day, net.subtract(days.store(venue, day, net, now))))
                .orElseGet(() -> new DailyPnl(venue, day, null));
    }

    /** Of the venue that is being traded. */
    public DailyPnl today() {
        return today(trading.mode().venue());
    }

    /** Keeps the newest total up to date without any order, because the next day starts from it. */
    @Scheduled(initialDelayString = "PT15S", fixedDelayString = "PT60S")
    void record() {
        today();
    }
}
