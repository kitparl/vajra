import { ChangeDetectionStrategy, Component, DestroyRef, Signal, Type, ViewContainerRef, WritableSignal, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { AlertsPanelComponent } from '../alerts/alerts-panel.component';
import { AlertsService } from '../alerts/alerts.service';
import { ChartComponent } from '../chart/chart.component';
import { LiveService } from '../data/live.service';
import { OrdersComponent } from '../orders/orders.component';
import { PositionsComponent } from '../positions/positions.component';
import { TicketComponent } from '../ticket/ticket.component';
import { WatchlistComponent } from '../watchlist/watchlist.component';
import { TopBarComponent } from './top-bar.component';

const PANELS = ['Watchlist', 'Chart', 'Ticket', 'Orders', 'Positions', 'Risk', 'Alerts', 'Shadow', 'Trials'] as const;
type Panel = (typeof PANELS)[number];

@Component({
  selector: 'app-shell',
  imports: [TopBarComponent, WatchlistComponent, ChartComponent, TicketComponent, OrdersComponent, PositionsComponent, AlertsPanelComponent],
  providers: [AlertsService],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <app-top-bar (openAlerts)="active.set('Alerts')" />
    <nav class="tabs" aria-label="Panels">
      @for (p of panels; track p) {
        <button type="button" [attr.aria-pressed]="active() === p" (click)="active.set(p)">{{ p }}</button>
      }
    </nav>
    <main class="grid">
      @for (p of panels; track p) {
        <section [class]="'panel ' + p.toLowerCase()" [class.active]="active() === p" [attr.aria-label]="p">
          <h2>{{ p }}</h2>
          @switch (p) {
            @case ('Watchlist') { <app-watchlist /> }
            @case ('Chart') { <app-chart /> }
            @case ('Ticket') { <app-ticket /> }
            @case ('Orders') { <app-orders /> }
            @case ('Positions') { <app-positions /> }
            @case ('Risk') {
              <ng-container #riskHost /> @if (!riskLoaded()) { <p class="muted">Loading risk…</p> }
            }
            @case ('Alerts') { <app-alerts-panel /> }
            @case ('Shadow') {
              <ng-container #shadowHost /> @if (!shadowLoaded()) { <p class="muted">Loading shadow…</p> }
            }
            @case ('Trials') {
              <ng-container #trialsHost /> @if (!trialsLoaded()) { <p class="muted">Loading trials…</p> }
            }
            @default { <p class="muted">Coming soon</p> }
          }
        </section>
      }
    </main>
  `,
  styles: `
    :host { display: flex; flex-direction: column; min-height: 100dvh; }
    .tabs { display: flex; overflow-x: auto; border-bottom: 1px solid var(--border); background: var(--surface); }
    .tabs button { flex: 1 0 auto; padding: var(--space-3); background: none; border: 0;
      border-bottom: 2px solid transparent; cursor: pointer; }
    .tabs button[aria-pressed='true'] { border-bottom-color: var(--accent); font-weight: 700; }
    .grid { flex: 1; padding: var(--space-3); }
    .panel { display: none; min-width: 0; overflow: auto; background: var(--surface); border: 1px solid var(--border);
      border-radius: var(--radius); padding: var(--space-3); }
    .panel.active { display: block; }
    h2 { margin: 0 0 var(--space-2); font-size: 14px; }
    .muted { margin: 0; color: var(--text-muted); }
    @media (min-width: 1024px) {
      .tabs { display: none; }
      .grid { display: grid; gap: var(--space-3); grid-template-columns: 260px 1fr 360px;
        grid-template-rows: auto 1fr 1fr auto auto auto auto;
        grid-template-areas: 'watch chart ticket' 'watch chart orders' 'watch chart positions' 'risk risk risk' 'alerts alerts alerts' 'shadow shadow shadow' 'trials trials trials'; }
      .panel { display: block; }
      .watchlist { grid-area: watch; }
      .chart { grid-area: chart; }
      .ticket { grid-area: ticket; }
      .orders { grid-area: orders; }
      .positions { grid-area: positions; }
      .risk { grid-area: risk; }
      .alerts { grid-area: alerts; }
      .shadow { grid-area: shadow; }
      .trials { grid-area: trials; }
    }
  `,
})
export class ShellComponent {
  protected readonly panels = PANELS;
  protected readonly active = signal<Panel>('Watchlist');
  /** Risk, Shadow and Trials are lazy chunks to keep the initial bundle under budget. */
  protected readonly riskLoaded = signal(false);
  protected readonly shadowLoaded = signal(false);
  protected readonly trialsLoaded = signal(false);
  private readonly riskHost = viewChild('riskHost', { read: ViewContainerRef });
  private readonly shadowHost = viewChild('shadowHost', { read: ViewContainerRef });
  private readonly trialsHost = viewChild('trialsHost', { read: ViewContainerRef });

  constructor() {
    const alerts = inject(AlertsService);
    // On a phone the Alerts tab is the panel being opened; on desktop the panel is clicked or the bell used instead.
    effect(() => {
      if (this.active() === 'Alerts') {
        alerts.markSeen();
      }
    });
    this.mountLazy(import('../risk/risk-panel.component').then((m) => m.RiskPanelComponent), this.riskHost, this.riskLoaded);
    this.mountLazy(import('../shadow/shadow-panel.component').then((m) => m.ShadowPanelComponent), this.shadowHost, this.shadowLoaded);
    this.mountLazy(import('../trials/trials-panel.component').then((m) => m.TrialsPanelComponent), this.trialsHost, this.trialsLoaded);
    const live = inject(LiveService);
    live.connect();
    inject(DestroyRef).onDestroy(() => live.disconnect());
  }

  /** Creates the panel in its host once both the chunk and the host are there. */
  private mountLazy(chunk: Promise<Type<unknown>>, host: Signal<ViewContainerRef | undefined>, loaded: WritableSignal<boolean>): void {
    const type = signal<Type<unknown> | null>(null);
    void chunk.then((t) => type.set(t));
    effect(() => {
      const panel = type();
      const container = host();
      if (panel && container && !untracked(loaded)) {
        container.createComponent(panel);
        loaded.set(true);
      }
    });
  }
}
