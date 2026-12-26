/** Decimal strings can be long or in exponent form ("0E-8"), so parse and fix at 2 dp. */
export function formatPnl(value: string | null): string {
  const n = value === null ? NaN : Number(value);
  return Number.isFinite(n) ? n.toFixed(2) : '—';
}
