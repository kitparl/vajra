import { formatTime } from './format-time';

const local = (y: number, mo: number, d: number, h: number, mi: number, s: number) => new Date(y, mo, d, h, mi, s);

describe('formatTime', () => {
  const now = local(2026, 11, 5, 15, 0, 0);

  it('todayShowsLocalTimeOnly', () => {
    expect(formatTime(local(2026, 11, 5, 9, 7, 3).toISOString(), now)).toBe('09:07:03');
  });

  it('otherDayShowsDateAndMinutes', () => {
    expect(formatTime(local(2026, 10, 28, 18, 5, 59).toISOString(), now)).toBe('28 Nov 18:05');
    expect(formatTime(local(2025, 11, 5, 1, 2, 3).toISOString(), now)).toBe('05 Dec 01:02');
  });

  it('unparseableInputIsShownAsGiven', () => {
    expect(formatTime('not a time', now)).toBe('not a time');
  });
});
