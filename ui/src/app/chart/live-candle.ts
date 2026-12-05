import { Candle } from '../data/models';

const MINUTE_MS = 60_000;

/**
 * Folds a live mark price into the current 1-minute candle, or starts the next one when the minute rolls over.
 * Display only: the strings are kept as received, Number() is used for comparison alone.
 */
export function applyQuote(last: Candle, markPrice: string, at: Date): Candle {
  const minute = Math.floor(at.getTime() / MINUTE_MS) * MINUTE_MS;
  if (minute > Date.parse(last.openTime)) {
    return {
      symbol: last.symbol,
      openTime: new Date(minute).toISOString(),
      open: markPrice,
      high: markPrice,
      low: markPrice,
      close: markPrice,
      volume: '0',
    };
  }
  const mark = Number(markPrice);
  return {
    ...last,
    high: mark > Number(last.high) ? markPrice : last.high,
    low: mark < Number(last.low) ? markPrice : last.low,
    close: markPrice,
  };
}
