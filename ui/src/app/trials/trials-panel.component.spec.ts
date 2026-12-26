import { TestBed } from '@angular/core/testing';
import { ModelsApi } from '../data/models-api.service';
import { ModelComparison, MomentumDecision, MomentumSummary } from '../data/models';
import { TrialsPanelComponent } from './trials-panel.component';

const summary = (over: Partial<MomentumSummary> = {}): MomentumSummary => ({
  enabled: true,
  running: true,
  reason: null,
  symbol: 'ETHUSD',
  trial: { start: '2026-12-25', end: '2027-06-25', days_done: 1, days: 182 },
  missing_days: [],
  ...over,
});
const decision = (over: Partial<MomentumDecision> = {}): MomentumDecision => ({
  symbol: 'ETHUSD',
  day: '2026-12-24',
  decided_at: '2026-12-25T11:55:04Z',
  close: '1560.15',
  close_28d_ago: '1688.35',
  target: 0,
  position: 0,
  owned: false,
  action: 'NONE',
  signal_id: null,
  reason: null,
  ...over,
});
const model = (version: number | null, reason: string | null = null) => ({
  name: version === null ? null : 'sma_regime_filter',
  version,
  loaded: version !== null,
  reason,
});
const comparison = (over: Partial<ModelComparison> = {}): ModelComparison => ({
  champion: model(3),
  challenger: model(4),
  verdict: 'not_enough_data',
  days: 0,
  pairs: 1,
  disagreements: 1,
  champion_net: '0',
  challenger_net: '0.290912',
  difference: '0.290912',
  needed: { days: 14, disagreements: 30 },
  ...over,
});

const rejectOr = <T>(value: T | Error) => async () => {
  if (value instanceof Error) {
    throw value;
  }
  return value;
};

async function render(sum: MomentumSummary | Error, rows: MomentumDecision[] = [], compared: ModelComparison | Error = comparison()) {
  const api = {
    momentumSummary: rejectOr(sum),
    momentumDecisions: async () => rows,
    shadowComparison: rejectOr(compared),
  };
  TestBed.configureTestingModule({ providers: [{ provide: ModelsApi, useValue: api }] });
  const fixture = TestBed.createComponent(TrialsPanelComponent);
  fixture.detectChanges();
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r, 0));
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  const part = (label: string) => el.querySelector(`section[aria-label="${label}"]`)!;
  const text = (e: Element) => (e.textContent ?? '').replace(/\s+/g, ' ');
  return { momentum: part('Momentum trial'), models: part('Champion vs challenger'), text };
}

