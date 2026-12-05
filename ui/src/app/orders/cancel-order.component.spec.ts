import { HttpErrorResponse } from '@angular/common/http';
import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { ApiService } from '../data/api.service';
import { Order } from '../data/models';
import { CancelOrderComponent } from './cancel-order.component';

@Component({
  imports: [CancelOrderComponent],
  template: `<app-cancel-order [orderId]="'abcdef12-0000-4000-8000-000000000000'" [state]="state()" (settled)="settled()" />`,
})
class Host {
  readonly state = signal('ACKED');
  readonly settled = vi.fn();
}

function setup(state = 'ACKED') {
  const api = { cancelOrder: vi.fn(async (_id: string) => ({ state: 'CANCELED' }) as Order) };
  TestBed.configureTestingModule({ providers: [{ provide: ApiService, useValue: api }] });
  const fixture = TestBed.createComponent(Host);
  fixture.componentInstance.state.set(state);
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  const btn = (t: string) => el.querySelector<HTMLButtonElement>(`[data-test=${t}]`);
  return { fixture, api, el, host: fixture.componentInstance, btn };
}

describe('CancelOrderComponent', () => {
  it.each(['ACKED', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED'])('showsCancelFor %s', (s) => {
    expect(setup(s).btn('cancel')).not.toBeNull();
  });

  it.each(['NEW', 'FILLED', 'CANCELED', 'REJECTED', 'RISK_REJECTED', 'SUBMITTED'])('hidesCancelFor %s', (s) => {
    expect(setup(s).btn('cancel')).toBeNull();
  });

  it('cancelNeedsConfirm', async () => {
    const { fixture, api, el, btn, host } = setup();
    btn('cancel')!.click();
    fixture.detectChanges();
    expect(api.cancelOrder).not.toHaveBeenCalled();
    expect(el.textContent).toContain('Cancel order abcdef12?');
    btn('confirm-cancel')!.click();
    await fixture.whenStable();
    expect(api.cancelOrder).toHaveBeenCalledWith('abcdef12-0000-4000-8000-000000000000');
    expect(host.settled).toHaveBeenCalledTimes(1);
  });

  it('keepClosesWithoutCalling', () => {
    const { fixture, api, btn } = setup();
    btn('cancel')!.click();
    fixture.detectChanges();
    btn('keep')!.click();
    fixture.detectChanges();
    expect(api.cancelOrder).not.toHaveBeenCalled();
    expect(btn('cancel')).not.toBeNull();
  });

  it('cancelConflictShownInline', async () => {
    const { fixture, api, el, btn, host } = setup();
    api.cancelOrder.mockRejectedValueOnce(new HttpErrorResponse({ status: 409, error: { error: 'order is already FILLED' } }));
    btn('cancel')!.click();
    fixture.detectChanges();
    btn('confirm-cancel')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.querySelector('[aria-live=polite]')!.textContent).toContain('order is already FILLED');
    expect(host.settled).toHaveBeenCalledTimes(1);
  });

  it('unavailableShowsStatusUnknown', async () => {
    const { fixture, api, el, btn } = setup();
    api.cancelOrder.mockRejectedValueOnce(new HttpErrorResponse({ status: 503, error: { upstream: 'core' } }));
    btn('cancel')!.click();
    fixture.detectChanges();
    btn('confirm-cancel')!.click();
    await fixture.whenStable();
    fixture.detectChanges();
    expect(el.textContent).toContain('Status unknown — core unavailable');
    expect(btn('confirm-cancel')).not.toBeNull();
  });

  it('doubleClickSendsOnce', () => {
    const { fixture, api, btn } = setup();
    api.cancelOrder.mockImplementation(() => new Promise(() => undefined));
    btn('cancel')!.click();
    fixture.detectChanges();
    const confirm = btn('confirm-cancel')!;
    confirm.click();
    confirm.click();
    expect(api.cancelOrder).toHaveBeenCalledTimes(1);
  });
});
