import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { formatPnl } from '../data/format-number';
import { MONTHS } from '../data/format-time';
import { ComparisonVerdict, ModelState, MomentumDecision } from '../data/models';
import { TrialsService } from './trials.service';

const SHOWN_MISSING_DAYS = 5;
const VERDICTS: Record<ComparisonVerdict, string> = {
  not_enough_data: 'Not enough data yet',
  no_clear_difference: 'No clear difference',
  challenger_better: 'Challenger is better',
  champion_better: 'Champion is better',
};

/** `2026-12-24` as `24 Dec`. A trial day is a UTC date, so it is never moved to another time zone. */
function formatDay(date: string): string {
  const [, month, day] = date.split('-');
  return `${day} ${MONTHS[Number(month) - 1]}`;
}

function withSign(text: string): string {
  return Number(text) > 0 ? `+${text}` : text;
}

function formatChange(d: MomentumDecision): string {
  const change = d.close === null || d.close_28d_ago === null ? NaN : (Number(d.close) / Number(d.close_28d_ago) - 1) * 100;
  return Number.isFinite(change) ? `${withSign(change.toFixed(1))}%` : '—';
}

function describeDecision(d: MomentumDecision): string {
  const detail = d.reason ?? (d.action !== 'NONE' ? null : d.owned ? 'holding long' : 'out of the market');
  return detail === null ? d.action : `${d.action} (${detail})`;
}

function missingText(days: readonly string[]): string {
  const newest = days.slice(-SHOWN_MISSING_DAYS).map(formatDay).join(', ');
  return days.length > SHOWN_MISSING_DAYS ? `No decision for ${days.length} days, newest: ${newest}` : `No decision for ${newest}`;
}

/**
 * How far the two trials are: momentum's daily paper decisions, and the champion shadow model against the challenger.
 * Read-only. Verdicts are spelled out, never colour alone.
 */
@Component({
  selector: 'app-trials-panel',
  changeDetection: ChangeDetectionStrategy.OnPush,
  providers: [TrialsService],
  template: `
    <section aria-label="Momentum trial">
      @if (trials.momentumUnavailable()) {
        <p class="muted" role="alert">Momentum trial unavailable</p>
      } @else if (trials.momentum(); as m) {
        @if (!m.enabled) {
          <p class="muted">Momentum trial off</p>
        } @else {
          <p class="head"><strong>MOMENTUM</strong> {{ m.symbol }} · PAPER</p>
          <p class="muted">
            {{ day(m.trial.start) }} {{ m.trial.start.slice(0, 4) }} to {{ day(m.trial.end) }} {{ m.trial.end.slice(0, 4) }}
            · {{ m.trial.days_done }} of {{ m.trial.days }} days
          </p>
          @if (!m.running) {
            <p role="alert"><strong>Momentum trial not running:</strong> {{ m.reason }}</p>
          }
          @if (m.missing_days.length) {
            <p role="alert"><strong>{{ missing(m.missing_days) }}</strong></p>
          }
          @if (trials.decisions()[0]; as latest) {
            <p class="head">{{ day(latest.day) }}: <strong>{{ describe(latest) }}</strong></p>
            <div class="scroll" role="region" aria-label="Momentum decisions" tabindex="0">
              <table>
                <thead>
                  <tr>
                    <th scope="col">day (UTC)</th><th scope="col">close</th><th scope="col">28 days ago</th>
                    <th scope="col">change</th><th scope="col">decision</th><th scope="col">reason</th>
                  </tr>
                </thead>
                <tbody>
                  @for (d of trials.decisions(); track d.day) {
                    <tr>
                      <td>{{ day(d.day) }}</td>
                      <td>{{ money(d.close) }}</td>
                      <td>{{ money(d.close_28d_ago) }}</td>
                      <td>{{ change(d) }}</td>
                      <td class="verdict">{{ d.action }}</td>
                      <td>{{ d.reason ?? '—' }}</td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="muted">No decision yet</p>
          }
          <p class="muted">Paper P&amp;L is not evidence of profit.</p>
        }
      }
    </section>
    <section aria-label="Champion vs challenger">
      @if (trials.comparisonUnavailable()) {
        <p class="muted" role="alert">Comparison unavailable</p>
      } @else if (trials.comparison(); as c) {
        @if (!c.champion.loaded) {
          <p class="muted">{{ notLoaded('Champion', c.champion) }}</p>
        } @else if (!c.challenger.loaded) {
          <p class="muted">{{ notLoaded('Challenger', c.challenger) }}</p>
        } @else {
          <p class="head"><strong>CHAMPION v{{ c.champion.version }} vs CHALLENGER v{{ c.challenger.version }}</strong> · {{ verdicts[c.verdict] }}</p>
          <p class="muted">
            days {{ c.days }} (needs {{ c.needed.days }}) · disagreements {{ c.disagreements }} (needs {{ c.needed.disagreements }})
          </p>
          <div class="scroll" role="region" aria-label="Net P&amp;L of both models" tabindex="0">
            <table>
              <thead>
                <tr>
                  <th scope="col"></th><th scope="col">champion v{{ c.champion.version }}</th>
                  <th scope="col">challenger v{{ c.challenger.version }}</th><th scope="col">difference</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <th scope="row">net P&amp;L</th>
                  <td>{{ money(c.champion_net) }}</td>
                  <td>{{ money(c.challenger_net) }}</td>
                  <td class="verdict">{{ signed(money(c.difference)) }}</td>
                </tr>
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
    th, td { padding: var(--space-1) var(--space-2); text-align: left; white-space: nowrap; }
    thead th { color: var(--text-muted); font-weight: 600; border-bottom: 1px solid var(--border); }
    td.verdict, tbody th { font-weight: 700; }
    .head { margin: 0 0 var(--space-2); }
    section + section { margin-top: var(--space-3); }
    .muted { margin: var(--space-2) 0; color: var(--text-muted); }
  `,
})
export class TrialsPanelComponent {
  protected readonly trials = inject(TrialsService);
  protected readonly verdicts = VERDICTS;
  protected readonly day = formatDay;
  protected readonly money = formatPnl;
  protected readonly change = formatChange;
  protected readonly describe = describeDecision;
  protected readonly missing = missingText;
  protected readonly signed = withSign;

  /** No reason means the model is switched off, not that loading it failed. */
  protected notLoaded(role: string, model: ModelState): string {
    return model.reason === null ? `${role} off` : `${role} not loaded: ${model.reason}`;
  }
}
