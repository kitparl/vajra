import { HttpErrorResponse } from '@angular/common/http';
import { computed, signal } from '@angular/core';
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { TradingModeService } from '../core/trading-mode.service';
import { ApiService } from '../data/api.service';
import { LiveService } from '../data/live.service';
import { Order } from '../data/models';
import { SelectionService } from '../data/selection.service';
import { TicketComponent } from './ticket.component';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const placed = (state: string, reason: string | null = null, status = 201, venue = 'PAPER') => ({
  status,
  order: { id: 'o1', state, reason, venue } as Order,
});
const httpErr = (status: number, error: unknown) => new HttpErrorResponse({ status, error });

function setup(mode: { kind: string; label: string } = { kind: 'paper', label: 'PAPER' }) {
  const api = { placeOrder: vi.fn(async (_k: string, _b: unknown) => placed('FILLED')) };
  const display = signal(mode);
  const liveStatus = signal('live');
  const risk = signal<{ halted: boolean; events: unknown[] } | null>(null);
  TestBed.configureTestingModule({
    providers: [
      { provide: ApiService, useValue: api },
      { provide: LiveService, useValue: { status: liveStatus, risk, halted: computed(() => risk()?.halted === true) } },
      { provide: TradingModeService, useValue: { display } },
    ],
  });
  TestBed.inject(SelectionService).selectedSymbol.set('BTCUSD');
  const fixture = TestBed.createComponent(TicketComponent);
  fixture.detectChanges();
  return { fixture, api, display, liveStatus, risk, el: fixture.nativeElement as HTMLElement };
}

type Fx = ComponentFixture<TicketComponent>;
const q = <T extends HTMLElement>(el: HTMLElement, sel: string) => el.querySelector<T>(sel)!;
const type = (fx: Fx, sel: string, value: string) => {
  const input = q<HTMLInputElement>(fx.nativeElement, sel);
  input.value = value;
  input.dispatchEvent(new Event('input'));
  fx.detectChanges();
};
const choose = (fx: Fx, sel: string, value: string) => {
  const select = q<HTMLSelectElement>(fx.nativeElement, sel);
  select.value = value;
  select.dispatchEvent(new Event('change'));
  fx.detectChanges();
};
const click = (fx: Fx, sel: string) => {
  q<HTMLButtonElement>(fx.nativeElement, sel).click();
  fx.detectChanges();
};
const flush = async (fx: Fx) => {
  await fx.whenStable();
  fx.detectChanges();
};
const review = (fx: Fx, size = '1') => {
  choose(fx, '[name=side]', 'SELL');
  type(fx, '[name=size]', size);
  click(fx, '[data-test=review]');
};

