import { TestBed } from '@angular/core/testing';
import { ModelsApi } from '../data/models-api.service';
import { TrialsService } from './trials.service';

/** The service loads once on creation, so what fails is set before. */
function setup(failing: { momentum?: boolean; comparison?: boolean } = {}) {
  const fail = { ...failing };
  const api = {
    momentumSummary: vi.fn(async () => {
      if (fail.momentum) {
        throw new Error('404');
      }
      return { symbol: 'SOLUSD', running: true } as never;
    }),
    momentumDecisions: vi.fn(async (_symbol: string) => [{ day: '2026-12-24' }] as never),
    shadowComparison: vi.fn(async () => {
      if (fail.comparison) {
        throw new Error('down');
      }
      return { verdict: 'not_enough_data' } as never;
    }),
  };
  TestBed.configureTestingModule({ providers: [TrialsService, { provide: ModelsApi, useValue: api }] });
  return { api, fail, service: TestBed.inject(TrialsService) };
}

describe('TrialsService', () => {
  it('a momentum failure does not hide the comparison, and recovers on the next refresh', async () => {
    const { fail, service } = setup({ momentum: true });
    await service.refresh();
    expect(service.momentumUnavailable()).toBe(true);
    expect(service.comparisonUnavailable()).toBe(false);
    expect(service.comparison()?.verdict).toBe('not_enough_data');
    fail.momentum = false;
    await service.refresh();
    expect(service.momentumUnavailable()).toBe(false);
    expect(service.decisions().length).toBe(1);
  });

  it('a comparison failure does not hide momentum', async () => {
    const { service } = setup({ comparison: true });
    await service.refresh();
    expect(service.comparisonUnavailable()).toBe(true);
    expect(service.momentumUnavailable()).toBe(false);
    expect(service.momentum()?.running).toBe(true);
  });

  it('asks for the decisions of the symbol the trial runs on', async () => {
    const { api, service } = setup();
    await service.refresh();
    expect(api.momentumDecisions).toHaveBeenCalledWith('SOLUSD');
  });
});
