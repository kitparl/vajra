import { ChangeDetectionStrategy, Component, DestroyRef, Type, ViewContainerRef, effect, inject, signal, untracked, viewChild } from '@angular/core';
import { AlertsPanelComponent } from '../alerts/alerts-panel.component';
import { AlertsService } from '../alerts/alerts.service';
import { ChartComponent } from '../chart/chart.component';
import { LiveService } from '../data/live.service';
import { OrdersComponent } from '../orders/orders.component';
import { PositionsComponent } from '../positions/positions.component';
import { RiskPanelComponent } from '../risk/risk-panel.component';
import { TicketComponent } from '../ticket/ticket.component';
import { WatchlistComponent } from '../watchlist/watchlist.component';
import { TopBarComponent } from './top-bar.component';

const PANELS = ['Watchlist', 'Chart', 'Ticket', 'Orders', 'Positions', 'Risk', 'Alerts', 'Shadow'] as const;
type Panel = (typeof PANELS)[number];

@Component({
  selector: 'app-shell',
  imports: [TopBarComponent, WatchlistComponent, ChartComponent, TicketComponent, OrdersComponent, PositionsComponent, RiskPanelComponent, AlertsPanelComponent],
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
            @case ('Risk') { <app-risk-panel /> }
            @case ('Alerts') { <app-alerts-panel /> }
            @case ('Shadow') {
              <ng-container #shadowHost /> @if (!shadowLoaded()) { <p class="muted">Loading shadow…</p> }
            }
            @default { <p class="muted">Coming soon</p> }
          }
        </section>
      }
    </main>
  `,
  styles: `
    :host { display: flex; flex-direction: column; min-height: 100dvh; }
    .tabs { display: flex; border-bottom: 1px solid var(--border); background: var(--surface); }
    .tabs button { flex: 1; padding: var(--space-3); background: none; border: 0;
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
        grid-template-rows: auto 1fr 1fr auto auto auto;
        grid-template-areas: 'watch chart ticket' 'watch chart orders' 'watch chart positions' 'risk risk risk' 'alerts alerts alerts' 'shadow shadow shadow'; }
      .panel { display: block; }
      .watchlist { grid-area: watch; }
      .chart { grid-area: chart; }
      .ticket { grid-area: ticket; }
      .orders { grid-area: orders; }
      .positions { grid-area: positions; }
      .risk { grid-area: risk; }
      .alerts { grid-area: alerts; }
      .shadow { grid-area: shadow; }
    }
  `,
})
export class ShellComponent {
  protected readonly panels = PANELS;
  protected readonly active = signal<Panel>('Watchlist');
  /** Shadow is a lazy chunk to keep the initial bundle under budget; null until it has loaded. */
  protected readonly shadowLoaded = signal(false);
  private readonly shadowType = signal<Type<unknown> | null>(null);
  private readonly shadowHost = viewChild('shadowHost', { read: ViewContainerRef });

  constructor() {
    const alerts = inject(AlertsService);
    // On a phone the Alerts tab is the panel being opened; on desktop the panel is clicked or the bell used instead.
    effect(() => {
      if (this.active() === 'Alerts') {
        alerts.markSeen();
      }
    });
    void import('../shadow/shadow-panel.component').then((m) => this.shadowType.set(m.ShadowPanelComponent));
    effect(() => {
      const type = this.shadowType();
      const host = this.shadowHost();
      if (type && host && !untracked(this.shadowLoaded)) {
        host.createComponent(type);
        this.shadowLoaded.set(true);
      }
    });
    const live = inject(LiveService);
    live.connect();
    inject(DestroyRef).onDestroy(() => live.disconnect());
  }
}
