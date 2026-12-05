import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ModeDisplay, TradingModeService, venueForDisplay } from '../core/trading-mode.service';
import { ApiService } from '../data/api.service';
import { LiveService } from '../data/live.service';
import { PlaceOrderBody, PlaceOrderResult } from '../data/models';
import { SelectionService } from '../data/selection.service';
import { classifyWriteError } from '../data/write-error';
import { TicketInput, summarize, toBody, validateTicket } from './ticket-form';

const UNKNOWN_TEXT = 'Status unknown — core unavailable. Retry is safe (same order, no duplicate). Check orders before placing a new one.';
const CHECK_ORDERS_TEXT = 'Check orders before placing again.';

/**
 * One confirmation: the exact body, the key that Confirm and Retry send, and the mode it was opened under.
 * Dropped on Back, on Discard, after a definitive answer, and when the live mode becomes a different known mode
 * (deferred until an in-flight request ends). An UNKNOWN mode keeps it and only blocks sending.
 */
interface Pending {
  key: string;
  body: PlaceOrderBody;
  openedMode: ModeDisplay;
}

type Outcome = { kind: 'placed'; result: PlaceOrderResult; expectedVenue: string | undefined } | { kind: 'rejected'; message: string } | { kind: 'unknown' };

@Component({
  selector: 'app-ticket',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (halted()) {
      <p class="banner" role="alert" data-test="halted-banner">Trading halted — orders are blocked</p>
    }
    <form (submit)="$event.preventDefault(); review()" novalidate>
     <fieldset [disabled]="pending() !== null">
      <p class="symbol">Symbol <strong>{{ symbol() || '—' }}</strong></p>
      <label>Side
        <select name="side" [value]="side()" (change)="side.set($any($event.target).value); edited()">
          <option value="BUY">BUY</option>
          <option value="SELL">SELL</option>
        </select>
      </label>
      <label>Type
        <select name="type" [value]="type()" (change)="type.set($any($event.target).value); edited()">
          <option value="MARKET">MARKET</option>
          <option value="LIMIT">LIMIT</option>
        </select>
      </label>
      <label>Size
        <input name="size" inputmode="numeric" autocomplete="off" [value]="size()" (input)="size.set($any($event.target).value); edited()" />
      </label>
      @if (type() === 'LIMIT') {
        <label>Limit price
          <input name="limitPrice" inputmode="decimal" autocomplete="off" [value]="limitPrice()"
            (input)="limitPrice.set($any($event.target).value); edited()" />
        </label>
      }
      <label class="check">
        <input type="checkbox" name="reduceOnly" [checked]="reduceOnly()" (change)="reduceOnly.set($any($event.target).checked); edited()" />
        Reduce-only
      </label>
      @if (errors().length > 0) {
        <ul class="errors" role="alert">
          @for (e of errors(); track e) {
            <li>{{ e }}</li>
          }
        </ul>
      }
      @if (!pending()) {
        <button type="submit" data-test="review" [disabled]="halted()">Review order</button>
      }
     </fieldset>
    </form>
    @if (pending(); as p) {
      <div class="confirm">
        <p data-test="summary" class="summary">{{ summary() }}</p>
        @if (outcome()?.kind !== 'unknown') {
          <button type="button" data-test="confirm" [disabled]="!canSend()" (click)="send()">Confirm</button>
        }
        @if (outcome()?.kind !== 'unknown') {
          <button type="button" data-test="back" [disabled]="inFlight()" (click)="back()">Back</button>
        }
        @if (modeFlipped()) {
          <p class="warn">Mode changed — waiting for the current request</p>
        } @else if (!modeUnchanged()) {
          <p class="warn">Trading mode unavailable: orders are blocked.</p>
        }
        @if (selectionMoved()) {
          <p class="warn">Watchlist selection changed — press Back to use {{ selection() }}.</p>
        }
      </div>
    }
    <div class="result" aria-live="polite">
      @if (notice(); as n) {
        <p class="bad">{{ n }}</p>
      }
      @if (checkOrders()) {
        <p class="bad">{{ checkOrdersText }}</p>
      }
      @switch (outcome()?.kind) {
        @case ('placed') {
          <p>
            {{ placedText() }}
          </p>
          @if (venueWarning(); as w) {
            <p class="bad" data-test="venue-warning">{{ w }}</p>
          }
        }
        @case ('rejected') {
          <p class="bad">{{ rejectedText() }}</p>
        }
        @case ('unknown') {
          <p class="bad">{{ unknownText }}</p>
          <button type="button" data-test="retry" [disabled]="!canSend()" (click)="send()">Retry</button>
          <button type="button" data-test="discard" [disabled]="inFlight()" (click)="discard()">Discard — I checked orders</button>
        }
      }
    </div>
  `,
  styles: `
    form, fieldset { display: grid; gap: var(--space-2); }
    fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
    label { display: grid; gap: var(--space-1); font-size: 13px; color: var(--text-muted); }
    label.check { display: flex; align-items: center; gap: var(--space-2); }
    select, input:not([type='checkbox']) { padding: var(--space-2); font: inherit; min-height: 40px; background: var(--surface-2);
      color: var(--text); border: 1px solid var(--border); border-radius: var(--radius); }
    button { padding: var(--space-2) var(--space-3); min-height: 40px; background: var(--accent); color: var(--accent-contrast, #fff);
      border: 0; border-radius: var(--radius); cursor: pointer; }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .banner { margin: 0 0 var(--space-2); padding: var(--space-2); font-weight: 700; color: var(--danger-contrast);
      background: var(--danger); border-radius: var(--radius); }
    .symbol { margin: 0; }
    .errors, .bad, .warn { color: var(--danger); margin: 0; padding-left: var(--space-3); }
    .errors { list-style: disc; }
    .bad, .warn { padding-left: 0; font-weight: 600; }
    .confirm { margin-top: var(--space-3); display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center;
      padding: var(--space-3); border: 2px solid var(--accent); border-radius: var(--radius); }
    .summary { flex-basis: 100%; margin: 0; font-family: var(--font-mono); font-weight: 700; }
    .result p { margin: var(--space-2) 0 0; }
  `,
})
export class TicketComponent {
  private readonly api = inject(ApiService);
  private readonly mode = inject(TradingModeService).display;
  private readonly live = inject(LiveService);
  protected readonly selection = inject(SelectionService).selectedSymbol;

  protected readonly side = signal<'BUY' | 'SELL'>('BUY');
  protected readonly type = signal<'MARKET' | 'LIMIT'>('MARKET');
  protected readonly size = signal('1');
  protected readonly limitPrice = signal('');
  protected readonly reduceOnly = signal(false);

  protected readonly errors = signal<string[]>([]);
  protected readonly pending = signal<Pending | null>(null);
  protected readonly inFlight = signal(false);
  protected readonly outcome = signal<Outcome | null>(null);
  protected readonly unknownText = UNKNOWN_TEXT;
  /** Orders go out only when core confirmed a known mode; UNKNOWN and "not yet known" both block. */
  protected readonly notice = signal('');
  protected readonly checkOrders = signal(false);
  protected readonly checkOrdersText = CHECK_ORDERS_TEXT;
  /** The symbol is locked to the pending order while a confirmation is open. */
  protected readonly symbol = computed(() => this.pending()?.body.symbol ?? this.selection());
  protected readonly selectionMoved = computed(() => this.pending() !== null && this.selection() !== this.pending()?.body.symbol);
  protected readonly summary = computed(() => {
    const p = this.pending();
    return p === null ? '' : summarize(p.body, this.mode().label);
  });
  /** A different known mode than the one the confirmation opened under (only visible while a request is in flight). */
  protected readonly modeFlipped = computed(() => {
    const p = this.pending();
    return p !== null && isKnown(this.mode()) && !sameMode(this.mode(), p.openedMode);
  });
  /** True while the live mode is a known one and is the mode the confirmation was opened under. */
  protected readonly modeUnchanged = computed(() => {
    const p = this.pending();
    return p !== null && isKnown(this.mode()) && sameMode(this.mode(), p.openedMode);
  });
  protected readonly halted = this.live.halted;
  protected readonly canSend = computed(
    () => this.pending() !== null && !this.inFlight() && this.modeUnchanged() && this.live.status() === 'live' && !this.halted(),
  );

  protected readonly placedText = computed(() => {
    const o = this.outcome();
    if (o?.kind !== 'placed') {
      return '';
    }
    const { order } = o.result;
    return [order.state, order.reason, order.venue, o.result.status === 200 ? '(already placed)' : null].filter(Boolean).join(' · ');
  });
  /** The venue core used must be the one the mode shown when the confirmation opened stands for. */
  protected readonly venueWarning = computed(() => {
    const o = this.outcome();
    if (o?.kind !== 'placed' || o.expectedVenue === undefined || o.result.order.venue === o.expectedVenue) {
      return '';
    }
    return `Warning: order went to ${o.result.order.venue}, not ${o.expectedVenue}.`;
  });
  protected readonly rejectedText = computed(() => {
    const o = this.outcome();
    return o?.kind === 'rejected' ? o.message : '';
  });

  constructor() {
    // A different known mode means the summary no longer describes what would happen: drop the confirmation and its key.
    // An UNKNOWN mode only blocks the buttons. Wait for an in-flight request, so its key survives for Retry.
    effect(() => {
      const mode = this.mode();
      const p = this.pending();
      if (p !== null && !this.inFlight() && isKnown(mode) && !sameMode(mode, p.openedMode)) {
        untracked(() => this.closeForModeChange(p.openedMode, mode));
      }
    });
  }

  protected edited(): void {
    this.errors.set([]);
  }

  protected review(): void {
    if (this.halted()) {
      return;
    }
    const input = this.input();
    const errors = validateTicket(input);
    this.errors.set(errors);
    this.outcome.set(null);
    this.notice.set('');
    if (errors.length === 0) {
      this.pending.set({ key: crypto.randomUUID(), body: toBody(input), openedMode: this.mode() });
    }
  }

  protected back(): void {
    this.pending.set(null);
    this.outcome.set(null);
    this.notice.set('');
  }

  /** Drops the unknown-status order and its key; the check-orders line stays until the next definitive result. */
  protected discard(): void {
    this.checkOrders.set(true);
    this.pending.set(null);
    this.outcome.set(null);
    this.notice.set('');
  }

  protected async send(): Promise<void> {
    const p = this.pending();
    if (p === null || !this.canSend()) {
      return;
    }
    this.inFlight.set(true);
    try {
      const result = await this.api.placeOrder(p.key, p.body);
      this.outcome.set({ kind: 'placed', result, expectedVenue: venueForDisplay(p.openedMode) });
      this.checkOrders.set(false);
      this.pending.set(null);
    } catch (err) {
      const failure = classifyWriteError(err);
      if (failure.kind === 'rejected') {
        this.outcome.set({ kind: 'rejected', message: failure.message });
        this.checkOrders.set(false);
        this.pending.set(null);
      } else {
        // 503, 5xx, network error or our own timeout: the order may or may not exist. Keep the key for Retry.
        this.outcome.set({ kind: 'unknown' });
      }
    } finally {
      this.inFlight.set(false);
    }
  }

  private closeForModeChange(from: ModeDisplay, to: ModeDisplay): void {
    this.checkOrders.set(this.checkOrders() || this.outcome()?.kind === 'unknown');
    this.notice.set(`Mode changed (${from.label} → ${to.label}). Order not sent — review it again.`);
    this.outcome.set(null);
    this.pending.set(null);
  }

  private input(): TicketInput {
    return {
      symbol: this.symbol(),
      side: this.side(),
      type: this.type(),
      size: this.size(),
      limitPrice: this.limitPrice(),
      reduceOnly: this.reduceOnly(),
    };
  }
}

const isKnown = (m: ModeDisplay): boolean => m.kind === 'paper' || m.kind === 'testnet';
const sameMode = (a: ModeDisplay, b: ModeDisplay): boolean => a.kind === b.kind && a.label === b.label;
