import { TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { HttpErrorResponse } from '@angular/common/http';
import { provideRouter, Router } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { Session } from '../core/session';
import { ApiService } from '../data/api.service';
import { fakeLive } from '../data/fakes.testing';
import { LiveService } from '../data/live.service';
import { Alert, PnlSummary } from '../data/models';
import { AlertsService } from '../alerts/alerts.service';
import { TopBarComponent } from './top-bar.component';

function setup(session: Session | null, reachable = true, loadSession: () => Promise<void> = async () => undefined, alerts: Alert[] = []) {
  const state = signal<Session | null>(session);
  const auth = {
    session: state,
    reachable: signal(reachable),
    loadSession: vi.fn(loadSession),
    logout: vi.fn<() => Promise<void>>(async () => state.set(null)),
  };
  const live = fakeLive();
  const api = { alerts: vi.fn(async () => alerts), pnl: vi.fn(async (): Promise<PnlSummary> => ({ realizedPnl: '1', feesPaid: '0.1', unrealizedPnl: '2', netPnl: '2.90000001' })) };
  TestBed.configureTestingModule({
    imports: [TopBarComponent],
    providers: [
      provideRouter([]),
      AlertsService,
      { provide: AuthService, useValue: auth },
      { provide: LiveService, useValue: live },
      { provide: ApiService, useValue: api },
    ],
  });
  const fixture = TestBed.createComponent(TopBarComponent);
  fixture.detectChanges();
  return { fixture, auth, state, live, api, el: fixture.nativeElement as HTMLElement };
}

describe('TopBarComponent', () => {
  beforeAll(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
  });

  afterEach(() => vi.useRealTimers());

  it('bellShowsUnseenWarnAndCriticalCountAndClearsOnClick', async () => {
    localStorage.clear();
    const mk = (id: number, severity: Alert['severity']): Alert => ({ id, occurredAt: '2026-12-05T10:00:00Z', severity, source: 'core', code: 'C', message: 'm' });
    const { el, fixture } = setup({ username: 'a', tradingMode: 'PAPER' }, true, undefined, [mk(3, 'CRITICAL'), mk(2, 'INFO'), mk(1, 'WARN')]);
    expect(el.querySelector('button.bell')).toBeNull();
    await fixture.whenStable();
    await new Promise((r) => setTimeout(r, 0));
    fixture.detectChanges();
    const bell = el.querySelector<HTMLButtonElement>('button.bell')!;
    expect(bell.getAttribute('aria-label')).toBe('2 unseen alerts');
    expect(bell.textContent).toContain('2');
    bell.click();
    fixture.detectChanges();
    // No desktop media match here: the bar only asks the shell to open the tab, it never marks seen itself.
    expect(el.querySelector('button.bell')).not.toBeNull();
  });

  it('bellOnDesktopMarksSeen', async () => {
    localStorage.clear();
    vi.stubGlobal('matchMedia', () => ({ matches: true }));
    const mk = (id: number): Alert => ({ id, occurredAt: '2026-12-05T10:00:00Z', severity: 'WARN', source: 'core', code: 'C', message: 'm' });
    const { el, fixture } = setup({ username: 'a', tradingMode: 'PAPER' }, true, undefined, [mk(1)]);
    await fixture.whenStable();
    await new Promise((r) => setTimeout(r, 0));
    fixture.detectChanges();
    expect(el.querySelector('button.bell')!.getAttribute('aria-label')).toBe('1 unseen alert');
    el.querySelector<HTMLButtonElement>('button.bell')!.click();
    fixture.detectChanges();
    expect(el.querySelector('button.bell')).toBeNull();
    vi.unstubAllGlobals();
  });

  it('modeBadgeShowsTextForTestnet', () => {
    const { el } = setup({ username: 'a', tradingMode: 'DELTA_TESTNET' });
    expect(el.querySelector('.mode')!.textContent!.trim()).toBe('TESTNET');
  });

  it('unknownModeShownRawWithDangerStyle', () => {
    const { el } = setup({ username: 'a', tradingMode: 'LIVE_X' });
    const badge = el.querySelector('.mode')!;
    expect(badge.textContent!.trim()).toBe('LIVE_X');
    expect(badge.classList.contains('danger')).toBe(true);
  });

  it('skipsPollWhileOneIsInFlight', async () => {
    vi.useFakeTimers();
    const { auth } = setup({ username: 'a', tradingMode: 'PAPER' }, true, () => new Promise<void>(() => undefined));
    await vi.advanceTimersByTimeAsync(45_000);
    expect(auth.loadSession).toHaveBeenCalledTimes(1);
  });

  it('logoutFailureStaysOnPageWithMessage', async () => {
    const { el, auth, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    auth.logout.mockRejectedValue(new Error('offline'));
    const nav = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    el.querySelector<HTMLButtonElement>('button.logout')!.click();
    await fixture.whenStable();
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(el.querySelector('[role=alert]')!.textContent).toContain('Logout failed (offline)');
    });
    expect(nav).not.toHaveBeenCalled();
  });

  it('modeBadgeShowsPaper', () => {
    const { el } = setup({ username: 'a', tradingMode: 'PAPER' });
    expect(el.querySelector('.mode')!.textContent!.trim()).toBe('PAPER');
  });

  it('killButtonOpensKillDialogAndHintIsGone', () => {
    const { el, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    const kill = el.querySelector<HTMLButtonElement>('button.kill')!;
    expect(kill.disabled).toBe(false);
    expect(kill.textContent!.trim()).toBe('Kill switch');
    expect(el.querySelector('#kill-hint')).toBeNull();
    expect(el.querySelector('app-kill-dialog')).toBeNull();
    kill.click();
    fixture.detectChanges();
    expect(el.querySelector('app-kill-dialog')).not.toBeNull();
    expect(el.querySelector('app-kill-dialog')!.textContent).toContain('This halts all trading');
  });

  it('killButtonStaysEnabledWhenSocketDownAndRiskUnknown', () => {
    const { el, live, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    live.status.set('reconnecting');
    live.risk.set(null);
    fixture.detectChanges();
    expect(el.querySelector<HTMLButtonElement>('button.kill')!.disabled).toBe(false);
  });

  it('topBarShowsResumeWhenHalted', () => {
    const { el, live, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    expect(el.querySelector('button.resume')).toBeNull();
    live.risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    const resume = el.querySelector<HTMLButtonElement>('button.resume')!;
    expect(resume.textContent!.trim()).toBe('Resume');
    resume.click();
    fixture.detectChanges();
    expect(el.querySelector('app-kill-dialog')!.textContent).toContain('This resumes trading.');
  });

  it('killReachableWhileHalted', () => {
    const { el, live, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    live.risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    const kill = el.querySelector<HTMLButtonElement>('button.kill')!;
    expect(kill.textContent!.trim()).toBe('Kill switch');
    expect(kill.disabled).toBe(false);
    kill.click();
    fixture.detectChanges();
    expect(el.querySelector('app-kill-dialog')!.textContent).toContain('This halts all trading');
  });

  it('dialogDoneClosesIt', () => {
    const { el, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    el.querySelector<HTMLButtonElement>('button.kill')!.click();
    fixture.detectChanges();
    el.querySelector<HTMLButtonElement>('[data-test=cancel]')!.click();
    fixture.detectChanges();
    expect(el.querySelector('app-kill-dialog')).toBeNull();
  });

  it('showsOfflineWhenGatewayUnreachable', () => {
    const { el } = setup({ username: 'a', tradingMode: 'PAPER' }, false);
    expect(el.querySelector('.conn')!.textContent).toContain('offline');
  });

  it('pollsSessionEveryFifteenSecondsAndRedirectsOnSessionEnd', async () => {
    vi.useFakeTimers();
    const { auth, state } = setup({ username: 'a', tradingMode: 'PAPER' });
    const nav = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(auth.loadSession).toHaveBeenCalledTimes(1);
    expect(nav).not.toHaveBeenCalled();
    state.set(null);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(nav).toHaveBeenCalledWith('/login');
  });

  it('logoutNavigatesToLogin', async () => {
    const { el, auth } = setup({ username: 'a', tradingMode: 'PAPER' });
    const nav = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    el.querySelector<HTMLButtonElement>('button.logout')!.click();
    await vi.waitFor(() => expect(nav).toHaveBeenCalledWith('/login'));
    expect(auth.logout).toHaveBeenCalled();
  });

  it('haltedBadgeFromRiskMessage', () => {
    const { el, live, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    expect(el.querySelector('.halted')).toBeNull();
    live.risk.set({ halted: true, events: [] });
    fixture.detectChanges();
    expect(el.querySelector('.halted')!.textContent!.trim()).toBe('HALTED');
    live.risk.set({ halted: false, events: [] });
    fixture.detectChanges();
    expect(el.querySelector('.halted')).toBeNull();
  });

  it('showsNetPnlVerbatim', async () => {
    const { el, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.querySelector('.pnl')!.textContent).toContain('2.90000001');
  });

  it('pnlRefetchThrottled', async () => {
    vi.useFakeTimers();
    const { api, live } = setup({ username: 'a', tradingMode: 'PAPER' });
    expect(api.pnl).toHaveBeenCalledTimes(1);
    const pos = { type: 'position', data: {} } as never;
    await vi.advanceTimersByTimeAsync(3000);
    live.emit(pos);
    expect(api.pnl).toHaveBeenCalledTimes(2);
    live.emit(pos);
    live.emit(pos);
    await vi.advanceTimersByTimeAsync(1999);
    expect(api.pnl).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(api.pnl).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(api.pnl).toHaveBeenCalledTimes(3);
  });

  it('pnlRefreshesOnQuotesThrottled', async () => {
    vi.useFakeTimers();
    const { api, live } = setup({ username: 'a', tradingMode: 'PAPER' });
    await vi.advanceTimersByTimeAsync(3000);
    const quote = { type: 'quote', data: [] } as never;
    live.emit(quote);
    expect(api.pnl).toHaveBeenCalledTimes(2);
    live.emit(quote);
    live.emit(quote);
    await vi.advanceTimersByTimeAsync(1999);
    expect(api.pnl).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(api.pnl).toHaveBeenCalledTimes(3);
  });

  it('pnlUpstreamUnavailableShownInSlot', async () => {
    vi.useFakeTimers();
    const { el, api, fixture, live } = setup({ username: 'a', tradingMode: 'PAPER' });
    api.pnl.mockRejectedValue(new HttpErrorResponse({ status: 503, error: { upstream: 'core' } }));
    await vi.advanceTimersByTimeAsync(2000);
    live.emit({ type: 'position', data: {} } as never);
    await vi.advanceTimersByTimeAsync(0);
    fixture.detectChanges();
    expect(el.querySelector('.pnl')!.textContent).toContain('core unavailable');
  });

  it('reconnectHookRemovedOnDestroy', () => {
    const { fixture, live } = setup({ username: 'a', tradingMode: 'PAPER' });
    // The bar's own hook plus the shell-scoped AlertsService's; only the bar's goes with the bar.
    expect(live.hookCount()).toBe(2);
    fixture.destroy();
    expect(live.hookCount()).toBe(1);
  });

  it('sessionUnknownOverridesHelloMode', () => {
    const { el, live, state, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    live.tradingMode.set('PAPER');
    state.set({ username: 'a', tradingMode: 'UNKNOWN' });
    fixture.detectChanges();
    const badge = el.querySelector('.mode')!;
    expect(badge.textContent!.trim()).toBe('UNKNOWN');
    expect(badge.classList.contains('danger')).toBe(true);
  });

  it('sessionModeChangeShownWhileSocketOpen', () => {
    const { el, live, state, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    live.tradingMode.set('PAPER');
    state.set({ username: 'a', tradingMode: 'DELTA_TESTNET' });
    fixture.detectChanges();
    expect(el.querySelector('.mode')!.textContent!.trim()).toBe('TESTNET');
  });

  it('helloModeUsedUntilSessionExists', () => {
    const { el, live, fixture } = setup(null);
    live.tradingMode.set('PAPER');
    fixture.detectChanges();
    expect(el.querySelector('.mode')!.textContent!.trim()).toBe('PAPER');
  });

  it('coreUnavailableShowsUnknownBadgeAndPnlNotice', async () => {
    const { el, live, fixture } = setup({ username: 'a', tradingMode: 'PAPER' });
    live.coreAvailable.set(false);
    fixture.detectChanges();
    const badge = el.querySelector('.mode')!;
    expect(badge.textContent!.trim()).toBe('UNKNOWN');
    expect(badge.classList.contains('danger')).toBe(true);
    expect(el.querySelector('.pnl')!.textContent).toContain('core unavailable');
    live.coreAvailable.set(true);
    fixture.detectChanges();
    // still UNKNOWN until the session reload triggered by the recovery completes
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.querySelector('.mode')!.textContent!.trim()).toBe('PAPER');
  });
});
