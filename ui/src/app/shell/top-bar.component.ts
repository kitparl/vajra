import { ChangeDetectionStrategy, Component, DestroyRef, computed, inject, output, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Router } from '@angular/router';
import { AlertsService } from '../alerts/alerts.service';
import { AuthService } from '../core/auth.service';
import { ThemeService } from '../core/theme.service';
import { TradingModeService } from '../core/trading-mode.service';
import { ApiService, panelError } from '../data/api.service';
import { PanelError } from '../data/models';
import { LiveService } from '../data/live.service';
import { createThrottle } from '../data/throttle';
import { KillDialogComponent } from '../risk/kill-dialog.component';

const DESKTOP_QUERY = '(min-width: 1024px)';
const POLL_MS = 15_000;
const PNL_MIN_INTERVAL_MS = 2000;

@Component({
  selector: 'app-top-bar',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [KillDialogComponent],
  template: `
    <header class="bar">
      <strong class="brand">Vajra</strong>
      <span class="mode" [class.testnet]="mode().kind === 'testnet'" [class.danger]="mode().kind === 'unknown'">{{ mode().label }}</span>
      <span class="conn" [class.offline]="!auth.reachable()" role="status">
        <span class="dot" aria-hidden="true"></span>{{ auth.reachable() ? 'online' : 'offline' }}
      </span>
      <span class="live">{{ live.status() }}</span>
      @if (live.halted()) {
        <span class="halted" role="status">HALTED</span>
      }
      <span class="spacer"></span>
      <span class="pnl" title="Global P&amp;L">P&amp;L {{ pnlNotice() ? pnlNotice() + ' unavailable' : (netPnl() ?? '—') }}</span>
      @if (live.halted()) {
        <button type="button" class="resume" [disabled]="dialogMode() !== null" (click)="dialogMode.set('resume')">Resume</button>
      }
      <button type="button" class="kill" [disabled]="dialogMode() !== null" (click)="dialogMode.set('kill')">Kill switch</button>
      @if (alerts.unseen() > 0) {
        <button type="button" class="bell" [attr.aria-label]="alerts.unseen() + (alerts.unseen() === 1 ? ' unseen alert' : ' unseen alerts')" (click)="showAlerts()">
          Alerts <span class="count">{{ alerts.unseen() }}</span>
        </button>
      }
      <button type="button" class="theme" (click)="theme.toggle()"
              [attr.aria-label]="'Switch to ' + (theme.theme() === 'dark' ? 'light' : 'dark') + ' theme'">
        {{ theme.theme() === 'dark' ? 'Light' : 'Dark' }}
      </button>
      <button type="button" class="logout" (click)="logout()">Log out</button>
      @if (logoutError()) {
        <span class="err" role="alert">Logout failed (offline)</span>
      }
    </header>
    @if (dialogMode(); as m) {
      <app-kill-dialog [mode]="m" (done)="dialogMode.set(null)" />
    }
  `,
  styles: `
    .bar { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-4);
      background: var(--surface); border-bottom: 1px solid var(--border); flex-wrap: wrap; }
    .spacer { flex: 1; }
    .mode { padding: 2px var(--space-2); border-radius: var(--radius); background: var(--neutral-badge);
      color: var(--text); font-weight: 700; font-size: 12px; letter-spacing: 0.04em; }
    .mode.danger { background: var(--danger); color: var(--danger-contrast); }
    .mode.testnet { background: var(--amber); color: var(--amber-contrast); }
    .conn { display: inline-flex; align-items: center; gap: var(--space-1); color: var(--text-muted); }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
    .conn.offline { color: var(--danger); }
    .conn.offline .dot { background: var(--danger); }
    .live { color: var(--text-muted); font-size: 12px; }
    .halted { padding: 2px var(--space-2); border: 2px solid var(--danger); border-radius: var(--radius);
      color: var(--danger); font-weight: 700; letter-spacing: 0.04em; }
    .pnl { font-family: var(--font-mono); color: var(--text-muted); }
    button { padding: var(--space-1) var(--space-3); background: var(--surface-2); border: 1px solid var(--border);
      border-radius: var(--radius); cursor: pointer; }
    button.kill { background: var(--danger); color: var(--danger-contrast); border-color: var(--danger); font-weight: 700; }
    button.bell .count { margin-left: var(--space-1); padding: 0 var(--space-1); border-radius: var(--radius);
      background: var(--danger); color: var(--danger-contrast); font-weight: 700; }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .err { color: var(--danger); }
  `,
})
export class TopBarComponent {
  protected readonly auth = inject(AuthService);
  protected readonly live = inject(LiveService);
  private readonly api = inject(ApiService);
  protected readonly theme = inject(ThemeService);
  protected readonly alerts = inject(AlertsService);
  private readonly router = inject(Router);
  private readonly tradingMode = inject(TradingModeService);

  readonly openAlerts = output<void>();
  protected readonly logoutError = signal(false);
  /** Open kill/resume dialog; the button is disabled while it is open, so a request is never started twice. */
  protected readonly dialogMode = signal<'kill' | 'resume' | null>(null);
  protected readonly mode = this.tradingMode.display;
  protected readonly netPnl = signal<string | null>(null);
  private polling = false;
  protected readonly pnlError = signal<PanelError | null>(null);
  protected readonly pnlNotice = computed<PanelError | null>(() => this.pnlError() ?? (this.live.coreAvailable() ? null : 'core'));
  private readonly requestPnl = createThrottle(() => void this.fetchPnl(), PNL_MIN_INTERVAL_MS, inject(DestroyRef));

  constructor() {
    const timer = setInterval(() => void this.poll(), POLL_MS);
    const destroyRef = inject(DestroyRef);
    destroyRef.onDestroy(() => clearInterval(timer));
    this.requestPnl();
    destroyRef.onDestroy(this.live.onReconnect(() => this.requestPnl()));
    this.live.messages$.pipe(takeUntilDestroyed()).subscribe((m) => {
      if (m.type === 'position' || m.type === 'quote') {
        this.requestPnl();
      }
    });
  }

  /** Phone: ask the shell to show the tab (it marks seen once shown). Desktop: the panel is always there, so scroll to it and mark seen. */
  protected showAlerts(): void {
    this.openAlerts.emit();
    if (window.matchMedia?.(DESKTOP_QUERY)?.matches) {
      document.querySelector('section[aria-label="Alerts"]')?.scrollIntoView?.({ block: 'nearest' });
      this.alerts.markSeen();
    }
  }

  private async fetchPnl(): Promise<void> {
    try {
      this.netPnl.set((await this.api.pnl()).netPnl);
      this.pnlError.set(null);
    } catch (err) {
      // The last value stays; a 401 is already redirected by ApiService.
      const e = panelError(err);
      this.pnlError.set(e === 'error' ? null : e);
    }
  }

  private async poll(): Promise<void> {
    if (this.polling) {
      return;
    }
    this.polling = true;
    try {
      await this.auth.loadSession();
    } finally {
      this.polling = false;
    }
    if (!this.auth.session()) {
      await this.router.navigateByUrl('/login');
    }
  }

  protected async logout(): Promise<void> {
    this.logoutError.set(false);
    try {
      await this.auth.logout();
    } catch {
      this.logoutError.set(true);
      return;
    }
    await this.router.navigateByUrl('/login');
  }
}
