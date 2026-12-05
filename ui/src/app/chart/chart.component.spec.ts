import { TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { HttpErrorResponse } from '@angular/common/http';
import { AuthService } from '../core/auth.service';
import { ApiService } from '../data/api.service';
import { fakeLive, FakeLive } from '../data/fakes.testing';
import { Candle, FillCreated, Quote, SymbolFill } from '../data/models';
import { LiveService } from '../data/live.service';
import { SelectionService } from '../data/selection.service';
import { ChartComponent } from './chart.component';

const lib = vi.hoisted(() => {
  const series = () => ({ setData: vi.fn(), update: vi.fn(), applyOptions: vi.fn() });
  const state = {
    candle: series(),
    line: series(),
    markers: { setMarkers: vi.fn(), detach: vi.fn() },
    chart: null as unknown as {
      addSeries: ReturnType<typeof vi.fn>;
      applyOptions: ReturnType<typeof vi.fn>;
      remove: ReturnType<typeof vi.fn>;
      timeScale: () => { fitContent: ReturnType<typeof vi.fn> };
    },
    createChart: vi.fn(),
  };
  state.createChart.mockImplementation(() => {
    state.candle = series();
    state.line = series();
    state.markers = { setMarkers: vi.fn(), detach: vi.fn() };
    state.chart = {
      addSeries: vi.fn((def: string) => (def === 'Candlestick' ? state.candle : state.line)),
      applyOptions: vi.fn(),
      remove: vi.fn(),
      timeScale: () => ({ fitContent: vi.fn() }),
    };
    return state.chart;
  });
  return state;
});

vi.mock('lightweight-charts', () => ({
  createChart: lib.createChart,
  CandlestickSeries: 'Candlestick',
  LineSeries: 'Line',
  ColorType: { Solid: 'solid' },
  createSeriesMarkers: vi.fn(() => lib.markers),
}));

const MIN = 60_000;
const NOW = Date.parse('2026-11-28T10:30:20Z');
const candle = (i: number, close = String(100 + i)): Candle => ({
  symbol: 'BTCUSD',
  openTime: new Date(NOW - 30 * MIN + i * MIN).toISOString().replace(':20.000Z', ':00.000Z'),
  open: close,
  high: close,
  low: close,
  close,
  volume: '1',
});
const candles = (n: number): Candle[] => Array.from({ length: n }, (_, i) => candle(i));
const fillRow = (over: Partial<SymbolFill>): SymbolFill => ({
  fillId: 'f1',
  orderId: 'o1',
  venue: 'PAPER',
  symbol: 'BTCUSD',
  side: 'BUY',
  size: 1,
  price: '110',
  fee: '0.1',
  filledAt: '2026-11-28T10:10:30Z',
  ...over,
});
const liveFill = (over: Partial<FillCreated>): FillCreated => ({
  fillId: 'f9',
  orderId: 'o9',
  venue: 'PAPER',
  symbol: 'BTCUSD',
  side: 'SELL',
  price: '111',
  size: 1,
  fee: '0.1',
  liquidity: 'TAKER',
  filledAt: '2026-11-28T10:20:10Z',
  ...over,
});

interface Opts {
  mode?: string;
  candleRows?: Candle[];
  fillRows?: SymbolFill[];
}

function setup(opts: Opts = {}) {
  const api = {
    candles: vi.fn(async (_symbol: string, _from: Date, _to: Date) => opts.candleRows ?? candles(25)),
    fills: vi.fn(async (_symbol: string, _from: Date, _to: Date) => opts.fillRows ?? []),
  };
  const live: FakeLive = fakeLive();
  TestBed.configureTestingModule({
    providers: [
      { provide: ApiService, useValue: api },
      { provide: LiveService, useValue: live },
      { provide: AuthService, useValue: { session: signal({ username: 'a', tradingMode: opts.mode ?? 'PAPER' }) } },
    ],
  });
  const selection = TestBed.inject(SelectionService);
  selection.selectedSymbol.set('BTCUSD');
  const fixture = TestBed.createComponent(ChartComponent);
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  return { fixture, api, live, selection, el };
}

async function settle(fixture: { whenStable(): Promise<unknown>; detectChanges(): void }) {
  await fixture.whenStable();
  await new Promise((resolve) => setTimeout(resolve, 0));
  fixture.detectChanges();
  await fixture.whenStable();
}

const lastMarkers = () => lib.markers.setMarkers.mock.calls.at(-1)?.[0] as Array<{ shape: string; time: number }> | undefined;

describe('ChartComponent', () => {
  beforeEach(() => {
    lib.createChart.mockClear();
  });

  it('chartLoadsLast24hCandlesForSelectedSymbol', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: NOW });
    try {
      const { fixture, api } = setup();
      await settle(fixture);
      expect(api.candles).toHaveBeenCalledTimes(1);
      const [symbol, from, to] = api.candles.mock.calls[0];
      expect(symbol).toBe('BTCUSD');
      expect(to.getTime() - from.getTime()).toBe(24 * 60 * MIN);
      expect(to.getTime()).toBeGreaterThanOrEqual(NOW);
      const data = lib.candle.setData.mock.calls.at(-1)![0] as Array<{ time: number; open: number; close: number }>;
      expect(data.length).toBe(25);
      expect(data[0]).toEqual({
        time: Date.parse(candles(25)[0].openTime) / 1000,
        open: 100,
        high: 100,
        low: 100,
        close: 100,
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it('reloadsWhenSelectedSymbolChanges', async () => {
    const { fixture, api, selection } = setup();
    await settle(fixture);
    selection.selectedSymbol.set('ETHUSD');
    await settle(fixture);
    expect(api.candles.mock.calls.at(-1)![0]).toBe('ETHUSD');
    expect(api.fills.mock.calls.at(-1)![0]).toBe('ETHUSD');
  });

  it('doesNothingWithoutASelectedSymbol', async () => {
    const { fixture, api, selection } = setup();
    await settle(fixture);
    api.candles.mockClear();
    selection.selectedSymbol.set('');
    await settle(fixture);
    expect(api.candles).not.toHaveBeenCalled();
  });

  it('fillMarkersBuyUpSellDown', async () => {
    const rows = [
      fillRow({ fillId: 'a', side: 'BUY', filledAt: '2026-11-28T10:10:30Z' }),
      fillRow({ fillId: 'b', side: 'SELL', filledAt: '2026-11-28T10:15:30Z' }),
      fillRow({ fillId: 'c', side: 'BUY', venue: 'DELTA_TESTNET', filledAt: '2026-11-28T10:12:00Z' }),
    ];
    const { fixture, live } = setup({ fillRows: rows });
    await settle(fixture);
    expect(lastMarkers()!.map((m) => m.shape)).toEqual(['arrowUp', 'arrowDown']);
    expect(lastMarkers()![0].time).toBe(Date.parse('2026-11-28T10:10:00Z') / 1000);

    live.emit({ type: 'fill', data: liveFill({ fillId: 'live1', side: 'BUY' }) });
    live.emit({ type: 'fill', data: liveFill({ fillId: 'live1', side: 'BUY' }) });
    live.emit({ type: 'fill', data: liveFill({ fillId: 'other', symbol: 'ETHUSD' }) });
    live.emit({ type: 'fill', data: liveFill({ fillId: 'tn', venue: 'DELTA_TESTNET' }) });
    await settle(fixture);
    expect(lastMarkers()!.map((m) => m.shape)).toEqual(['arrowUp', 'arrowDown', 'arrowUp']);
  });

  it('testnetModeShowsOnlyTestnetFills', async () => {
    const rows = [fillRow({ fillId: 'a', venue: 'PAPER' }), fillRow({ fillId: 'c', venue: 'DELTA_TESTNET', side: 'SELL' })];
    const { fixture } = setup({ mode: 'DELTA_TESTNET', fillRows: rows });
    await settle(fixture);
    expect(lastMarkers()!.map((m) => m.shape)).toEqual(['arrowDown']);
  });

  it('noMarkersWhenModeUnknown', async () => {
    const { fixture, live } = setup({ fillRows: [fillRow({})] });
    await settle(fixture);
    expect(lastMarkers()!.length).toBe(1);
    live.coreAvailable.set(false);
    await settle(fixture);
    expect(lastMarkers()).toEqual([]);
  });

  it('chartRefetchesOnReconnectAnd60s', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    try {
      const { fixture, api, live } = setup();
      await settle(fixture);
      expect(api.candles).toHaveBeenCalledTimes(1);
      live.reconnect();
      await settle(fixture);
      expect(api.candles).toHaveBeenCalledTimes(2);
      expect(api.fills).toHaveBeenCalledTimes(2);
      await vi.advanceTimersByTimeAsync(60_000);
      await settle(fixture);
      expect(api.candles).toHaveBeenCalledTimes(3);
      fixture.destroy();
      expect(live.hookCount()).toBe(0);
      await vi.advanceTimersByTimeAsync(120_000);
      expect(api.candles).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it('smaToggleAndPeriodInput', async () => {
    const { fixture, el } = setup();
    await settle(fixture);
    const period = el.querySelector<HTMLInputElement>('input.period')!;
    const toggle = el.querySelector<HTMLInputElement>('input.sma-toggle')!;
    expect(period.value).toBe('20');
    expect(toggle.checked).toBe(true);
    expect((lib.line.setData.mock.calls.at(-1)![0] as unknown[]).length).toBe(6);

    const type = (value: string) => {
      period.value = value;
      period.dispatchEvent(new Event('input'));
      fixture.detectChanges();
    };
    type('3');
    await settle(fixture);
    expect((lib.line.setData.mock.calls.at(-1)![0] as unknown[]).length).toBe(23);
    const calls = lib.line.setData.mock.calls.length;
    for (const bad of ['1', '201', '2.5', '']) {
      type(bad);
      await settle(fixture);
      expect(period.getAttribute('aria-invalid')).toBe('true');
    }
    expect(lib.line.setData.mock.calls.length).toBe(calls);
    type('5');
    await settle(fixture);
    expect(period.getAttribute('aria-invalid')).toBe('false');
    expect((lib.line.setData.mock.calls.at(-1)![0] as unknown[]).length).toBe(21);

    toggle.click();
    await settle(fixture);
    expect(lib.line.setData.mock.calls.at(-1)![0]).toEqual([]);
  });

  const quote = (symbol: string, mark: string, over: Partial<Quote> = {}): Quote => ({
    symbol, bestBid: null, bestAsk: null, markPrice: mark, venueTime: null, receivedAt: 'x', stale: false, ...over,
  });
  const inMinute = (c: Candle, minutes: number, secs = 5) => new Date(Date.parse(c.openTime) + minutes * MIN + secs * 1000).toISOString();
  // The browser clock is years away from every quote time, so only the quote's own time can explain the result.
  const farClock = () => vi.useFakeTimers({ toFake: ['Date'], now: Date.parse('2030-01-01T00:00:00Z') });

  it('liveQuoteUpdatesLastCandleInPlace', async () => {
    const { fixture, live } = setup({ candleRows: [candle(0, '100')] });
    await settle(fixture);
    farClock();
    try {
      live.emit({ type: 'quote', data: [quote('ETHUSD', '5')] });
      live.emit({ type: 'quote', data: [quote('BTCUSD', '120', { stale: true, venueTime: inMinute(candle(0), 0) })] });
      expect(lib.candle.update).not.toHaveBeenCalled();
      live.emit({ type: 'quote', data: [quote('BTCUSD', '120', { venueTime: inMinute(candle(0), 0) })] });
      const point = lib.candle.update.mock.calls.at(-1)![0] as { time: number; high: number; close: number };
      expect(point.close).toBe(120);
      expect(point.high).toBe(120);
      expect(point.time).toBe(Date.parse(candle(0).openTime) / 1000);
    } finally {
      vi.useRealTimers();
    }
  });

  it('liveCandleUsesQuoteTime', async () => {
    const { fixture, live } = setup({ candleRows: [candle(0, '100')] });
    await settle(fixture);
    farClock();
    try {
      live.emit({ type: 'quote', data: [quote('BTCUSD', '130', { venueTime: null, receivedAt: inMinute(candle(0), 1) })] });
      const point = lib.candle.update.mock.calls.at(-1)![0] as { time: number; open: number; close: number };
      expect(point.time).toBe(Date.parse(candle(1).openTime) / 1000);
      expect(point.open).toBe(130);
    } finally {
      vi.useRealTimers();
    }
  });

  it('olderQuoteIgnored', async () => {
    const { fixture, live } = setup({ candleRows: [candle(1, '100')] });
    await settle(fixture);
    farClock();
    try {
      live.emit({ type: 'quote', data: [quote('BTCUSD', '90', { venueTime: inMinute(candle(0), 0) })] });
      live.emit({ type: 'quote', data: [quote('BTCUSD', '90', { venueTime: 'garbage', receivedAt: 'garbage' })] });
      expect(lib.candle.update).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  const pending = () => {
    let reject!: (e: unknown) => void;
    let resolve!: (v: Candle[]) => void;
    const promise = new Promise<Candle[]>((res, rej) => {
      resolve = res;
      reject = rej;
    });
    return { promise, resolve, reject };
  };
  const lastData = (m: ReturnType<typeof vi.fn>) => m.mock.calls.at(-1)![0];

  it('symbolSwitchClearsSeriesBeforeLoad', async () => {
    const { fixture, api, selection, live } = setup({ fillRows: [fillRow({})] });
    await settle(fixture);
    expect((lastData(lib.candle.setData) as unknown[]).length).toBe(25);
    expect(lastMarkers()!.length).toBe(1);
    const slow = pending();
    api.candles.mockReturnValueOnce(slow.promise);
    selection.selectedSymbol.set('ETHUSD');
    await settle(fixture);
    expect(lastData(lib.candle.setData)).toEqual([]);
    expect(lastData(lib.line.setData)).toEqual([]);
    expect(lastMarkers()).toEqual([]);
    live.emit({ type: 'quote', data: [quote('ETHUSD', '5', { venueTime: new Date().toISOString() })] });
    expect(lib.candle.update).not.toHaveBeenCalled();
  });

  it('quoteForOtherSymbolIgnoredDuringLoad', async () => {
    // The bars in memory belong to BTCUSD while ETHUSD is selected: a quote must match the bars' symbol.
    const { fixture, live, selection } = setup();
    await settle(fixture);
    selection.selectedSymbol.set('ETHUSD');
    await settle(fixture);
    lib.candle.update.mockClear();
    live.emit({ type: 'quote', data: [quote('ETHUSD', '5', { venueTime: inMinute(candle(24), 0) })] });
    expect(lib.candle.update).not.toHaveBeenCalled();
  });

  it('failedLoadAfterSwitchShowsNoOldData', async () => {
    const { fixture, api, selection, live, el } = setup();
    await settle(fixture);
    api.candles.mockRejectedValueOnce(new HttpErrorResponse({ status: 503, error: { upstream: 'core' } }));
    selection.selectedSymbol.set('ETHUSD');
    await settle(fixture);
    expect(lastData(lib.candle.setData)).toEqual([]);
    expect(el.querySelector('[role=alert]')!.textContent).toContain('core unavailable');
    live.emit({ type: 'quote', data: [quote('ETHUSD', '5', { venueTime: new Date().toISOString() })] });
    expect(lib.candle.update).not.toHaveBeenCalled();
  });

  it('refetchKeepsLiveBarWhenServerLacksIt', async () => {
    const { fixture, api, live } = setup({ candleRows: [candle(0, '100')] });
    await settle(fixture);
    live.emit({ type: 'quote', data: [quote('BTCUSD', '130', { venueTime: inMinute(candle(0), 1) })] });
    live.emit({ type: 'quote', data: [quote('BTCUSD', '140', { venueTime: inMinute(candle(0), 1, 20) })] });
    live.emit({ type: 'quote', data: [quote('BTCUSD', '125', { venueTime: inMinute(candle(0), 1, 40) })] });
    live.reconnect();
    await settle(fixture);
    const data = lastData(lib.candle.setData) as Array<{ time: number; high: number; low: number; close: number }>;
    expect(data.length).toBe(2);
    expect(data[1]).toMatchObject({ high: 140, low: 125, close: 125 });

    api.candles.mockResolvedValueOnce([candle(0, '100'), candle(1, '150')]);
    live.reconnect();
    await settle(fixture);
    const merged = lastData(lib.candle.setData) as Array<{ close: number }>;
    expect(merged.length).toBe(2);
    expect(merged[1].close).toBe(150);
  });

  it('refetchKeepsLiveOnlyFill', async () => {
    const { fixture, live } = setup({ fillRows: [fillRow({ fillId: 'rest' })] });
    await settle(fixture);
    live.emit({ type: 'fill', data: liveFill({ fillId: 'liveOnly', side: 'BUY' }) });
    await settle(fixture);
    expect(lastMarkers()!.length).toBe(2);
    live.reconnect();
    await settle(fixture);
    expect(lastMarkers()!.length).toBe(2);
  });

  it('upstreamFailureShownInline', async () => {
    const api = { candles: vi.fn(async () => Promise.reject(new HttpErrorResponse({ status: 503, error: { upstream: 'core' } }))), fills: vi.fn(async () => []) };
    TestBed.configureTestingModule({
      providers: [
        { provide: ApiService, useValue: api },
        { provide: LiveService, useValue: fakeLive() },
        { provide: AuthService, useValue: { session: signal({ username: 'a', tradingMode: 'PAPER' }) } },
      ],
    });
    TestBed.inject(SelectionService).selectedSymbol.set('BTCUSD');
    const fixture = TestBed.createComponent(ChartComponent);
    fixture.detectChanges();
    await settle(fixture);
    expect((fixture.nativeElement as HTMLElement).querySelector('[role=alert]')!.textContent).toContain('core unavailable');
  });

  it('invalidBrowserLocaleFallsBackToEnIn', async () => {
    const lang = vi.spyOn(navigator, 'language', 'get');
    try {
      lang.mockReturnValue('not_a_locale!!');
      const { fixture } = setup();
      await settle(fixture);
      expect(lib.createChart.mock.calls.at(-1)![1]).toMatchObject({ localization: { locale: 'en-IN' } });
      fixture.destroy();
      lang.mockReturnValue('de-DE');
      const again = setup;
      TestBed.resetTestingModule();
      const second = again();
      await settle(second.fixture);
      expect(lib.createChart.mock.calls.at(-1)![1]).toMatchObject({ localization: { locale: 'de-DE' } });
    } finally {
      lang.mockRestore();
    }
  });

  it('chartContainerHasBoundedHeightIndependentOfContent', async () => {
    const { fixture } = setup();
    await settle(fixture);
    const css = Array.from(document.querySelectorAll('style')).map((t) => t.textContent ?? '').join('\n');
    expect(css).toMatch(/\.canvas[^{]*\{[^}]*height:\s*clamp\(/);
    expect(css).not.toMatch(/:host[^{]*\{[^}]*height:\s*100%/);
  });

  it('destroysTheChartOnDestroy', async () => {
    const { fixture } = setup();
    await settle(fixture);
    fixture.destroy();
    expect(lib.chart.remove).toHaveBeenCalledTimes(1);
  });
});
