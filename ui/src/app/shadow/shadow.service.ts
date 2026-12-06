import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { ApiService } from '../data/api.service';
import { ShadowDecision, ShadowSummary } from '../data/models';

const POLL_MS = 60_000;
const DECISION_LIMIT = 20;

/** Shadow summary and newest decisions for the Shadow panel; polls while the panel lives. Provided by the panel. */
@Injectable()
export class ShadowService {
  private readonly api = inject(ApiService);

  readonly summary = signal<ShadowSummary | null>(null);
  readonly decisions = signal<readonly ShadowDecision[]>([]);
  readonly unavailable = signal(false);
  /** ISO time of the last successful load; shown when a later refresh fails and the data on screen is stale. */
  readonly loadedAt = signal<string | null>(null);

  constructor() {
    const timer = setInterval(() => void this.refresh(), POLL_MS);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
    void this.refresh();
  }

  async refresh(): Promise<void> {
    try {
      const [summary, decisions] = await Promise.all([this.api.shadowSummary(), this.api.shadowDecisions(DECISION_LIMIT)]);
      this.summary.set(summary);
      this.decisions.set(decisions);
      this.loadedAt.set(new Date().toISOString());
      this.unavailable.set(false);
    } catch {
      this.unavailable.set(true);
    }
  }
}
