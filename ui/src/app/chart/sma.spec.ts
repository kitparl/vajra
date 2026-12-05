import { sma } from './sma';

describe('sma', () => {
  it('smaMatchesHandComputed', () => {
    expect(sma([1, 2, 3, 4, 5], 3)).toEqual([null, null, 2, 3, 4]);
  });

  it('isAllNullWhenShorterThanPeriod', () => {
    expect(sma([1, 2], 3)).toEqual([null, null]);
  });
});
