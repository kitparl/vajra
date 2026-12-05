import { Candle } from '../data/models';
import { applyQuote } from './live-candle';

const last: Candle = {
  symbol: 'BTCUSD',
  openTime: '2026-11-28T10:05:00.000Z',
  open: '100',
  high: '105',
  low: '98',
  close: '102',
  volume: '7',
};

describe('applyQuote', () => {
  it('liveCandleUpdatesHighLowClose', () => {
    const up = applyQuote(last, '106.5', new Date('2026-11-28T10:05:30Z'));
    expect(up).toEqual({ ...last, high: '106.5', close: '106.5' });
    const down = applyQuote(last, '97', new Date('2026-11-28T10:05:59Z'));
    expect(down).toEqual({ ...last, low: '97', close: '97' });
    const inside = applyQuote(last, '101', new Date('2026-11-28T10:05:10Z'));
    expect(inside).toEqual({ ...last, close: '101' });
  });

  it('liveCandleRollsOverOnNewMinute', () => {
    const next = applyQuote(last, '103', new Date('2026-11-28T10:06:02Z'));
    expect(next).toEqual({
      symbol: 'BTCUSD',
      openTime: '2026-11-28T10:06:00.000Z',
      open: '103',
      high: '103',
      low: '103',
      close: '103',
      volume: '0',
    });
  });

  it('doesNotMutateTheInput', () => {
    const copy = { ...last };
    applyQuote(last, '200', new Date('2026-11-28T10:05:30Z'));
    expect(last).toEqual(copy);
  });
});
