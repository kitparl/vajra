import { TestBed } from '@angular/core/testing';
import { HttpErrorResponse } from '@angular/common/http';
import { ApiService } from '../data/api.service';
import { fakeLive, FakeLive } from '../data/fakes.testing';
import { formatTime } from '../data/format-time';
import { LiveService } from '../data/live.service';
import { Alert } from '../data/models';
import { AlertsPanelComponent } from './alerts-panel.component';
import { AlertsService } from './alerts.service';

const alert = (id: number, over: Partial<Alert> = {}): Alert => ({
  id,
  occurredAt: '2026-12-05T10:00:00Z',
  severity: 'WARN',
  source: 'core',
  code: 'CODE',
  message: 'm' + id,
  ...over,
});

function setup(initial: Alert[] = [], fail?: unknown) {
  const api = {
    alerts: vi.fn(async (_limit?: number) => {
      if (fail) {
        throw fail;
      }
      return initial;
    }),
  };
  const live: FakeLive = fakeLive();
  TestBed.configureTestingModule({
    providers: [AlertsService, { provide: ApiService, useValue: api }, { provide: LiveService, useValue: live }],
  });
  const fixture = TestBed.createComponent(AlertsPanelComponent);
  fixture.detectChanges();
  return { fixture, api, live, el: fixture.nativeElement as HTMLElement };
}
const settle = async (fixture: { whenStable: () => Promise<unknown>; detectChanges: () => void }) => {
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r, 0));
  fixture.detectChanges();
};
const rows = (el: HTMLElement) => Array.from(el.querySelectorAll('[data-test=alerts] tbody tr'));
const cells = (row: Element) => Array.from(row.querySelectorAll('td')).map((c) => c.textContent!.trim());

describe('AlertsPanelComponent', () => {
  beforeEach(() => localStorage.clear());

  it('listsNewestFirstAndLiveAppends', async () => {
    const { fixture, api, live, el } = setup([alert(3, { code: 'C3' }), alert(2)]);
    await settle(fixture);
    expect(api.alerts).toHaveBeenCalledWith(50);
    expect(cells(rows(el)[0])).toEqual([formatTime('2026-12-05T10:00:00Z'), 'WARN', 'core', 'C3', 'm3']);
    live.emit({ type: 'alert', data: alert(4, { source: 'risk', code: 'C4' }) });
    live.emit({ type: 'alert', data: alert(4) });
    fixture.detectChanges();
    expect(rows(el).length).toBe(3);
    expect(cells(rows(el)[0])[3]).toBe('C4');
  });

  it('criticalShownWithTextNotOnlyColour', async () => {
    const { fixture, el } = setup([alert(2, { severity: 'CRITICAL' }), alert(1, { severity: 'INFO' })]);
    await settle(fixture);
    expect(cells(rows(el)[0])[1]).toBe('CRITICAL');
    expect(rows(el)[0].classList.contains('critical')).toBe(true);
    expect(rows(el)[1].classList.contains('critical')).toBe(false);
  });

  it('refetchOnReconnect', async () => {
    const { fixture, api, live } = setup([alert(1)]);
    await settle(fixture);
    const before = api.alerts.mock.calls.length;
    live.reconnect();
    expect(api.alerts.mock.calls.length).toBe(before + 1);
  });

  it('focusingListMarksSeen', async () => {
    const { fixture, el } = setup([alert(2)]);
    await settle(fixture);
    const service = TestBed.inject(AlertsService);
    expect(service.unseen()).toBe(1);
    el.querySelector<HTMLElement>('.scroll')!.dispatchEvent(new Event('focusin', { bubbles: true }));
    expect(service.unseen()).toBe(0);
  });

  it('showsNoticeOnFailure', async () => {
    const { fixture, el } = setup([], new HttpErrorResponse({ status: 503, error: { upstream: 'core' } }));
    await settle(fixture);
    expect(el.querySelector('app-panel-notice')!.textContent).toContain('core unavailable');
  });
});
