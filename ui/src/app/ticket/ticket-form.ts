import { PlaceOrderBody } from '../data/models';

/** The raw form values: size and price stay strings so the price is sent exactly as typed. */
export interface TicketInput {
  symbol: string;
  side: 'BUY' | 'SELL';
  type: 'MARKET' | 'LIMIT';
  size: string;
  limitPrice: string;
  reduceOnly: boolean;
}

const INTEGER = /^\d+$/;
const DECIMAL = /^\d+(\.\d+)?$/;
const ZERO = /^0+(\.0+)?$/;

/** Shape checks only; core owns every value rule (tick size, limits). Returns one message per problem. */
export function validateTicket(t: TicketInput): string[] {
  const errors: string[] = [];
  if (t.symbol.trim() === '') {
    errors.push('Pick a symbol in the watchlist');
  }
  if (!INTEGER.test(t.size) || Number(t.size) < 1 || !Number.isSafeInteger(Number(t.size))) {
    errors.push('Size must be a whole number of at least 1');
  }
  if (t.type === 'LIMIT' && (!DECIMAL.test(t.limitPrice) || ZERO.test(t.limitPrice))) {
    errors.push('Limit price must be a number greater than 0');
  }
  return errors;
}

/** Only call after validateTicket returned no errors. */
export function toBody(t: TicketInput): PlaceOrderBody {
  const body: PlaceOrderBody = { symbol: t.symbol, side: t.side, type: t.type, size: Number(t.size), reduceOnly: t.reduceOnly };
  return t.type === 'LIMIT' ? { ...body, limitPrice: t.limitPrice } : body;
}

export function summarize(body: PlaceOrderBody, mode: string): string {
  const price = body.type === 'LIMIT' ? ` @ ${body.limitPrice}` : '';
  const reduce = body.reduceOnly ? ' · reduce-only' : '';
  return `${body.side} ${body.size} ${body.symbol} ${body.type}${price} · ${mode}${reduce}`;
}
