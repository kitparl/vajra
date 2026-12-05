import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { LiveService } from '../data/live.service';
import { AuthService } from './auth.service';

/** Venue core uses for each session mode; the chart filters fills by it and the ticket checks the order's venue against it. */
export const VENUE_BY_MODE: Readonly<Record<string, string>> = { PAPER: 'PAPER', DELTA_TESTNET: 'DELTA_TESTNET' };
const MODE_BY_KIND: Readonly<Record<string, string>> = { paper: 'PAPER', testnet: 'DELTA_TESTNET' };

/** The venue a known display mode should route to, or undefined for none/unknown. */
export const venueForDisplay = (d: { kind: string }): string | undefined => VENUE_BY_MODE[MODE_BY_KIND[d.kind] ?? ''];

/** The trading mode every screen shows: the session value wins, UNKNOWN while core is down, undefined before any is known. */
@Injectable({ providedIn: 'root' })
export class TradingModeService {
  private readonly auth = inject(AuthService);
  private readonly live = inject(LiveService);

  // The session value is polled from core every 15 s; hello only fills the gap before the first one.
  // After core comes back the cached session may describe a restarted core, so the mode stays UNKNOWN until a reload finishes.
  private readonly sessionFresh = signal(true);
  private recovery = 0;
  private wasAvailable = true;

  readonly raw = computed<string | undefined>(() =>
    this.live.coreAvailable() && this.sessionFresh()
      ? (this.auth.session()?.tradingMode ?? this.live.tradingMode() ?? undefined)
      : 'UNKNOWN',
  );

  constructor() {
    effect(() => {
      const available = this.live.coreAvailable();
      untracked(() => {
        if (available && !this.wasAvailable) {
          const generation = ++this.recovery;
          this.sessionFresh.set(false);
          void this.auth.loadSession().finally(() => {
            if (generation === this.recovery) {
              this.sessionFresh.set(true);
            }
          });
        }
        this.wasAvailable = available;
      });
    });
  }

  readonly display = computed<ModeDisplay>(() => {
    const raw = this.raw();
    if (raw === undefined) {
      return { kind: 'none', label: '—' };
    }
    if (raw === 'PAPER') {
      return { kind: 'paper', label: 'PAPER' };
    }
    if (raw === 'DELTA_TESTNET') {
      return { kind: 'testnet', label: 'TESTNET' };
    }
    return { kind: 'unknown', label: raw };
  });
}

/** What a screen shows for a raw mode: the badge text and a kind for styling and for deciding whether orders are safe to send. */
export interface ModeDisplay {
  kind: 'none' | 'paper' | 'testnet' | 'unknown';
  label: string;
}
