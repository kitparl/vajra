import { HttpErrorResponse } from '@angular/common/http';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { ApiService } from '../data/api.service';
import { FakeLive, fakeLive } from '../data/fakes.testing';
import { LiveService } from '../data/live.service';
import { RiskActionResult } from '../data/models';
import { KillDialogComponent } from './kill-dialog.component';

const ok = (over: Partial<RiskActionResult> = {}): RiskActionResult => ({ halted: true, flattened: true, detail: null, ...over });

function setup(mode: 'kill' | 'resume' = 'kill') {
  const api = { kill: vi.fn(async (_r?: string) => ok()), resume: vi.fn(async (_r?: string) => ok({ halted: false, flattened: null })) };
  const live: FakeLive = fakeLive();
  TestBed.configureTestingModule({
    providers: [
      { provide: ApiService, useValue: api },
      { provide: LiveService, useValue: live },
    ],
  });
  const fixture = TestBed.createComponent(KillDialogComponent);
  fixture.componentRef.setInput('mode', mode);
  const done = vi.fn();
  fixture.componentInstance.done.subscribe(done);
  fixture.detectChanges();
  return { fixture, api, live, done, el: fixture.nativeElement as HTMLElement };
}

type Fx = ComponentFixture<KillDialogComponent>;
const confirm = (el: HTMLElement) => el.querySelector<HTMLButtonElement>('[data-test=confirm]')!;
const typeText = (fx: Fx, value: string) => {
  const input = (fx.nativeElement as HTMLElement).querySelector<HTMLInputElement>('[name=confirmation]')!;
  input.value = value;
  input.dispatchEvent(new Event('input'));
  fx.detectChanges();
};
const settle = async (fx: Fx) => {
  await fx.whenStable();
  fx.detectChanges();
};
const unavailable = () => new HttpErrorResponse({ status: 503, error: { error: 'UPSTREAM_UNAVAILABLE', upstream: 'risk' } });