describe('TicketComponent', () => {
  it('invalidTicketCannotSubmit', () => {
    const { fixture, el } = setup();
    for (const size of ['0', '1.5', '-2', '']) {
      review(fixture, size);
      expect(el.querySelector('[data-test=confirm]')).toBeNull();
      expect(el.querySelector('.errors')!.textContent).toContain('Size');
    }
    choose(fixture, '[name=type]', 'LIMIT');
    for (const price of ['', '-1']) {
      type(fixture, '[name=limitPrice]', price);
      click(fixture, '[data-test=review]');
      expect(el.querySelector('[data-test=confirm]')).toBeNull();
      expect(el.querySelector('.errors')!.textContent).toContain('Limit price');
    }
    TestBed.inject(SelectionService).selectedSymbol.set('');
    fixture.detectChanges();
    type(fixture, '[name=limitPrice]', '5');
    click(fixture, '[data-test=review]');
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
    expect(el.querySelector('.errors')!.textContent).toContain('symbol');
  });

  it('submitOpensConfirmWithExactSummary', () => {
    const { fixture, el, api } = setup();
    review(fixture);
    expect(q(el, '[data-test=summary]').textContent!.trim()).toBe('SELL 1 BTCUSD MARKET · PAPER');
    expect(api.placeOrder).not.toHaveBeenCalled();
  });

  it('confirmDisabledWhenModeUnknown', () => {
    const { fixture, el, display, api } = setup({ kind: 'unknown', label: 'UNKNOWN' });
    review(fixture);
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(true);
    expect(api.placeOrder).not.toHaveBeenCalled();
    display.set({ kind: 'paper', label: 'PAPER' });
    fixture.detectChanges();
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
    expect(q(el, '.result').textContent).toContain('Mode changed (UNKNOWN → PAPER)');
  });

  it('summaryShowsLiveMode', () => {
    const { fixture, el, display } = setup();
    review(fixture);
    expect(q(el, '[data-test=summary]').textContent!.trim()).toBe('SELL 1 BTCUSD MARKET · PAPER');
    display.set({ kind: 'unknown', label: 'UNKNOWN' });
    fixture.detectChanges();
    expect(q(el, '[data-test=summary]').textContent!.trim()).toBe('SELL 1 BTCUSD MARKET · UNKNOWN');
  });

  it('modeFlipClosesConfirmationAndDropsKey', async () => {
    const { fixture, el, display, api } = setup();
    review(fixture);
    display.set({ kind: 'testnet', label: 'TESTNET' });
    fixture.detectChanges();
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
    expect(q(el, '.result').textContent).toContain('Mode changed (PAPER → TESTNET). Order not sent — review it again.');
    expect(q(el, '.result').textContent).not.toContain('Check orders');
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(api.placeOrder).toHaveBeenCalledTimes(1);
    expect(q(el, '[name=size]').closest('fieldset')).not.toBeNull();
  });

  it('modeFlipAfterUnknownKeepsCheckOrdersLine', async () => {
    const { fixture, el, display, api } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    display.set({ kind: 'testnet', label: 'TESTNET' });
    fixture.detectChanges();
    expect(el.querySelector('[data-test=retry]')).toBeNull();
    expect(q(el, '.result').textContent).toContain('Mode changed (PAPER → TESTNET). Order not sent — review it again.');
    expect(q(el, '.result').textContent).toContain('Check orders before placing again.');
  });

  it('modeUnknownDisablesConfirmAndRetryButKeepsKey', async () => {
    const { fixture, el, display, api } = setup();
    review(fixture);
    display.set({ kind: 'unknown', label: 'UNKNOWN' });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(true);
    display.set({ kind: 'paper', label: 'PAPER' });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(false);
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    display.set({ kind: 'unknown', label: 'UNKNOWN' });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=retry]').disabled).toBe(true);
    display.set({ kind: 'paper', label: 'PAPER' });
    fixture.detectChanges();
    click(fixture, '[data-test=retry]');
    await flush(fixture);
    expect(api.placeOrder.mock.calls[1][0]).toBe(api.placeOrder.mock.calls[0][0]);
  });

  it('retryBlockedWhileModeUnknown', async () => {
    const { fixture, display, api } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    display.set({ kind: 'unknown', label: 'UNKNOWN' });
    fixture.detectChanges();
    await (fixture.componentInstance as unknown as { send(): Promise<void> }).send();
    expect(api.placeOrder).toHaveBeenCalledTimes(1);
  });

  it('formDisabledWhileConfirmationOpen', () => {
    const { fixture, el } = setup();
    expect(q<HTMLFieldSetElement>(el, 'fieldset').disabled).toBe(false);
    review(fixture);
    expect(q<HTMLFieldSetElement>(el, 'fieldset').disabled).toBe(true);
    click(fixture, '[data-test=back]');
    expect(q<HTMLFieldSetElement>(el, 'fieldset').disabled).toBe(false);
  });

  it('symbolLockedWhileConfirmationOpen', async () => {
    const { fixture, el, api } = setup();
    review(fixture);
    TestBed.inject(SelectionService).selectedSymbol.set('ETHUSD');
    fixture.detectChanges();
    expect(q(el, '[data-test=summary]').textContent).toContain('BTCUSD');
    expect(el.textContent).toContain('Watchlist selection changed — press Back to use ETHUSD.');
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect((api.placeOrder.mock.calls[0][1] as { symbol: string }).symbol).toBe('BTCUSD');
    click(fixture, '[data-test=review]');
    expect(q(el, '[data-test=summary]').textContent).toContain('ETHUSD');
  });

  it('onlyRetryAfterUnknown', async () => {
    const { fixture, el, api } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
    expect(el.querySelector('[data-test=retry]')).not.toBeNull();
  });

  it('oneKeyPerConfirmation', async () => {
    const { fixture, api } = setup();
    const uuid = vi.spyOn(crypto, 'randomUUID');
    review(fixture);
    expect(uuid).toHaveBeenCalledTimes(1);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(uuid).toHaveBeenCalledTimes(1);
    expect(api.placeOrder.mock.calls[0][0]).toMatch(UUID);
    uuid.mockRestore();
  });

  it('backOrEditMakesNewKey', async () => {
    const { fixture, api } = setup();
    const uuid = vi.spyOn(crypto, 'randomUUID');
    review(fixture);
    click(fixture, '[data-test=back]');
    review(fixture, '2');
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(uuid).toHaveBeenCalledTimes(3);
    const keys = api.placeOrder.mock.calls.map((c) => c[0]);
    expect(keys.length).toBe(2);
    expect(new Set([...keys, ...uuid.mock.results.map((r) => r.value)]).size).toBe(3);
    uuid.mockRestore();
  });

  it('doubleClickConfirmSendsOnce', async () => {
    const { fixture, api } = setup();
    let release!: () => void;
    api.placeOrder.mockImplementationOnce(() => new Promise((r) => (release = () => r(placed('FILLED')))));
    review(fixture);
    const confirm = q<HTMLButtonElement>(fixture.nativeElement, '[data-test=confirm]');
    confirm.click();
    confirm.click();
    fixture.detectChanges();
    expect(confirm.disabled).toBe(true);
    expect(api.placeOrder).toHaveBeenCalledTimes(1);
    release();
    await flush(fixture);
  });

  it('modeFlipDuringInFlightThen201ShowsResultNoNotice', async () => {
    const { fixture, el, api, display } = setup();
    let release!: () => void;
    api.placeOrder.mockImplementationOnce(() => new Promise((r) => (release = () => r(placed('FILLED')))));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    display.set({ kind: 'testnet', label: 'TESTNET' });
    fixture.detectChanges();
    expect(el.textContent).toContain('Mode changed — waiting for the current request');
    expect(el.textContent).not.toContain('Trading mode unavailable');
    expect(el.querySelector('[data-test=summary]')).not.toBeNull();
    release();
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('FILLED');
    expect(q(el, '.result').textContent).not.toContain('Mode changed');
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
  });

  it('modeFlipDuringInFlightThenUnknownClosesWithCheckOrders', async () => {
    const { fixture, el, api, display } = setup();
    let fail!: () => void;
    api.placeOrder.mockImplementationOnce(() => new Promise((_r, rej) => (fail = () => rej(httpErr(503, null)))));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    display.set({ kind: 'testnet', label: 'TESTNET' });
    fixture.detectChanges();
    fail();
    await flush(fixture);
    expect(el.querySelector('[data-test=confirm]')).toBeNull();
    expect(el.querySelector('[data-test=retry]')).toBeNull();
    expect(q(el, '.result').textContent).toContain('Mode changed (PAPER → TESTNET). Order not sent — review it again.');
    expect(q(el, '.result').textContent).toContain('Check orders before placing again.');
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(api.placeOrder.mock.calls[1][0]).not.toBe(api.placeOrder.mock.calls[0][0]);
  });

  it('retryAfterTimeoutReusesKey', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, { error: 'UPSTREAM_UNAVAILABLE', upstream: 'core' }));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('Status unknown — core unavailable. Retry is safe (same order, no duplicate). Check orders before placing a new one.');
    click(fixture, '[data-test=retry]');
    await flush(fixture);
    expect(api.placeOrder).toHaveBeenCalledTimes(2);
    expect(api.placeOrder.mock.calls[1][0]).toBe(api.placeOrder.mock.calls[0][0]);
    expect(api.placeOrder.mock.calls[1][1]).toEqual(api.placeOrder.mock.calls[0][1]);
    expect(q(el, '.result').textContent).toContain('FILLED');
  });

  it('clientTimeoutIsStatusUnknownToo', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(new Error('Timeout has occurred'));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('Status unknown');
    expect(el.querySelector('[data-test=retry]')).not.toBeNull();
  });

  it('resultShownInline', async () => {
    const { fixture, api, el } = setup();
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('FILLED');
    expect(q(el, '.result').getAttribute('aria-live')).toBe('polite');
    expect(el.querySelector('[data-test=confirm]')).toBeNull();

    api.placeOrder.mockResolvedValueOnce(placed('RISK_REJECTED', 'max position exceeded'));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('RISK_REJECTED');
    expect(q(el, '.result').textContent).toContain('max position exceeded');
  });

  it('duplicateKeyResponseSaysAlreadyPlaced', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockResolvedValueOnce(placed('ACKED', null, 200));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('already placed');
  });

  it('fourXxShowsCoreMessageAndNextSubmitUsesNewKey', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(400, { error: 'size below minimum' }));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('size below minimum');
    expect(el.querySelector('[data-test=retry]')).toBeNull();
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(api.placeOrder.mock.calls[1][0]).not.toBe(api.placeOrder.mock.calls[0][0]);
  });

  it('limitPriceSentAsTypedString', async () => {
    const { fixture, api, el } = setup();
    choose(fixture, '[name=side]', 'BUY');
    choose(fixture, '[name=type]', 'LIMIT');
    type(fixture, '[name=size]', '1');
    type(fixture, '[name=limitPrice]', '59000.50');
    click(fixture, '[name=reduceOnly]');
    click(fixture, '[data-test=review]');
    expect(q(el, '[data-test=summary]').textContent!.trim()).toBe('BUY 1 BTCUSD LIMIT @ 59000.50 · PAPER · reduce-only');
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(api.placeOrder.mock.calls[0][1]).toEqual({
      symbol: 'BTCUSD',
      side: 'BUY',
      type: 'LIMIT',
      size: 1,
      limitPrice: '59000.50',
      reduceOnly: true,
    });
  });

  it('unknownTextSaysRetryIsSafe', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain(
      'Status unknown — core unavailable. Retry is safe (same order, no duplicate). Check orders before placing a new one.',
    );
  });

  it('noBackWhileUnknown', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(el.querySelector('[data-test=back]')).toBeNull();
    expect(el.querySelector('[data-test=retry]')).not.toBeNull();
    expect(q(el, '[data-test=discard]').textContent).toContain('Discard — I checked orders');
  });

  it('discardKeepsCheckOrdersWarning', async () => {
    const { fixture, api, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    click(fixture, '[data-test=discard]');
    expect(el.querySelector('[data-test=retry]')).toBeNull();
    expect(el.querySelector('[data-test=summary]')).toBeNull();
    expect(q(el, '.result').textContent).toContain('Check orders before placing again.');
    review(fixture);
    expect(q(el, '.result').textContent).toContain('Check orders before placing again.');
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(api.placeOrder.mock.calls[1][0]).not.toBe(api.placeOrder.mock.calls[0][0]);
    expect(q(el, '.result').textContent).toContain('FILLED');
    expect(q(el, '.result').textContent).not.toContain('Check orders');
  });

  it('resultShowsVenueAndWarnsOnMismatch', async () => {
    const { fixture, api, el } = setup();
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('FILLED · PAPER');
    expect(q(el, '.result').textContent).not.toContain('Warning');
    api.placeOrder.mockResolvedValueOnce(placed('FILLED', null, 201, 'DELTA_TESTNET'));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q(el, '.result').textContent).toContain('FILLED · DELTA_TESTNET');
    expect(q(el, '.result').textContent).toContain('Warning: order went to DELTA_TESTNET, not PAPER.');
  });

  it('confirmDisabledWhileSocketNotLive', async () => {
    const { fixture, api, el, liveStatus } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    liveStatus.set('reconnecting');
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(true);
    liveStatus.set('live');
    fixture.detectChanges();
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    liveStatus.set('connecting');
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=retry]').disabled).toBe(true);
  });

  it('inputsHaveLabels', () => {
    const { el } = setup();
    for (const input of Array.from(el.querySelectorAll('input, select'))) {
      expect(input.closest('label')).not.toBeNull();
    }
  });
});

