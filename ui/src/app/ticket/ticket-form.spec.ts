import { TicketInput, summarize, toBody, validateTicket } from './ticket-form';

const base: TicketInput = { symbol: 'BTCUSD', side: 'SELL', type: 'MARKET', size: '1', limitPrice: '', reduceOnly: false };

describe('ticket-form', () => {
  it('acceptsValidMarketAndLimit', () => {
    expect(validateTicket(base)).toEqual([]);
    expect(validateTicket({ ...base, type: 'LIMIT', limitPrice: '59000.5' })).toEqual([]);
  });

  it.each(['0', '1.5', '-1', '', 'abc', '01x'])('rejectsSize %s', (size) => {
    expect(validateTicket({ ...base, size }).length).toBeGreaterThan(0);
  });

  it.each(['', '-5', '0', '0.0', '.5', '5.', '1e3', ' 5', 'abc'])('rejectsLimitPrice %s', (limitPrice) => {
    expect(validateTicket({ ...base, type: 'LIMIT', limitPrice }).length).toBeGreaterThan(0);
  });

  it('rejectsMissingSymbol', () => {
    expect(validateTicket({ ...base, symbol: '' }).length).toBeGreaterThan(0);
  });

  it('marketIgnoresLimitPriceAndOmitsIt', () => {
    expect(validateTicket({ ...base, limitPrice: 'junk' })).toEqual([]);
    expect(toBody({ ...base, limitPrice: 'junk' })).toEqual({ symbol: 'BTCUSD', side: 'SELL', type: 'MARKET', size: 1, reduceOnly: false });
  });

  it('limitPriceKeptAsTyped', () => {
    expect(toBody({ ...base, type: 'LIMIT', limitPrice: '59000.50' }).limitPrice).toBe('59000.50');
  });

  it('summaryFormatIsExact', () => {
    expect(summarize(toBody(base), 'PAPER')).toBe('SELL 1 BTCUSD MARKET · PAPER');
    expect(summarize(toBody({ ...base, side: 'BUY', type: 'LIMIT', limitPrice: '59000.5', reduceOnly: true }), 'PAPER')).toBe(
      'BUY 1 BTCUSD LIMIT @ 59000.5 · PAPER · reduce-only',
    );
  });
});
