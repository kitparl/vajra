import { TestBed } from '@angular/core/testing';
import { HttpErrorResponse } from '@angular/common/http';
import { ApiService } from '../data/api.service';
import { fakeLive, FakeLive } from '../data/fakes.testing';
import { LiveService } from '../data/live.service';
import { KillSwitchEvent, RiskLimit, RiskRejection, RiskStatus } from '../data/models';
import { formatTime } from '../data/format-time';
import { RiskPanelComponent } from './risk-panel.component';

const event = (over: Partial<KillSwitchEvent> = {}): KillSwitchEvent => ({
  id: 2,
  action: 'KILL',
  reason: 'manual',
  flattened: true,
  at: '2026-12-05T10:00:00Z',
  ...over,
});
const limit = (over: Partial<RiskLimit> = {}): RiskLimit => ({ name: 'max_order_size', value: '0.50', updatedAt: '2026-12-01T00:00:00Z', ...over });
const rejection = (over: Partial<RiskRejection> = {}): RiskRejection => ({
  decisionId: 'd1',
  clientOrderId: 'c1',
  venue: 'DELTA',
  symbol: 'BTCUSD',
  side: 'BUY',
  size: '1.50',
  orderType: 'LIMIT',
  reason: 'MAX_ORDER_SIZE',
  decidedAt: '2026-12-05T10:00:00Z',
  ...over,
});

interface Data {
  status?: RiskStatus;
  limits?: RiskLimit[];
  rejections?: RiskRejection[];
}

function setup(data: Data = {}) {
  const api = {
    riskStatus: vi.fn(async () => data.status ?? { halted: false, events: [] }),
    riskLimits: vi.fn(async () => data.limits ?? []),
    riskRejections: vi.fn(async (_limit?: number) => data.rejections ?? []),
  };
  const live: FakeLive = fakeLive();
  TestBed.configureTestingModule({
    providers: [
      { provide: ApiService, useValue: api },
      { provide: LiveService, useValue: live },
    ],
  });
  const fixture = TestBed.createComponent(RiskPanelComponent);
  fixture.detectChanges();
  return { fixture, api, live, el: fixture.nativeElement as HTMLElement };
}

const settle = async (fixture: { whenStable: () => Promise<unknown>; detectChanges: () => void }) => {
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r, 0));
  fixture.detectChanges();
};

const rowCells = (el: HTMLElement, table: string, row = 0) =>
  Array.from(el.querySelectorAll(`[data-test=${table}] tbody tr`)[row].querySelectorAll('td, th')).map((c) => c.textContent!.trim());

