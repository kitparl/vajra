import { TestBed } from '@angular/core/testing';
import { ModelsApi } from '../data/models-api.service';
import { DriftReport, PaperDecision, PaperSummary, ShadowDecision, ShadowSummary } from '../data/models';
import { ShadowPanelComponent } from './shadow-panel.component';

const group = (trades: number, pnl: string, win: string | null) => ({ trades, net_pnl: pnl, fees: '0', win_rate: win });
const summary = (over: Partial<ShadowSummary> = {}): ShadowSummary => ({
  model: { name: 'sma_regime_filter', version: 1, loaded: true, reason: null },
  enabled: true,
  since: '2026-12-06T08:35:00Z',
  counts: { decisions: 83, allowed: 12, blocked: 71, open: 1, no_features: 2, error: 0 },
  allowed: group(12, '-1.2000000000', '0.25'),
  blocked: group(71, '-9.85', '0.1408450704225352'),
  all: group(83, '0E-8', '0.6666666666666666666666666667'),
  ...over,
});
const decision = (over: Partial<ShadowDecision> = {}): ShadowDecision => ({
  model_version: 1,
  decision_time: '2026-12-06T09:02:00Z',
  probability: 0.6213,
  would_allow: true,
  status: 'open',
  reason: null,
  entry_price: '100',
  exit_price: null,
  net_pnl: null,
  ...over,
});

const rejectOr = <T>(value: T | Error) => async () => {
  if (value instanceof Error) {
    throw value;
  }
  return value;
};

interface Extra {
  drift?: DriftReport | Error;
  paper?: PaperSummary | Error;
  paperDecisions?: PaperDecision[];
}

function setup(sum: ShadowSummary | Error, decisions: ShadowDecision[] = [], extra: Extra = {}) {
  const api = {
    shadowSummary: vi.fn(rejectOr(sum)),
    shadowDecisions: vi.fn(async (_l?: number) => decisions),
    shadowDrift: vi.fn(rejectOr(extra.drift ?? new Error('no drift'))),
    paperSummary: vi.fn(rejectOr(extra.paper ?? new Error('no paper'))),
    paperDecisions: vi.fn(async (_l?: number) => extra.paperDecisions ?? []),
  };
  TestBed.configureTestingModule({ providers: [{ provide: ModelsApi, useValue: api }] });
  const fixture = TestBed.createComponent(ShadowPanelComponent);
  fixture.detectChanges();
  return { fixture, api, el: fixture.nativeElement as HTMLElement };
}
const settle = async (fixture: { whenStable: () => Promise<unknown>; detectChanges: () => void }) => {
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r, 0));
  fixture.detectChanges();
};
const drift = (over: Partial<DriftReport> = {}): DriftReport => ({
  model: { name: 'sma_regime_filter', version: 3, loaded: true, reason: null },
  status: 'alert',
  samples: 200,
  window: 200,
  features: [
    { name: 'vol_15', psi: 0.3127, status: 'alert' },
    { name: 'ret_15', psi: 0.0412, status: 'ok' },
  ],
  ...over,
});
const paper = (over: Partial<PaperSummary> = {}): PaperSummary => ({
  enabled: true,
  model: { loaded: true, name: 'sma_regime_filter', version: 3, threshold: 0.5, manifest_sha256: 'abcdef0123456789ffff', reason: null },
  counts: { allow: 2, block: 5, no_features: 0, error: 1 },
  ...over,
});
const paperDecision = (over: Partial<PaperDecision> = {}): PaperDecision => ({
  strategy: 'sma_cross',
  symbol: 'BTCUSD',
  decision_time: '2026-12-17T10:00:00Z',
  created_at: '2026-12-17T10:00:05Z',
  manifest_sha256: 'abcdef0123456789ffff',
  model_name: 'sma_regime_filter',
  model_version: 3,
  probability: 0.4123,
  threshold: 0.5,
  verdict: 'block',
  reason: null,
  signal_id: null,
  ...over,
});
const tableRows = (el: HTMLElement, test: string) =>
  Array.from(el.querySelectorAll(`[data-test=${test}] tbody tr`)).map((r) => Array.from(r.children).map((c) => c.textContent!.trim()));
