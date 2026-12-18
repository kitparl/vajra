import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { ShadowGroup } from '../data/models';
import { ShadowService } from './shadow.service';

const IST = 'Asia/Kolkata';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] as const;
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: IST, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const day = new Intl.DateTimeFormat('en-GB', { timeZone: IST, day: '2-digit', month: 'numeric' });

/** `HH:mm` in IST; unparseable input is returned unchanged. */
export function formatIstTime(iso: string): string {
  const at = new Date(iso);
  return Number.isNaN(at.getTime()) ? iso : clock.format(at);
}

/** `dd MMM HH:mm` in IST. */
export function formatIstDateTime(iso: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) {
    return iso;
  }
  const parts = day.formatToParts(at);
  const d = parts.find((p) => p.type === 'day')!.value;
  const m = MONTHS[Number(parts.find((p) => p.type === 'month')!.value) - 1];
  return `${d} ${m} ${clock.format(at)}`;
}

/** Money strings can be long or in exponent form ("0E-8"), so parse and fix at 2 dp. */
export function formatPnl(value: string | null): string {
  const n = value === null ? NaN : Number(value);
  return Number.isFinite(n) ? n.toFixed(2) : '—';
}

export function formatWinRate(value: string | null): string {
  const n = value === null ? NaN : Number(value);
  return Number.isFinite(n) ? `${(n * 100).toFixed(0)}%` : '—';
}

/**
 * What the shadow model would have done to the SMA entries, versus what those entries earned; whether its live
 * features still look like its training data (drift); and what the deployed paper filter decided.
 * Verdicts and statuses are spelled out, never colour alone.
 */
@Component({
  selector: 'app-shadow-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  providers: [ShadowService],
  template: `
    @if (shadow.unavailable()) {
      <p class="muted" role="alert">
        Shadow unavailable@if (shadow.loadedAt(); as at) { — showing data from {{ time(at) }} IST }
      </p>
    }
    @if (shadow.summary(); as s) {
      @if (!s.enabled) {
        <p class="muted">Shadow off</p>
      } @else if (!s.model.loaded) {
        <p class="muted">Model not loaded: {{ s.model.reason }}</p>
      } @else {
        <p class="head">
          <strong>SHADOW</strong> {{ s.model.name }} v{{ s.model.version }}
          @if (s.since) { <span class="muted">(since {{ dateTime(s.since) }} IST)</span> }
        </p>
        <table data-test="summary">
          <thead><tr><th scope="col"></th><th scope="col">trades</th><th scope="col">net P&amp;L</th><th scope="col">win</th></tr></thead>
          <tbody>
            @for (row of groups(s); track row.label) {
              <tr><th scope="row">{{ row.label }}</th><td>{{ row.g.trades }}</td><td>{{ pnl(row.g.net_pnl) }}</td><td>{{ win(row.g.win_rate) }}</td></tr>
            }
          </tbody>
        </table>
        <p class="muted">open {{ s.counts.open }} · no_features {{ s.counts.no_features }} · errors {{ s.counts.error }}</p>
        <div class="scroll" role="region" aria-label="Shadow decisions" tabindex="0">
          <table data-test="decisions">
            <thead><tr><th scope="col">time (IST)</th><th scope="col">prob</th><th scope="col">verdict</th><th scope="col">status</th><th scope="col">net</th></tr></thead>
            <tbody>
              @for (d of shadow.decisions(); track d.decision_time + d.model_version) {
                <tr>
                  <td>{{ time(d.decision_time) }}</td>
                  <td>{{ d.probability === null ? '—' : d.probability.toFixed(2) }}</td>
                  <td class="verdict">{{ d.would_allow === null ? '—' : d.would_allow ? 'ALLOW' : 'BLOCK' }}</td>
                  <td>{{ d.status }}</td>
                  <td>{{ pnl(d.net_pnl) }}</td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      }
    }
    <section aria-label="Drift">
      @if (shadow.driftUnavailable()) {
        <p class="muted" role="alert">Drift unavailable</p>
      } @else if (shadow.drift(); as d) {
        <p class="head"><strong>DRIFT {{ d.status }}</strong> <span class="muted">{{ d.samples }}/{{ d.window }} samples</span></p>
        @if (d.features.length) {
          <table data-test="drift">
            <thead><tr><th scope="col">feature</th><th scope="col">PSI</th><th scope="col">status</th></tr></thead>
            <tbody>
              @for (f of d.features; track f.name) {
                <tr><td>{{ f.name }}</td><td>{{ f.psi.toFixed(2) }}</td><td class="verdict">{{ f.status }}</td></tr>
              }
            </tbody>
          </table>
        }
      }
    </section>
    <section aria-label="Paper filter">
      @if (shadow.paperUnavailable()) {
        <p class="muted" role="alert">Paper filter unavailable</p>
      } @else if (shadow.paper(); as p) {
        @if (!p.enabled) {
          <p class="muted">Paper filter off</p>
        } @else if (!p.model.loaded) {
          <p class="muted">Paper model not loaded: {{ p.model.reason }}</p>
        } @else {
          <p class="head">
            <strong>PAPER FILTER</strong> {{ p.model.name }} v{{ p.model.version }} · threshold {{ p.model.threshold?.toFixed(2) }}
            · pin {{ p.model.manifest_sha256?.slice(0, 12) }}
          </p>
          <p class="muted">allow {{ p.counts.allow }} · block {{ p.counts.block }} · no_features {{ p.counts.no_features }} · errors {{ p.counts.error }}</p>
          <div class="scroll" role="region" aria-label="Paper decisions" tabindex="0">
            <table data-test="paper-decisions">
              <thead><tr><th scope="col">time (IST)</th><th scope="col">prob</th><th scope="col">verdict</th><th scope="col">reason</th></tr></thead>
              <tbody>
                @for (d of shadow.paperDecisions(); track d.decision_time + d.manifest_sha256) {
                  <tr>
                    <td>{{ time(d.decision_time) }}</td>
                    <td>{{ d.probability === null ? '—' : d.probability.toFixed(2) }}</td>
                    <td class="verdict">{{ d.verdict.toUpperCase() }}</td>
                    <td>{{ d.reason ?? '—' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
      }
    </section>
  `,
  styles: `
    .scroll { overflow-x: auto; }
    @media (min-width: 1024px) { .scroll { max-height: 240px; overflow-y: auto; } }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: var(--space-1) var(--space-2); text-align: left; }
    thead th { color: var(--text-muted); font-weight: 600; border-bottom: 1px solid var(--border); }
    td.verdict, tbody th { font-weight: 700; }
    .head { margin: 0 0 var(--space-2); }
    section { margin-top: var(--space-3); }
    .muted { margin: var(--space-2) 0; color: var(--text-muted); }
  `,
})
export class ShadowPanelComponent {
  protected readonly shadow = inject(ShadowService);
  protected readonly time = formatIstTime;
  protected readonly dateTime = formatIstDateTime;
  protected readonly pnl = formatPnl;
  protected readonly win = formatWinRate;

  protected groups(s: { allowed: ShadowGroup; blocked: ShadowGroup; all: ShadowGroup }): { label: string; g: ShadowGroup }[] {
    return [
      { label: 'would ALLOW', g: s.allowed },
      { label: 'would BLOCK', g: s.blocked },
      { label: 'all', g: s.all },
    ];
  }
}