describe('RiskPanelComponent', () => {
  it('showsHaltedStateAndEvents', async () => {
    const { fixture, el } = setup({
      status: { halted: true, events: [event(), event({ id: 1, action: 'RESUME', reason: 'x', flattened: false }), event({ id: 0, flattened: null })] },
    });
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('HALTED');
    expect(rowCells(el, 'events', 0)).toEqual([formatTime('2026-12-05T10:00:00Z'), 'KILL', 'manual', 'yes']);
    expect(rowCells(el, 'events', 1)[3]).toBe('no');
    expect(rowCells(el, 'events', 2)[3]).toBe('—');
  });

  it('timesUseSharedFormatter', async () => {
    const { fixture, el } = setup({ status: { halted: false, events: [event()] }, rejections: [rejection({ decidedAt: '2026-11-01T08:30:00Z' })] });
    await settle(fixture);
    expect(rowCells(el, 'events', 0)[0]).toBe(formatTime('2026-12-05T10:00:00Z'));
    expect(rowCells(el, 'events', 0)[0]).not.toContain('T10:00');
    expect(rowCells(el, 'rejections', 0)[0]).toBe(formatTime('2026-11-01T08:30:00Z'));
    expect(rowCells(el, 'rejections', 0)[0]).not.toContain('2026-');
  });

  it('panelFollowsSetHaltedImmediately', async () => {
    const { fixture, el, live, api } = setup({ status: { halted: false, events: [] } });
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Trading active');
    live.setHalted(true);
    fixture.detectChanges();
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('HALTED');
    live.setHalted(false);
    fixture.detectChanges();
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Trading active');
    expect(api.riskStatus).toHaveBeenCalledTimes(1);
  });

  it('failedStatusStillShowsUnknownEvenWhenLiveHasValue', async () => {
    const { fixture, el, live, api } = setup({ status: { halted: false, events: [] } });
    await settle(fixture);
    live.setHalted(true);
    fixture.detectChanges();
    api.riskStatus.mockRejectedValueOnce(new Error('boom'));
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Status unknown');
  });

  it('showsTradingActiveAsText', async () => {
    const { fixture, el } = setup();
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Trading active');
  });

  const todayLine = (el: HTMLElement) => el.querySelector('[data-test=today]');
  const daily = (pnl: number | null, limit = 10) => ({ halted: false, events: [], dailyLoss: { day: '2026-12-26', pnl, limit } });

  it('todaysPnlIsShownAgainstTheLimit', async () => {
    const { fixture, el } = setup({ status: daily(-1.27) });
    await settle(fixture);
    expect(todayLine(el)!.textContent).toContain('Today: -1.27 of -10 USD');
    expect(todayLine(el)!.textContent).toContain('Day starts 05:30 IST');
  });

  it.each([
    [3, false, false],
    [-4.99, false, false],
    [-5, true, false],
    [-9.99, true, false],
    [-10, false, true],
    [-12.5, false, true],
  ])('todaysPnl %s has the colour of its distance to the limit', async (pnl, warn, danger) => {
    const { fixture, el } = setup({ status: daily(pnl) });
    await settle(fixture);
    expect(todayLine(el)!.classList.contains('warn')).toBe(warn);
    expect(todayLine(el)!.classList.contains('danger')).toBe(danger);
  });

  it('unknownPnlIsSaidSo', async () => {
    const { fixture, el } = setup({ status: daily(null) });
    await settle(fixture);
    expect(todayLine(el)!.textContent).toContain('Today: unknown');
    expect(todayLine(el)!.classList.contains('danger')).toBe(false);
  });

  it('noTodayLineFromAnOlderRiskServiceOrBeforeTheFirstCheck', async () => {
    const { fixture, el, live } = setup();
    await settle(fixture);
    expect(todayLine(el)).toBeNull();
    live.risk.set({ halted: false, events: [], dailyLoss: null });
    fixture.detectChanges();
    expect(todayLine(el)).toBeNull();
  });

  it('liveRiskStateUpdatesTodaysPnl', async () => {
    const { fixture, el, live } = setup({ status: daily(-1) });
    await settle(fixture);
    live.risk.set(daily(-6.5));
    fixture.detectChanges();
    expect(todayLine(el)!.textContent).toContain('Today: -6.50 of -10 USD');
    // the kill dialog only knows the halted flag; the last known P&L stays
    live.risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(todayLine(el)!.textContent).toContain('Today: -6.50 of -10 USD');
  });

  it('todayLineGoesAwayWhenTheStatusCallFails', async () => {
    const { fixture, el, api } = setup({ status: daily(-1) });
    await settle(fixture);
    api.riskStatus.mockRejectedValueOnce(new Error('boom'));
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(todayLine(el)).toBeNull();
  });

  it('limitsReadOnlyTable', async () => {
    const { fixture, el } = setup({ limits: [limit(), limit({ name: 'max_leverage', value: '5' })] });
    await settle(fixture);
    expect(rowCells(el, 'limits', 0)).toEqual(['max_order_size', '0.50']);
    expect(rowCells(el, 'limits', 1)).toEqual(['max_leverage', '5']);
    expect(el.querySelector('[data-test=limits] input, [data-test=limits] button')).toBeNull();
  });

  it('rejectionsNewestFirst', async () => {
    const { fixture, el, api } = setup({
      rejections: [rejection(), rejection({ decisionId: 'd0', symbol: 'ETHUSD', size: '2.0', decidedAt: '2026-12-05T09:00:00Z' })],
    });
    await settle(fixture);
    expect(api.riskRejections).toHaveBeenCalledWith(50);
    expect(rowCells(el, 'rejections', 0)).toEqual([formatTime('2026-12-05T10:00:00Z'), 'BTCUSD', 'BUY', '1.50', 'LIMIT', 'MAX_ORDER_SIZE']);
    expect(rowCells(el, 'rejections', 1)[1]).toBe('ETHUSD');
  });

  it('refreshOnRiskMessageAndEvery30s', async () => {
    vi.useFakeTimers();
    try {
      const { api, live } = setup();
      await vi.advanceTimersByTimeAsync(1);
      expect(api.riskStatus).toHaveBeenCalledTimes(1);
      live.emit({ type: 'risk', data: { halted: true, events: [] } });
      expect(api.riskStatus).toHaveBeenCalledTimes(2);
      live.emit({ type: 'risk', data: { halted: true, events: [] } });
      live.emit({ type: 'risk', data: { halted: true, events: [] } });
      await vi.advanceTimersByTimeAsync(1998);
      expect(api.riskStatus).toHaveBeenCalledTimes(2);
      await vi.advanceTimersByTimeAsync(2);
      expect(api.riskStatus).toHaveBeenCalledTimes(3);
      live.emit({ type: 'quote', data: [] });
      expect(api.riskStatus).toHaveBeenCalledTimes(3);
      await vi.advanceTimersByTimeAsync(30_000);
      expect(api.riskStatus).toHaveBeenCalledTimes(4);
      await vi.advanceTimersByTimeAsync(28_000);
      expect(api.riskStatus).toHaveBeenCalledTimes(5);
      expect(api.riskLimits).toHaveBeenCalledTimes(5);
      expect(api.riskRejections).toHaveBeenCalledTimes(5);
    } finally {
      vi.useRealTimers();
    }
  });

  it('refetchesOnReconnect', async () => {
    const { fixture, api, live } = setup();
    await settle(fixture);
    live.reconnect();
    await settle(fixture);
    expect(api.riskStatus).toHaveBeenCalledTimes(2);
    expect(api.riskLimits).toHaveBeenCalledTimes(2);
    expect(api.riskRejections).toHaveBeenCalledTimes(2);
  });

  it.each(['riskStatus', 'riskLimits', 'riskRejections'] as const)('riskUnavailableShownInline when %s fails', async (failing) => {
    const err = new HttpErrorResponse({ status: 503, error: { error: 'UPSTREAM_UNAVAILABLE', upstream: 'risk' } });
    const { fixture, el, api } = setup();
    api[failing].mockRejectedValueOnce(err);
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[role=alert]')!.textContent).toContain('risk unavailable');
  });

  it('noticeClearsAfterSuccessfulRefresh', async () => {
    const { fixture, el, api } = setup();
    api.riskLimits.mockRejectedValueOnce(new Error('boom'));
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[role=alert]')!.textContent).toContain('Could not load data');
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[role=alert]')).toBeNull();
  });

  it('statusUnknownWhenRiskDownOnFirstLoad', async () => {
    const err = new HttpErrorResponse({ status: 503, error: { error: 'UPSTREAM_UNAVAILABLE', upstream: 'risk' } });
    const { fixture, el, api } = setup();
    api.riskStatus.mockRejectedValue(err);
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Status unknown');
  });

  it('statusUnknownBeforeFirstResponse', () => {
    const { el } = setup();
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Status unknown');
  });

  it('statusUnknownAfterLaterFailure', async () => {
    const { fixture, el, api } = setup({ status: { halted: true, events: [] } });
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('HALTED');
    api.riskStatus.mockRejectedValueOnce(new Error('boom'));
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[data-test=state]')!.textContent).toContain('Status unknown');
    expect(el.querySelector('[data-test=state]')!.textContent).not.toContain('HALTED');
  });

  it('riskUnavailableWinsOverOtherErrors', async () => {
    const err = new HttpErrorResponse({ status: 503, error: { error: 'UPSTREAM_UNAVAILABLE', upstream: 'risk' } });
    const { fixture, el, api } = setup();
    api.riskStatus.mockRejectedValueOnce(new Error('boom'));
    api.riskRejections.mockRejectedValueOnce(err);
    fixture.componentInstance.refresh();
    await settle(fixture);
    expect(el.querySelector('[role=alert]')!.textContent).toContain('risk unavailable');
  });

  it('hooksAndTimersCleanedOnDestroy', async () => {
    vi.useFakeTimers();
    try {
      const { fixture, api, live } = setup();
      await vi.advanceTimersByTimeAsync(1);
      expect(live.hookCount()).toBe(1);
      fixture.destroy();
      expect(live.hookCount()).toBe(0);
      const calls = api.riskStatus.mock.calls.length;
      await vi.advanceTimersByTimeAsync(60_000);
      live.emit({ type: 'risk', data: { halted: true, events: [] } });
      expect(api.riskStatus.mock.calls.length).toBe(calls);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });
});
