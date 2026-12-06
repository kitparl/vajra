import { TestBed } from '@angular/core/testing';
import { ApiService } from '../data/api.service';
import { fakeLive, FakeLive } from '../data/fakes.testing';
import { LiveService } from '../data/live.service';
import { Alert } from '../data/models';
import { AlertsService } from './alerts.service';

export const alert = (id: number, over: Partial<Alert> = {}): Alert => ({
  id,
  occurredAt: '2026-12-05T10:00:00Z',
  severity: 'WARN',
  source: 'core',
  code: 'CODE',
  message: 'm' + id,
  ...over,
});

const KEY = 'vajra.alerts.lastSeenId';

function setup(initial: Alert[] = []) {
  const api = { alerts: vi.fn(async (_limit?: number) => initial) };
  const live: FakeLive = fakeLive();
  TestBed.configureTestingModule({
    providers: [AlertsService, { provide: ApiService, useValue: api }, { provide: LiveService, useValue: live }],
  });
  const service = TestBed.inject(AlertsService);
  return { service, api, live };
}
const flush = () => new Promise((r) => setTimeout(r, 0));

describe('AlertsService', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it('bellCountsUnseenWarnAndCritical', async () => {
    localStorage.setItem(KEY, '2');
    const { service } = setup([alert(5, { severity: 'CRITICAL' }), alert(4, { severity: 'INFO' }), alert(3), alert(2), alert(1)]);
    await flush();
    expect(service.unseen()).toBe(2);
  });

  it('openingPanelClearsBell', async () => {
    const { service, live } = setup([alert(2), alert(1)]);
    await flush();
    expect(service.unseen()).toBe(2);
    service.markSeen();
    expect(service.unseen()).toBe(0);
    expect(localStorage.getItem(KEY)).toBe('2');
    live.emit({ type: 'alert', data: alert(3, { severity: 'CRITICAL' }) });
    expect(service.unseen()).toBe(1);
  });

  it('storageUnavailableStillWorks', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied');
    });
    const { service } = setup([alert(2), alert(1)]);
    await flush();
    expect(service.unseen()).toBe(2);
    service.markSeen();
    expect(service.unseen()).toBe(0);
  });

  it('dedupesLiveByIdAndCapsAt200', async () => {
    const { service, live } = setup([alert(1)]);
    await flush();
    live.emit({ type: 'alert', data: alert(1) });
    expect(service.alerts().length).toBe(1);
    for (let i = 2; i <= 250; i++) {
      live.emit({ type: 'alert', data: alert(i) });
    }
    expect(service.alerts().length).toBe(200);
    expect(service.alerts()[0].id).toBe(250);
  });

  it('stringIdsAreCoercedSoDedupeHolds', async () => {
    const { service, live } = setup([alert(1)]);
    await flush();
    live.emit({ type: 'alert', data: { ...alert(1), id: '1' as unknown as number } });
    live.emit({ type: 'alert', data: alert(1) });
    expect(service.alerts().length).toBe(1);
  });

  it('staleLoadDoesNotOverwriteNewer', async () => {
    const { service, api, live } = setup();
    await flush();
    let release!: (v: Alert[]) => void;
    api.alerts.mockImplementationOnce(() => new Promise<Alert[]>((r) => (release = r)));
    api.alerts.mockImplementationOnce(async () => [alert(9)]);
    service.load();
    live.reconnect();
    await flush();
    release([alert(1)]);
    await flush();
    expect(service.alerts().map((a) => a.id)).toEqual([9]);
  });
});