describe('TrialsPanelComponent momentum', () => {
  it('shows the progress and each decision', async () => {
    const { momentum, text } = await render(summary(), [decision()]);
    for (const words of ['ETHUSD', 'PAPER', '25 Dec 2026 to 25 Jun 2027', '1 of 182 days', 'Paper P&L is not evidence of profit.']) {
      expect(text(momentum)).toContain(words);
    }
    const cells = Array.from(momentum.querySelectorAll('tbody tr td')).map((c) => c.textContent!.trim());
    expect(cells).toEqual(['24 Dec', '1560.15', '1688.35', '-7.6%', 'NONE', '—']);
    expect(text(momentum)).toContain('24 Dec: NONE (out of the market)');
    expect(momentum.querySelector('[role="alert"]')).toBeNull();
  });

  it('says when it keeps holding, and shows a rise with a plus', async () => {
    const { momentum, text } = await render(summary(), [decision({ close: '110', close_28d_ago: '100', target: 1, position: 1, owned: true })]);
    expect(text(momentum)).toContain('24 Dec: NONE (holding long)');
    expect(text(momentum)).toContain('+10.0%');
  });

  it('names an order day and a position that is not its own', async () => {
    const buy = await render(summary(), [decision({ target: 1, action: 'BUY' })]);
    expect(buy.text(buy.momentum)).toContain('24 Dec: BUY');
    TestBed.resetTestingModule();
    const other = await render(summary(), [decision({ position: 1, reason: "position is not momentum's" })]);
    expect(other.text(other.momentum)).toContain("NONE (position is not momentum's)");
    expect(other.text(other.momentum)).not.toContain('out of the market');
  });

  it('warns about days without a decision', async () => {
    const { momentum, text } = await render(summary({ missing_days: ['2026-12-27'] }), [decision()]);
    expect(text(momentum.querySelector('[role="alert"]')!)).toContain('No decision for 27 Dec');
  });

  it('shortens a long list of missing days to the newest five', async () => {
    const days = ['2026-12-24', '2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28', '2026-12-29', '2026-12-30'];
    const { momentum, text } = await render(summary({ missing_days: days }));
    const alert = text(momentum.querySelector('[role="alert"]')!);
    expect(alert).toContain('No decision for 7 days, newest: 26 Dec, 27 Dec, 28 Dec, 29 Dec, 30 Dec');
    expect(alert).not.toContain('25 Dec');
  });

  it('shows a skipped day with its reason and no numbers', async () => {
    const skipped = decision({ close: null, close_28d_ago: null, target: null, action: 'SKIPPED', reason: 'no candle after 23:55' });
    const { momentum, text } = await render(summary(), [skipped]);
    expect(text(momentum)).toContain('24 Dec: SKIPPED (no candle after 23:55)');
    const cells = Array.from(momentum.querySelectorAll('tbody tr td')).map((c) => c.textContent!.trim());
    expect(cells).toEqual(['24 Dec', '—', '—', '—', 'SKIPPED', 'no candle after 23:55']);
    expect(text(momentum)).not.toContain('NaN');
  });

  it('says off, and does not warn about missing days then', async () => {
    const { momentum, text } = await render(summary({ enabled: false, running: false, missing_days: ['2026-12-27'] }));
    expect(text(momentum)).toContain('Momentum trial off');
    expect(momentum.querySelector('[role="alert"]')).toBeNull();
  });

  it('says why it is not running', async () => {
    const { momentum, text } = await render(summary({ running: false, reason: 'TRADING_MODE is DELTA_TESTNET' }));
    expect(text(momentum.querySelector('[role="alert"]')!)).toContain('Momentum trial not running: TRADING_MODE is DELTA_TESTNET');
  });

  it('says when there is no decision yet', async () => {
    const { momentum, text } = await render(summary());
    expect(text(momentum)).toContain('No decision yet');
    expect(momentum.querySelector('table')).toBeNull();
  });

  it('unavailable keeps the comparison visible', async () => {
    const { momentum, models, text } = await render(new Error('404'));
    expect(text(momentum)).toContain('Momentum trial unavailable');
    expect(text(models)).toContain('Not enough data yet');
  });
});

describe('TrialsPanelComponent champion vs challenger', () => {
  it('shows versions, progress and both nets', async () => {
    const { models, text } = await render(summary());
    for (const words of ['CHAMPION v3 vs CHALLENGER v4', 'Not enough data yet', 'days 0 (needs 14)', 'disagreements 1 (needs 30)']) {
      expect(text(models)).toContain(words);
    }
    const cells = Array.from(models.querySelectorAll('tbody td')).map((c) => c.textContent!.trim());
    expect(cells).toEqual(['0.00', '0.29', '+0.29']);
  });

  it.each([
    ['no_clear_difference', 'No clear difference'],
    ['challenger_better', 'Challenger is better'],
    ['champion_better', 'Champion is better'],
  ] as const)('says %s in words', async (verdict, words) => {
    const { models, text } = await render(summary(), [], comparison({ verdict, difference: '-0.349' }));
    expect(text(models)).toContain(words);
    expect(text(models)).toContain('-0.35');
  });

  it('challenger off or not loaded shows no numbers', async () => {
    const off = await render(summary(), [], comparison({ challenger: model(null) }));
    expect(off.text(off.models)).toContain('Challenger off');
    expect(off.models.querySelector('table')).toBeNull();
    TestBed.resetTestingModule();
    const broken = await render(summary(), [], comparison({ challenger: model(null, 'champion is not loaded') }));
    expect(broken.text(broken.models)).toContain('Challenger not loaded: champion is not loaded');
    expect(broken.models.querySelector('table')).toBeNull();
  });

  it('champion off shows no numbers', async () => {
    const { models, text } = await render(summary(), [], comparison({ champion: model(null), challenger: model(null) }));
    expect(text(models)).toContain('Champion off');
    expect(models.querySelector('table')).toBeNull();
  });

  it('unavailable keeps momentum visible', async () => {
    const { momentum, models, text } = await render(summary(), [decision()], new Error('down'));
    expect(text(models)).toContain('Comparison unavailable');
    expect(text(momentum)).toContain('24 Dec: NONE');
  });
});
