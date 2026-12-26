package com.vajra.coreservice.connector;

import com.vajra.coreservice.instrument.Instrument;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Set;

/** Market data of one exchange behind the common model (0007). Orders go through {@link TradingVenue}. */
public interface ExchangeConnector {

    Venue venue();

    /** Symbols that get quotes, candles and trading. */
    Set<String> symbols();

    /** The longest range one {@link #candles1m} call may cover. */
    Duration maxCandleWindow();

    /** Pause between two {@link #quotes} calls, as short as the exchange's rate limit allows. */
    Duration quoteInterval();

    /** Products of the venue; {@code tradingEnabled} is true only for {@link #symbols()}. */
    List<Instrument> instruments();

    List<Quote> quotes();

    /** 1-minute candles with open time in {@code [from, to]}, ascending. */
    List<Candle> candles1m(String symbol, Instant from, Instant to);
}
