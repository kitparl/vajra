import { ChangeDetectionStrategy, Component, ElementRef, afterNextRender, computed, inject, input, output, signal, viewChild } from '@angular/core';
import { ApiService } from '../data/api.service';
import { LiveService } from '../data/live.service';
import { RiskActionResult } from '../data/models';
import { classifyWriteError } from '../data/write-error';

type Mode = 'kill' | 'resume';

type Result =
  | { kind: 'done'; text: string; detail: string | null; danger: boolean }
  | { kind: 'rejected'; message: string }
  | { kind: 'unknown' };

const CONFIRM_WORD: Record<Mode, string> = { kill: 'KILL', resume: 'RESUME' };

/**
 * Modal confirmation for the kill switch and its resume. The state shown elsewhere changes only from risk's answer,
 * never before it, and the result stays on screen until the user closes the dialog.
 */
@Component({
  selector: 'app-kill-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <dialog #dialog aria-labelledby="kill-title" (cancel)="onEsc($event)" (close)="onNativeClose()">
      <h2 id="kill-title">{{ mode() === 'kill' ? 'Kill switch' : 'Resume trading' }}</h2>
      <p>{{ mode() === 'kill' ? 'This halts all trading and flattens open positions.' : 'This resumes trading.' }}</p>
      @if (result()?.kind !== 'done') {
        <label>Type {{ word() }} to confirm
          <input #confirmation name="confirmation" autocomplete="off" autofocus [value]="typed()"
            (input)="typed.set($any($event.target).value)" />
        </label>
        <label>Reason (optional)
          <input name="reason" autocomplete="off" maxlength="200" [value]="reason()" (input)="reason.set($any($event.target).value)" />
        </label>
      }
      <div class="result" role="status" aria-live="polite" data-test="result-region">
        @switch (result()?.kind) {
          @case ('done') {
            <div data-test="result" [class.danger]="doneDanger()">
              <p>{{ doneText() }}</p>
              @if (doneDetail(); as d) {
                <p>{{ d }}</p>
              }
            </div>
          }
          @case ('rejected') {
            <p data-test="result" class="danger">{{ rejectedText() }}</p>
          }
          @case ('unknown') {
            <p data-test="result" class="danger">{{ unknownText() }}</p>
            <button type="button" data-test="retry" [disabled]="inFlight()" (click)="send()">Retry</button>
          }
        }
      </div>
      <div class="actions">
        @if (result()?.kind === 'done') {
          <button type="button" data-test="close" (click)="done.emit()">Close</button>
        } @else {
          <button type="button" data-test="cancel" [disabled]="inFlight()" (click)="done.emit()">Cancel</button>
          <button type="button" data-test="confirm" class="primary" [disabled]="!canConfirm()" (click)="send()">
            {{ mode() === 'kill' ? 'Kill trading' : 'Resume trading' }}
          </button>
        }
      </div>
    </dialog>
  `,
  styles: `
    dialog { max-width: 420px; padding: var(--space-4); background: var(--surface); color: var(--text);
      border: 2px solid var(--danger); border-radius: var(--radius); }
    dialog::backdrop { background: rgb(0 0 0 / 0.6); }
    h2 { margin: 0 0 var(--space-2); }
    label { display: grid; gap: var(--space-1); margin-top: var(--space-2); font-size: 13px; color: var(--text-muted); }
    input { padding: var(--space-2); font: inherit; min-height: 40px; background: var(--surface-2); color: var(--text);
      border: 1px solid var(--border); border-radius: var(--radius); }
    .result p { margin: var(--space-2) 0 0; font-weight: 600; }
    .danger { color: var(--danger); }
    .actions { display: flex; gap: var(--space-2); justify-content: flex-end; margin-top: var(--space-3); }
    button { padding: var(--space-2) var(--space-3); min-height: 40px; background: var(--surface-2); color: var(--text);
      border: 1px solid var(--border); border-radius: var(--radius); cursor: pointer; }
    button.primary { background: var(--danger); color: var(--danger-contrast); border-color: var(--danger); }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
  `,
})
export class KillDialogComponent {
  private readonly api = inject(ApiService);
  private readonly live = inject(LiveService);
  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');

  readonly mode = input.required<Mode>();
  readonly done = output<void>();

  protected readonly typed = signal('');
  protected readonly reason = signal('');
  protected readonly inFlight = signal(false);
  protected readonly result = signal<Result | null>(null);
  protected readonly word = computed(() => CONFIRM_WORD[this.mode()]);
  protected readonly canConfirm = computed(() => this.typed().trim() === this.word() && !this.inFlight());

  protected readonly doneText = computed(() => {
    const r = this.result();
    return r?.kind === 'done' ? r.text : '';
  });
  protected readonly doneDetail = computed(() => {
    const r = this.result();
    return r?.kind === 'done' ? r.detail : null;
  });
  protected readonly doneDanger = computed(() => {
    const r = this.result();
    return r?.kind === 'done' && r.danger;
  });
  protected readonly rejectedText = computed(() => {
    const r = this.result();
    return r?.kind === 'rejected' ? r.message : '';
  });
  protected readonly unknownText = computed(() =>
    this.mode() === 'kill' ? 'Kill status unknown — risk unavailable. Retry.' : 'Resume status unknown — risk unavailable. Retry.',
  );

  constructor() {
    afterNextRender(() => {
      const dialog = this.dialog().nativeElement;
      dialog.showModal();
      dialog.querySelector<HTMLInputElement>('[name=confirmation]')?.focus();
    });
  }

  /** Esc cancels, but not while a request is out: the answer must stay visible. */
  protected onEsc(event: Event): void {
    event.preventDefault();
    if (!this.inFlight()) {
      this.done.emit();
    }
  }

  protected async send(): Promise<void> {
    if (this.inFlight() || (this.result() === null && !this.canConfirm()) || this.result()?.kind === 'done') {
      return;
    }
    this.inFlight.set(true);
    const mode = this.mode();
    const reason = this.reason().trim() || undefined;
    try {
      const answer = await (mode === 'kill' ? this.api.kill(reason) : this.api.resume(reason));
      this.live.setHalted(answer.halted);
      this.result.set(this.describe(mode, answer));
    } catch (err) {
      const failure = classifyWriteError(err);
      this.result.set(failure.kind === 'rejected' ? { kind: 'rejected', message: failure.message } : { kind: 'unknown' });
    } finally {
      this.inFlight.set(false);
    }
  }

  /**
   * The dialog closed by some route other than our buttons. Idle: tell the parent so it resets. In flight: the answer
   * must not be lost, so the dialog is simply reopened (simpler and safer than keeping a hidden request alive).
   */
  protected onNativeClose(): void {
    if (!this.inFlight()) {
      this.done.emit();
      return;
    }
    const dialog = this.dialog().nativeElement;
    if (!dialog.open) {
      dialog.showModal();
    }
  }

  /** The text follows what risk answered, never what was asked. */
  private describe(mode: Mode, answer: RiskActionResult): Result {
    if (mode === 'resume') {
      return answer.halted
        ? { kind: 'done', text: 'Still halted — resume did not take effect.', detail: answer.detail, danger: true }
        : { kind: 'done', text: 'Trading resumed.', detail: null, danger: false };
    }
    if (!answer.halted) {
      return { kind: 'done', text: 'Not halted — a later resume won. Press Kill again if needed.', detail: answer.detail, danger: true };
    }
    return answer.flattened === true
      ? { kind: 'done', text: 'Trading halted. Positions flattened.', detail: null, danger: false }
      : { kind: 'done', text: 'Trading halted. Flatten NOT confirmed — check positions.', detail: answer.detail, danger: true };
  }
}
