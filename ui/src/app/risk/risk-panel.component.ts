import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, computed, effect, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ApiService, panelError } from '../data/api.service';
import { formatTime } from '../data/format-time';
import { LiveService } from '../data/live.service';
import { DailyLoss, KillSwitchEvent, PanelError, RiskLimit, RiskRejection } from '../data/models';
import { PanelNoticeComponent } from '../data/panel-notice.component';
import { createThrottle } from '../data/throttle';

const REFRESH_MIN_MS = 2000;
const POLL_MS = 30_000;
const REJECTIONS_LIMIT = 50;

/** Read-only risk view: halted state with the latest kill/resume events, the limits in force, and recent vetoes. */
@Component({
  selector: 'app-risk-panel',
  imports: [PanelNoticeComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (error(); as e) {
      <app-panel-notice [error]="e" />
    }
    <p class="state" data-test="state" [class.halted]="halted() === true">{{ stateText() }}</p>
    @if (daily(); as d) {
      <p class="today" data-test="today" [class.warn]="dailyLevel() === 'warn'" [class.danger]="dailyLevel() === 'danger'">
        {{ d.pnl === null ? 'Today: unknown' : 'Today: ' + d.pnl.toFixed(2) + ' of -' + d.limit + ' USD' }}
        <small>Day starts 05:30 IST</small>
      </p>
    }

    <h3>Kill switch events</h3>
    <div class="scroll">
      <table data-test="events">
        <thead>
          <tr><th scope="col">Time</th><th scope="col">Action</th><th scope="col">Reason</th><th scope="col">Flattened</th></tr>
        </thead>
        <tbody>
          @for (ev of events(); track ev.id) {
            <tr>
              <td>{{ time(ev.at) }}</td>
              <td>{{ ev.action }}</td>
              <td class="reason">{{ ev.reason ?? '—' }}</td>
              <td>{{ ev.flattened === null ? '—' : ev.flattened ? 'yes' : 'no' }}</td>
            </tr>
          }
        </tbody>
      </table>
    </div>

    <h3>Limits</h3>
    <div class="scroll">
      <table data-test="limits">
        <thead>
          <tr><th scope="col">Name</th><th scope="col" class="num">Value</th></tr>
        </thead>
        <tbody>
          @for (l of limits(); track l.name) {
            <tr><th scope="row">{{ l.name }}</th><td class="num">{{ l.value }}</td></tr>
          }
        </tbody>
      </table>
    </div>

    <h3>Recent rejections</h3>
    <div class="scroll rejections">
      <table data-test="rejections">
        <thead>
          <tr>
            <th scope="col">Time</th><th scope="col">Symbol</th><th scope="col">Side</th>
            <th scope="col" class="num">Size</th><th scope="col">Type</th><th scope="col">Reason</th>
          </tr>
        </thead>
        <tbody>
          @for (r of rejections(); track r.decisionId) {
            <tr>
              <td>{{ time(r.decidedAt) }}</td>
              <td>{{ r.symbol }}</td>
              <td>{{ r.side }}</td>
              <td class="num">{{ r.size }}</td>
              <td>{{ r.orderType }}</td>
              <td class="reason">{{ r.reason }}</td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styles: `
    .state { margin: 0 0 var(--space-2); font-weight: 700; }
    .state.halted { color: var(--danger); }
    .today { margin: 0 0 var(--space-2); }
    .today.warn { color: var(--amber); }
    .today.danger { color: var(--danger); font-weight: 700; }
    small { color: var(--text-muted); font-weight: 400; }
    h3 { margin: var(--space-3) 0 var(--space-1); font-size: 13px; color: var(--text-muted); }
    .scroll { overflow-x: auto; }
    @media (min-width: 1024px) { .rejections { max-height: 240px; overflow-y: auto; } }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: var(--space-1) var(--space-2); text-align: left; }
    td:first-child, .num { white-space: nowrap; }
    td.reason { min-width: 12ch; overflow-wrap: anywhere; }
    thead th { color: var(--text-muted); font-weight: 600; border-bottom: 1px solid var(--border); }
    tbody th { font-weight: 600; }
    .num { text-align: right; font-family: var(--font-mono); }
  `,
})
export class RiskPanelComponent implements OnInit {
  protected readonly time = formatTime;
  private readonly api = inject(ApiService);
  private readonly live = inject(LiveService);

  /** null until a status call or a live risk state arrives, and again after a status call fails: unknown is never assumed active. */
  protected readonly halted = signal<boolean | null>(null);
  protected readonly stateText = computed(() => {
    const h = this.halted();
    return h === null ? 'Status unknown' : h ? 'HALTED' : 'Trading active';
  });
  /** Null hides the line: not known yet, or an older risk-service that does not send it. */
  protected readonly daily = signal<DailyLoss | null>(null);
  protected readonly dailyLevel = computed(() => {
    const d = this.daily();
    if (d === null || d.pnl === null) {
      return null;
    }
    return d.pnl <= -d.limit ? 'danger' : d.pnl <= -d.limit / 2 ? 'warn' : null;
  });
  protected readonly events = signal<readonly KillSwitchEvent[]>([]);
  protected readonly limits = signal<readonly RiskLimit[]>([]);
  protected readonly rejections = signal<readonly RiskRejection[]>([]);
  protected readonly error = signal<PanelError | null>(null);

  private loadSeq = 0;
  private readonly throttled = createThrottle(() => this.refresh(), REFRESH_MIN_MS, inject(DestroyRef));

  constructor() {
    // A risk answer seen anywhere (the kill dialog, a socket message) is as fresh as our own status call.
    effect(() => {
      const state = this.live.risk();
      if (state !== null) {
        this.halted.set(state.halted);
        // The kill dialog's answer has only the halted flag; keep the last known P&L then.
        if (state.dailyLoss !== undefined) {
          this.daily.set(state.dailyLoss);
        }
      }
    });
    const destroyRef = inject(DestroyRef);
    this.live.messages$.pipe(takeUntilDestroyed()).subscribe((m) => {
      if (m.type === 'risk') {
        this.throttled();
      }
    });
    destroyRef.onDestroy(this.live.onReconnect(() => this.refresh()));
    const timer = setInterval(() => this.refresh(), POLL_MS);
    destroyRef.onDestroy(() => clearInterval(timer));
  }

  ngOnInit(): void {
    this.refresh();
  }

  /** Loads all three endpoints; each shows what it got, and any failure raises the panel notice. */
  refresh(): void {
    void this.load();
  }

  private async load(): Promise<void> {
    const loadId = ++this.loadSeq;
    const [status, limits, rejections] = await Promise.allSettled([
      this.api.riskStatus(),
      this.api.riskLimits(),
      this.api.riskRejections(REJECTIONS_LIMIT),
    ]);
    if (loadId !== this.loadSeq) {
      return;
    }
    if (status.status === 'fulfilled') {
      this.halted.set(status.value.halted);
      this.events.set(status.value.events);
      this.daily.set(status.value.dailyLoss ?? null);
    } else {
      this.halted.set(null);
      this.daily.set(null);
    }
    if (limits.status === 'fulfilled') {
      this.limits.set(limits.value);
    }
    if (rejections.status === 'fulfilled') {
      this.rejections.set(rejections.value);
    }
    const errors = [status, limits, rejections].filter((r): r is PromiseRejectedResult => r.status === 'rejected').map((r) => panelError(r.reason));
    this.error.set(errors.find((e) => e !== 'error') ?? errors[0] ?? null);
  }
}