const text = (el: HTMLElement) => el.textContent!.replace(/\s+/g, ' ');

describe('ShadowPanelComponent', () => {
  afterEach(() => vi.useRealTimers());

  describe('drift', () => {
    it('shows drift status with per-feature PSI and status words', async () => {
      const { fixture, el } = setup(summary(), [], { drift: drift() });
      await settle(fixture);
      expect(text(el)).toContain('DRIFT alert');
      expect(text(el)).toContain('200/200 samples');
      expect(tableRows(el, 'drift')).toEqual([
        ['vol_15', '0.31', 'alert'],
        ['ret_15', '0.04', 'ok'],
      ]);
    });

    it('drift without reference shows status and no table', async () => {
      const { fixture, el } = setup(summary(), [], { drift: drift({ status: 'no_reference', samples: 8, features: [] }) });
      await settle(fixture);
      expect(text(el)).toContain('DRIFT no_reference');
      expect(text(el)).toContain('8/200 samples');
      expect(el.querySelector('[data-test=drift]')).toBeNull();
    });

    it('drift unavailable keeps shadow visible', async () => {
      const { fixture, el } = setup(summary(), [], { drift: new Error('down') });
      await settle(fixture);
      expect(text(el)).toContain('Drift unavailable');
      expect(el.querySelector('[data-test=summary]')).not.toBeNull();
    });
  });

  describe('paper filter', () => {
    it('shows model, threshold, counts and decisions', async () => {
      const { fixture, api, el } = setup(summary(), [], {
        paper: paper(),
        paperDecisions: [
          paperDecision(),
          paperDecision({ decision_time: '2026-12-17T09:30:00Z', probability: null, verdict: 'error', reason: 'history_unavailable' }),
        ],
      });
      await settle(fixture);
      expect(api.paperDecisions).toHaveBeenCalledWith(20);
      const t = text(el);
      expect(t).toContain('PAPER FILTER sma_regime_filter v3 · threshold 0.50 · pin abcdef012345');
      expect(t).toContain('allow 2 · block 5 · no_features 0 · errors 1');
      expect(tableRows(el, 'paper-decisions')).toEqual([
        ['15:30', '0.41', 'BLOCK', '—'],
        ['15:00', '—', 'ERROR', 'history_unavailable'],
      ]);
    });

    it('paper disabled shows off', async () => {
      const { fixture, el } = setup(summary(), [], { paper: paper({ enabled: false }) });
      await settle(fixture);
      expect(text(el)).toContain('Paper filter off');
      expect(el.querySelector('[data-test=paper-decisions]')).toBeNull();
    });

    it('paper enabled without a pin shows the reason', async () => {
      const model = { loaded: false, name: null, version: null, threshold: null, manifest_sha256: null, reason: 'pin missing' };
      const { fixture, el } = setup(summary(), [], { paper: paper({ model }) });
      await settle(fixture);
      expect(text(el)).toContain('Paper model not loaded: pin missing');
    });

    it('paper unavailable keeps shadow and drift visible', async () => {
      const { fixture, el } = setup(summary(), [], { drift: drift(), paper: new Error('404') });
      await settle(fixture);
      expect(text(el)).toContain('Paper filter unavailable');
      expect(el.querySelector('[data-test=summary]')).not.toBeNull();
      expect(el.querySelector('[data-test=drift]')).not.toBeNull();
    });

    it('drift and paper still show when shadow is off', async () => {
      const { fixture, el } = setup(summary({ enabled: false }), [], { drift: drift({ status: 'no_reference', features: [] }), paper: paper() });
      await settle(fixture);
      expect(text(el)).toContain('Shadow off');
      expect(text(el)).toContain('DRIFT no_reference');
      expect(text(el)).toContain('PAPER FILTER');
    });
  });

  it('renders allowed and blocked rows', async () => {
    const { fixture, api, el } = setup(summary(), [
      decision(),
      decision({ decision_time: '2026-12-06T08:05:00Z', probability: 0.31, would_allow: false, status: 'closed', net_pnl: '-0.1400000000' }),
    ]);
    await settle(fixture);
    expect(api.shadowDecisions).toHaveBeenCalledWith(20);
    const t = text(el);
    expect(t).toContain('SHADOW sma_regime_filter v1');
    expect(t).toContain('since 06 Dec 14:05 IST');
    const summaryRows = Array.from(el.querySelectorAll('[data-test=summary] tbody tr')).map((r) =>
      Array.from(r.children).map((c) => c.textContent!.trim()),
    );
    expect(summaryRows).toEqual([
      ['would ALLOW', '12', '-1.20', '25%'],
      ['would BLOCK', '71', '-9.85', '14%'],
      ['all', '83', '0.00', '67%'],
    ]);
    expect(t).toContain('open 1 · no_features 2 · errors 0');
    const rows = Array.from(el.querySelectorAll('[data-test=decisions] tbody tr')).map((r) =>
      Array.from(r.querySelectorAll('td')).map((c) => c.textContent!.trim()),
    );
    expect(rows).toEqual([
      ['14:32', '0.62', 'ALLOW', 'open', '—'],
      ['13:35', '0.31', 'BLOCK', 'closed', '-0.14'],
    ]);
  });

  it('shows Shadow off when disabled', async () => {
    const { fixture, el } = setup(summary({ enabled: false }));
    await settle(fixture);
    expect(text(el)).toContain('Shadow off');
    expect(el.querySelector('[data-test=decisions]')).toBeNull();
  });

  it('shows model reason when not loaded', async () => {
    const { fixture, el } = setup(summary({ model: { name: null, version: null, loaded: false, reason: 'no_model_file' } }));
    await settle(fixture);
    expect(text(el)).toContain('Model not loaded: no_model_file');
  });

  it('shows unavailable on error', async () => {
    const { fixture, el } = setup(new Error('boom'));
    await settle(fixture);
    expect(text(el)).toContain('Shadow unavailable');
  });

  it('polls every 60 s and stops on destroy', async () => {
    vi.useFakeTimers();
    const { fixture, api } = setup(summary());
    await vi.advanceTimersByTimeAsync(0);
    expect(api.shadowSummary).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.shadowSummary).toHaveBeenCalledTimes(2);
    fixture.destroy();
    await vi.advanceTimersByTimeAsync(180_000);
    expect(api.shadowSummary).toHaveBeenCalledTimes(2);
  });

  describe('after a successful load', () => {
    function flaky() {
      let fail = false;
      const api = {
        shadowSummary: vi.fn(async () => {
          if (fail) {
            throw new Error('down');
          }
          return summary();
        }),
        shadowDecisions: vi.fn(async (_l?: number) => [decision()]),
      };
      TestBed.configureTestingModule({ providers: [{ provide: ModelsApi, useValue: api }] });
      const fixture = TestBed.createComponent(ShadowPanelComponent);
      fixture.detectChanges();
      return { fixture, el: fixture.nativeElement as HTMLElement, setFail: (v: boolean) => (fail = v) };
    }

    it('shows stale banner when a refresh fails after a success', async () => {
      vi.useFakeTimers({ now: new Date('2026-12-06T09:02:00Z') });
      const { fixture, el, setFail } = flaky();
      await vi.advanceTimersByTimeAsync(0);
      fixture.detectChanges();
      expect(text(el)).not.toContain('Shadow unavailable');
      setFail(true);
      await vi.advanceTimersByTimeAsync(60_000);
      fixture.detectChanges();
      expect(text(el)).toContain('Shadow unavailable — showing data from 14:32 IST');
      expect(el.querySelector('[data-test=decisions]')).not.toBeNull();
    });

    it('clears stale banner on next success', async () => {
      vi.useFakeTimers({ now: new Date('2026-12-06T09:02:00Z') });
      const { fixture, el, setFail } = flaky();
      await vi.advanceTimersByTimeAsync(0);
      setFail(true);
      await vi.advanceTimersByTimeAsync(60_000);
      fixture.detectChanges();
      expect(text(el)).toContain('Shadow unavailable');
      setFail(false);
      await vi.advanceTimersByTimeAsync(60_000);
      fixture.detectChanges();
      expect(text(el)).not.toContain('Shadow unavailable');
    });
  });
});