describe('TicketComponent 401', () => {
  it('unauthorizedFollowsLoginRedirect', async () => {
    const loadSession = vi.fn(async () => undefined);
    const navigateByUrl = vi.fn(async () => true);
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useValue: { loadSession } },
        { provide: Router, useValue: { navigateByUrl } },
        { provide: TradingModeService, useValue: { display: signal({ kind: 'paper', label: 'PAPER' }) } },
        { provide: LiveService, useValue: { status: signal('live'), risk: signal(null), halted: signal(false) } },
      ],
    });
    TestBed.inject(SelectionService).selectedSymbol.set('BTCUSD');
    const fixture = TestBed.createComponent(TicketComponent);
    fixture.detectChanges();
    review(fixture);
    click(fixture, '[data-test=confirm]');
    TestBed.inject(HttpTestingController).expectOne('/api/v1/orders').flush(null, { status: 401, statusText: 'Unauthorized' });
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect((fixture.nativeElement as HTMLElement).querySelector('.result')!.textContent).toContain('HTTP 401');
    });
    expect(loadSession).toHaveBeenCalled();
    expect(navigateByUrl).toHaveBeenCalledWith('/login');
  });

  it('ticketConfirmDisabledWhenHalted', async () => {
    const { fixture, api, risk, el } = setup();
    review(fixture);
    risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(true);
    expect(el.textContent).toContain('Trading halted');
    q<HTMLButtonElement>(el, '[data-test=confirm]').click();
    await flush(fixture);
    expect(api.placeOrder).not.toHaveBeenCalled();
  });

  it('haltArrivingWithConfirmationOpenBlocksSendAndResumeUnblocks', async () => {
    const { fixture, api, risk, el } = setup();
    review(fixture);
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(false);
    expect(el.textContent).not.toContain('Trading halted');
    risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(true);
    await (fixture.componentInstance as unknown as { send(): Promise<void> }).send();
    expect(api.placeOrder).not.toHaveBeenCalled();
    risk.set({ halted: false, events: [] });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=confirm]').disabled).toBe(false);
  });

  it('retryDisabledWhenHalted', async () => {
    const { fixture, api, risk, el } = setup();
    api.placeOrder.mockRejectedValueOnce(httpErr(503, null));
    review(fixture);
    click(fixture, '[data-test=confirm]');
    await flush(fixture);
    expect(q<HTMLButtonElement>(el, '[data-test=retry]').disabled).toBe(false);
    risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(q<HTMLButtonElement>(el, '[data-test=retry]').disabled).toBe(true);
    expect(el.textContent).toContain('Trading halted');
  });

  it('haltedBannerAndReviewDisabledWhenIdle', () => {
    const { fixture, risk, el } = setup();
    expect(el.querySelector('[data-test=halted-banner]')).toBeNull();
    expect(q<HTMLButtonElement>(el, '[data-test=review]').disabled).toBe(false);
    risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(q(el, '[data-test=halted-banner]').textContent).toContain('Trading halted — orders are blocked');
    expect(q<HTMLButtonElement>(el, '[data-test=review]').disabled).toBe(true);
    risk.set({ halted: false, events: [] });
    fixture.detectChanges();
    expect(el.querySelector('[data-test=halted-banner]')).toBeNull();
    expect(q<HTMLButtonElement>(el, '[data-test=review]').disabled).toBe(false);
  });

  it('haltedBannerStaysWhileConfirmationOpen', () => {
    const { fixture, risk, el } = setup();
    review(fixture);
    risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(el.querySelectorAll('[data-test=halted-banner]').length).toBe(1);
  });
});