describe('KillDialogComponent', () => {
  beforeAll(() => {
    // jsdom has no modal dialog support; model the open state only.
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
      this.setAttribute('open', '');
    };
  });

  it('confirmOnlyForExactKill', () => {
    const { fixture, el } = setup();
    for (const [text, enabled] of [['KILL', true], ['kill', false], ['KILLX', false], ['', false], ['KIL L', false], [' KILL ', true]] as const) {
      typeText(fixture, text);
      expect(confirm(el).disabled, `"${text}"`).toBe(!enabled);
    }
  });

  it('resumeNeedsExactResume', () => {
    const { fixture, el } = setup('resume');
    typeText(fixture, 'KILL');
    expect(confirm(el).disabled).toBe(true);
    typeText(fixture, 'resume');
    expect(confirm(el).disabled).toBe(true);
    typeText(fixture, 'RESUME');
    expect(confirm(el).disabled).toBe(false);
    expect(el.textContent).toContain('This resumes trading.');
  });

  it('killModeStatesConsequenceAndOpensModalWithFocusOnInput', () => {
    const { fixture, el } = setup();
    expect(el.textContent).toContain('This halts all trading and flattens open positions.');
    expect(el.querySelector('dialog')!.hasAttribute('open')).toBe(true);
    expect(el.querySelector('[name=reason]')!.getAttribute('maxlength')).toBe('200');
    expect(fixture).toBeTruthy();
  });

  it('focusGoesToConfirmationInput', () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: ApiService, useValue: {} },
        { provide: LiveService, useValue: fakeLive() },
      ],
    });
    const fixture = TestBed.createComponent(KillDialogComponent);
    fixture.componentRef.setInput('mode', 'kill');
    document.body.appendChild(fixture.nativeElement);
    fixture.detectChanges();
    try {
      expect(document.activeElement).toBe((fixture.nativeElement as HTMLElement).querySelector('[name=confirmation]'));
    } finally {
      fixture.nativeElement.remove();
    }
  });

  it('killAnsweredNotHaltedShowsTruth', async () => {
    const { fixture, api, live, el } = setup();
    api.kill.mockResolvedValue(ok({ halted: false, flattened: null, detail: 'resume won' }));
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    const result = el.querySelector('[data-test=result]')!;
    expect(result.textContent).toContain('Not halted — a later resume won. Press Kill again if needed.');
    expect(result.textContent).toContain('resume won');
    expect(result.textContent).not.toContain('Trading halted');
    expect(result.classList.contains('danger')).toBe(true);
    expect(live.setHalted).toHaveBeenCalledWith(false);
  });

  it('resumeAnsweredStillHaltedShowsTruth', async () => {
    const { fixture, api, live, el } = setup('resume');
    api.resume.mockResolvedValue(ok({ halted: true, flattened: null, detail: 'still locked' }));
    typeText(fixture, 'RESUME');
    confirm(el).click();
    await settle(fixture);
    const result = el.querySelector('[data-test=result]')!;
    expect(result.textContent).toContain('Still halted — resume did not take effect.');
    expect(result.textContent).toContain('still locked');
    expect(result.textContent).not.toContain('Trading resumed');
    expect(result.classList.contains('danger')).toBe(true);
    expect(live.setHalted).toHaveBeenCalledWith(true);
  });

  it('nativeCloseNotifiesTopBar', () => {
    const { done, el } = setup();
    el.querySelector('dialog')!.dispatchEvent(new Event('close'));
    expect(done).toHaveBeenCalledTimes(1);
  });

  it('closeDuringFlightKeepsRequestAndResult', async () => {
    const { fixture, api, done, el } = setup();
    let finish!: (r: RiskActionResult) => void;
    api.kill.mockReturnValue(new Promise<RiskActionResult>((r) => (finish = r)));
    typeText(fixture, 'KILL');
    confirm(el).click();
    const dialog = el.querySelector('dialog')!;
    dialog.removeAttribute('open');
    dialog.dispatchEvent(new Event('close'));
    expect(done).not.toHaveBeenCalled();
    expect(dialog.hasAttribute('open')).toBe(true);
    finish(ok());
    await settle(fixture);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Trading halted. Positions flattened.');
  });

  it('escWhileInFlightDoesNotClose', () => {
    const { fixture, api, done, el } = setup();
    api.kill.mockReturnValue(new Promise<RiskActionResult>(() => undefined));
    typeText(fixture, 'KILL');
    confirm(el).click();
    const esc = new Event('cancel', { cancelable: true });
    el.querySelector('dialog')!.dispatchEvent(esc);
    expect(done).not.toHaveBeenCalled();
    expect(esc.defaultPrevented).toBe(true);
  });

  it('doubleClickSendsOnce', async () => {
    const { fixture, api, el } = setup();
    typeText(fixture, 'KILL');
    confirm(el).click();
    confirm(el).click();
    await settle(fixture);
    expect(api.kill).toHaveBeenCalledTimes(1);
  });

  it('sendsTrimmedReasonOrNone', async () => {
    const { fixture, api, el } = setup();
    const reason = el.querySelector<HTMLInputElement>('[name=reason]')!;
    reason.value = '  fat finger ';
    reason.dispatchEvent(new Event('input'));
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    expect(api.kill).toHaveBeenCalledWith('fat finger');
  });

  it('flattenedTrueShowsSuccessTextAndUpdatesRiskFromResponse', async () => {
    const { fixture, api, live, el } = setup();
    typeText(fixture, 'KILL');
    confirm(el).click();
    expect(live.setHalted).not.toHaveBeenCalled();
    await settle(fixture);
    expect(api.kill).toHaveBeenCalled();
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Trading halted. Positions flattened.');
    expect(live.setHalted).toHaveBeenCalledWith(true);
    expect(el.querySelector('[data-test=result]')!.classList.contains('danger')).toBe(false);
  });

  it('flattenNotConfirmedShownInRed', async () => {
    const { fixture, api, el } = setup();
    api.kill.mockResolvedValue(ok({ flattened: false, detail: 'venue timeout' }));
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    const result = el.querySelector('[data-test=result]')!;
    expect(result.textContent).toContain('Trading halted. Flatten NOT confirmed — check positions.');
    expect(result.textContent).toContain('venue timeout');
    expect(result.classList.contains('danger')).toBe(true);
  });

  it('killUnknownOn503ShowsRetry', async () => {
    const { fixture, api, live, el } = setup();
    api.kill.mockRejectedValueOnce(unavailable());
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Kill status unknown — risk unavailable. Retry.');
    expect(live.setHalted).not.toHaveBeenCalled();
    el.querySelector<HTMLButtonElement>('[data-test=retry]')!.click();
    await settle(fixture);
    expect(api.kill).toHaveBeenCalledTimes(2);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Trading halted. Positions flattened.');
  });

  it('resumeUnknownUsesResumeWording', async () => {
    const { fixture, api, el } = setup('resume');
    api.resume.mockRejectedValueOnce(unavailable());
    typeText(fixture, 'RESUME');
    confirm(el).click();
    await settle(fixture);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Resume status unknown — risk unavailable. Retry.');
  });

  it('resumeShowsTradingResumed', async () => {
    const { fixture, live, el } = setup('resume');
    typeText(fixture, 'RESUME');
    confirm(el).click();
    await settle(fixture);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('Trading resumed.');
    expect(live.setHalted).toHaveBeenCalledWith(false);
  });

  it('other4xxShowsClassifiedMessage', async () => {
    const { fixture, api, el } = setup();
    api.kill.mockRejectedValueOnce(new HttpErrorResponse({ status: 403, error: { error: 'CSRF' } }));
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    expect(el.querySelector('[data-test=result]')!.textContent).toContain('CSRF');
  });

  it('resultStaysUntilClosed', async () => {
    const { fixture, done, el } = setup();
    typeText(fixture, 'KILL');
    confirm(el).click();
    await settle(fixture);
    await settle(fixture);
    expect(done).not.toHaveBeenCalled();
    expect(el.querySelector('[data-test=result]')).not.toBeNull();
    el.querySelector<HTMLButtonElement>('[data-test=close]')!.click();
    expect(done).toHaveBeenCalledTimes(1);
  });

  it('escCancelsWithoutSending', () => {
    const { api, done, el } = setup();
    el.querySelector('dialog')!.dispatchEvent(new Event('cancel', { cancelable: true }));
    expect(done).toHaveBeenCalledTimes(1);
    expect(api.kill).not.toHaveBeenCalled();
  });

  it('cancelButtonClosesWithoutSending', () => {
    const { fixture, api, done, el } = setup();
    typeText(fixture, 'KILL');
    el.querySelector<HTMLButtonElement>('[data-test=cancel]')!.click();
    expect(done).toHaveBeenCalledTimes(1);
    expect(api.kill).not.toHaveBeenCalled();
  });
});
