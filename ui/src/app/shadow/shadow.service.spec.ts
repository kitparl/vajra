import { TestBed } from '@angular/core/testing';
import { ApiService } from '../data/api.service';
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
    TestBed.configureTestingModule({ providers: [ShadowService, { provide: ApiService, useValue: api }] });
    const service = TestBed.inject(ShadowService);
    await service.refresh();
    expect(service.unavailable()).toBe(true);
    fail = false;
    await service.refresh();
    expect(service.unavailable()).toBe(false);
    expect(service.summary()?.enabled).toBe(true);
  });
});
