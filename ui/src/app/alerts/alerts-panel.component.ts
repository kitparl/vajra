import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { formatTime } from '../data/format-time';
import { PanelNoticeComponent } from '../data/panel-notice.component';
import { AlertsService } from './alerts.service';

/** Operator alerts, newest first. Severity is always spelled out, never colour alone. */
@Component({
  selector: 'app-alerts-panel',
  imports: [PanelNoticeComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (alerts.error(); as e) {
      <app-panel-notice [error]="e" />
    }
    <!-- Focus (click or keyboard) on the list counts as opening it. -->
    <div class="scroll" role="region" aria-label="Alert list" tabindex="0" (focusin)="alerts.markSeen()">
      <table data-test="alerts">
        <thead>
          <tr><th scope="col">Time</th><th scope="col">Severity</th><th scope="col">Source</th><th scope="col">Code</th><th scope="col">Message</th></tr>
        </thead>
        <tbody>
          @for (a of alerts.alerts(); track a.id) {
            <tr [class.critical]="a.severity === 'CRITICAL'">
              <td>{{ time(a.occurredAt) }}</td>
              <td class="sev">{{ a.severity }}</td>
              <td>{{ a.source }}</td>
              <td>{{ a.code }}</td>
              <td class="msg">{{ a.message }}</td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styles: `
    .scroll { overflow-x: auto; }
    @media (min-width: 1024px) { .scroll { max-height: 240px; overflow-y: auto; } }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: var(--space-1) var(--space-2); text-align: left; }
    td:first-child { white-space: nowrap; }
    td.msg { min-width: 12ch; overflow-wrap: anywhere; }
    thead th { color: var(--text-muted); font-weight: 600; border-bottom: 1px solid var(--border); }
    tr.critical { color: var(--danger); font-weight: 700; }
  `,
})
export class AlertsPanelComponent {
  protected readonly alerts = inject(AlertsService);
  protected readonly time = formatTime;
}
