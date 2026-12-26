import { TestBed } from '@angular/core/testing';
import { ModelsApi } from '../data/models-api.service';
import { ShadowService } from './shadow.service';

describe('ShadowService', () => {
  it('flags unavailable on failure and recovers on the next refresh', async () => {
    let fail = true;
    const api = {
      shadowSummary: vi.fn(async () => {
        if (fail) {
          throw new Error('down');
        }
        return { enabled: true } as never;
      }),
      shadowDecisions: vi.fn(async () => []),
    };
    TestBed.configureTestingModule({ providers: [ShadowService, { provide: ModelsApi, useValue: api }] });
    const service = TestBed.inject(ShadowService);
    await service.refresh();
    expect(service.unavailable()).toBe(true);
    fail = false;
    await service.refresh();
    expect(service.unavailable()).toBe(false);
    expect(service.summary()?.enabled).toBe(true);
  });

  it('paper failure does not mark shadow or drift unavailable', async () => {
    const api = {
      shadowSummary: vi.fn(async () => ({ enabled: true }) as never),
      shadowDecisions: vi.fn(async () => []),
      shadowDrift: vi.fn(async () => ({ status: 'ok' }) as never),
      paperSummary: vi.fn(async () => {
        throw new Error('404');
      }),
      paperDecisions: vi.fn(async () => []),
    };
    TestBed.configureTestingModule({ providers: [ShadowService, { provide: ModelsApi, useValue: api }] });
    const service = TestBed.inject(ShadowService);
    await service.refresh();
    expect(service.unavailable()).toBe(false);
    expect(service.driftUnavailable()).toBe(false);
    expect(service.paperUnavailable()).toBe(true);
    expect(service.summary()?.enabled).toBe(true);
    expect(service.drift()?.status).toBe('ok');
  });
});
