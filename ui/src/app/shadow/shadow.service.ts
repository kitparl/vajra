import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { ModelsApi } from '../data/models-api.service';
import { DriftReport, PaperDecision, PaperSummary, ShadowDecision, ShadowSummary } from '../data/models';

const POLL_MS = 60_000;
const DECISION_LIMIT = 20;

/**
 * Shadow, drift and paper-filter data for the Shadow panel; polls while the panel lives. Provided by the panel.
 * The three sources load independently: one failing (for example an older signal-service without paper routes)
 * never hides the others.
 */
@Injectable()
export class ShadowService {
  private readonly api = inject(ModelsApi);

  readonly summary = signal<ShadowSummary | null>(null);
  readonly decisions = signal<readonly ShadowDecision[]>([]);
  readonly unavailable = signal(false);
  /** ISO time of the last successful shadow load; shown when a later refresh fails and the data on screen is stale. */
  readonly loadedAt = signal<string | null>(null);

  readonly drift = signal<DriftReport | null>(null);
  readonly driftUnavailable = signal(false);

  readonly paper = signal<PaperSummary | null>(null);
  readonly paperDecisions = signal<readonly PaperDecision[]>([]);
  readonly paperUnavailable = signal(false);

  constructor() {
    const timer = setInterval(() => void this.refresh(), POLL_MS);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
    void this.refresh();
  }

  async refresh(): Promise<void> {
    await Promise.all([this.loadShadow(), this.loadDrift(), this.loadPaper()]);
  }

  private async loadShadow(): Promise<void> {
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

  private async loadDrift(): Promise<void> {
    try {
      this.drift.set(await this.api.shadowDrift());
      this.driftUnavailable.set(false);
    } catch {
      this.driftUnavailable.set(true);
    }
  }

  private async loadPaper(): Promise<void> {
    try {
      const [paper, decisions] = await Promise.all([this.api.paperSummary(), this.api.paperDecisions(DECISION_LIMIT)]);
      this.paper.set(paper);
      this.paperDecisions.set(decisions);
      this.paperUnavailable.set(false);
    } catch {
      this.paperUnavailable.set(true);
    }
  }
}
