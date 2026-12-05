/** Simple moving average, display only. The first `period - 1` entries are null. */
export function sma(closes: readonly number[], period: number): (number | null)[] {
  const out: (number | null)[] = [];
  let sum = 0;
  closes.forEach((close, i) => {
    sum += close;
    if (i >= period) {
      sum -= closes[i - period];
    }
    out.push(i >= period - 1 ? sum / period : null);
  });
  return out;
}
