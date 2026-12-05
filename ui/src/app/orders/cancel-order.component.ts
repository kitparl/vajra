import { ChangeDetectionStrategy, Component, computed, inject, input, output, signal } from '@angular/core';
import { ApiService } from '../data/api.service';
import { classifyWriteError } from '../data/write-error';

const CANCELLABLE: ReadonlySet<string> = new Set(['ACKED', 'PARTIALLY_FILLED', 'CANCEL_REQUESTED']);
const SHORT_ID_LENGTH = 8;
const UNKNOWN_TEXT = 'Status unknown — core unavailable';

/** Cancel button with an inline confirmation. Emits `settled` after every answer so the caller refreshes its row. */
@Component({
  selector: 'app-cancel-order',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (cancellable()) {
      @if (confirming()) {
        <span class="ask">Cancel order {{ shortId() }}?</span>
        <button type="button" data-test="confirm-cancel" [disabled]="busy()" (click)="confirm()">Yes, cancel</button>
        <button type="button" data-test="keep" [disabled]="busy()" (click)="close()">Keep</button>
      } @else {
        <button type="button" data-test="cancel" (click)="confirming.set(true)">Cancel</button>
      }
    }
    <span class="msg" aria-live="polite">{{ message() }}</span>
  `,
  styles: `
    :host { display: inline-flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
    button { padding: var(--space-1) var(--space-2); background: var(--surface-2); border: 1px solid var(--border);
      border-radius: var(--radius); cursor: pointer; }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .msg { color: var(--danger); font-weight: 600; }
    .msg:empty { display: none; }
  `,
})
export class CancelOrderComponent {
  private readonly api = inject(ApiService);

  readonly orderId = input.required<string>();
  readonly state = input.required<string>();
  readonly settled = output<void>();

  protected readonly cancellable = computed(() => CANCELLABLE.has(this.state()));
  protected readonly shortId = computed(() => this.orderId().slice(0, SHORT_ID_LENGTH));
  protected readonly confirming = signal(false);
  protected readonly busy = signal(false);
  protected readonly message = signal('');

  protected close(): void {
    this.confirming.set(false);
    this.message.set('');
  }

  protected async confirm(): Promise<void> {
    if (this.busy()) {
      return;
    }
    this.busy.set(true);
    this.message.set('');
    try {
      await this.api.cancelOrder(this.orderId());
      this.confirming.set(false);
      this.settled.emit();
    } catch (err) {
      const failure = classifyWriteError(err);
      if (failure.kind === 'rejected') {
        this.confirming.set(false);
        this.message.set(failure.message);
        this.settled.emit();
      } else {
        // Unknown outcome: keep the confirmation open; resending is safe because cancel is idempotent at core.
        this.message.set(UNKNOWN_TEXT);
      }
    } finally {
      this.busy.set(false);
    }
  }
}
