import { TestBed } from '@angular/core/testing';
import { signal } from '@angular/core';
import { provideRouter } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { ApiService } from '../data/api.service';
import { ModelsApi } from '../data/models-api.service';
import { fakeLive } from '../data/fakes.testing';
import { LiveService } from '../data/live.service';
import { ShellComponent } from './shell.component';

vi.mock('lightweight-charts', () => {
  const series = () => ({ setData: vi.fn(), update: vi.fn(), applyOptions: vi.fn() });
  return {
    createChart: () => ({ addSeries: series, applyOptions: vi.fn(), remove: vi.fn() }),
    createSeriesMarkers: () => ({ setMarkers: vi.fn() }),
    CandlestickSeries: 'Candlestick',
    LineSeries: 'Line',
    ColorType: { Solid: 'solid' },
  };
});

describe('ShellComponent', () => {
  function setup() {
    TestBed.configureTestingModule({
      imports: [ShellComponent],
      providers: [
        provideRouter([]),
        { provide: LiveService, useValue: fakeLive() },
        {
          provide: ApiService,
          useValue: {
            instruments: async () => [],
            quotes: async () => [],
            candles: async () => [],
            fills: async () => [],
            orders: async () => [],
            positions: async () => [],
            riskStatus: async () => ({ halted: false, events: [] }),
            riskLimits: async () => [],
            riskRejections: async () => [],
            alerts: async () => [{ id: 7, occurredAt: '2026-12-05T10:00:00Z', severity: 'CRITICAL', source: 'risk', code: 'X', message: 'm' }],
            pnl: async () => ({ realizedPnl: null, feesPaid: null, unrealizedPnl: null, netPnl: null }),
          },
        },
        {
          provide: ModelsApi,
          useValue: {
            shadowSummary: async () => ({ enabled: false }),
            shadowDecisions: async () => [],
            momentumSummary: async () => ({
              enabled: false,
              running: false,
              reason: null,
              symbol: 'ETHUSD',
              trial: { start: '2026-12-25', end: '2027-06-25', days_done: 0, days: 182 },
              missing_days: [],
            }),
            momentumDecisions: async () => [],
          },
        },
        {
          provide: AuthService,
          useValue: {
            session: signal({ username: 'a', tradingMode: 'PAPER' }),
            reachable: signal(true),
            loadSession: async () => undefined,
            logout: async () => undefined,
          },
        },
      ],
    });
    const fixture = TestBed.createComponent(ShellComponent);
    fixture.detectChanges();
    return { fixture, el: fixture.nativeElement as HTMLElement };
  }

  it('rendersNinePanels', () => {
    const { el } = setup();
    expect(Array.from(el.querySelectorAll('section h2')).map((h) => h.textContent)).toEqual([
      'Watchlist',
      'Chart',
      'Ticket',
      'Orders',
      'Positions',
      'Risk',
      'Alerts',
      'Shadow',
      'Trials',
    ]);
  });

  it('lazyLoadsRiskPanelIntoItsSection', async () => {
    const { fixture, el } = setup();
    expect(el.querySelector('section.risk')!.textContent).toContain('Loading risk');
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(el.querySelector('section.risk app-risk-panel')).not.toBeNull();
    });
    fixture.detectChanges();
    expect(el.querySelector('section.risk')!.textContent).not.toContain('Loading risk');
  });

  it('lazyLoadsShadowPanelIntoItsSection', async () => {
    const { fixture, el } = setup();
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(el.querySelector('section.shadow app-shadow-panel')).not.toBeNull();
      expect(el.querySelector('section.shadow')!.textContent).toContain('Shadow off');
    });
    expect(el.querySelector('section.shadow')!.textContent).not.toContain('Loading shadow');
  });

  it('lazyLoadsTrialsPanelIntoItsSection', async () => {
    const { fixture, el } = setup();
    await vi.waitFor(() => {
      fixture.detectChanges();
      expect(el.querySelector('section.trials app-trials-panel')).not.toBeNull();
      expect(el.querySelector('section.trials')!.textContent).toContain('Momentum trial off');
    });
    expect(el.querySelector('section.trials')!.textContent).not.toContain('Loading trials');
  });

  it('tabSelectionMarksActivePanel', () => {
    const { fixture, el } = setup();
    const tabs = el.querySelectorAll<HTMLButtonElement>('nav button');
    tabs[3].click();
    fixture.detectChanges();
    expect(tabs[3].getAttribute('aria-pressed')).toBe('true');
    expect(el.querySelectorAll('section.active').length).toBe(1);
    expect(el.querySelector('section.active h2')!.textContent).toBe('Orders');
  });

  const settle = async (fixture: { whenStable: () => Promise<unknown>; detectChanges: () => void }) => {
    await fixture.whenStable();
    await new Promise((r) => setTimeout(r, 0));
    fixture.detectChanges();
  };

  it('alertsTabMarksAlertsSeen', async () => {
    localStorage.clear();
    const { fixture, el } = setup();
    await settle(fixture);
    expect(el.querySelector('button.bell')).not.toBeNull();
    const tabs = el.querySelectorAll<HTMLButtonElement>('nav button');
    expect(tabs[6].textContent).toBe('Alerts');
    tabs[6].click();
    await settle(fixture);
    expect(el.querySelector('section.active h2')!.textContent).toBe('Alerts');
    expect(el.querySelector('button.bell')).toBeNull();
  });

  it('bellOpensAlertsTabOnPhone', async () => {
    localStorage.clear();
    const { fixture, el } = setup();
    await settle(fixture);
    el.querySelector<HTMLButtonElement>('button.bell')!.click();
    fixture.detectChanges();
    expect(el.querySelector('section.active h2')!.textContent).toBe('Alerts');
    await settle(fixture);
    expect(el.querySelector('button.bell')).toBeNull();
  });

  it('mountsRealPanelsAndConnectsLive', () => {
    const { el } = setup();
    expect(el.querySelector('app-watchlist')).not.toBeNull();
    expect(el.querySelector('app-orders')).not.toBeNull();
    expect(el.querySelector('app-ticket')).not.toBeNull();
    expect(el.querySelector('app-positions')).not.toBeNull();
    expect(TestBed.inject(LiveService).connect).toHaveBeenCalled();
  });
});
