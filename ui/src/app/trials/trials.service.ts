import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { ModelsApi } from '../data/models-api.service';
import { ModelComparison, MomentumDecision, MomentumSummary } from '../data/models';

const POLL_MS = 60_000;

/** Data of the Trials panel; polls while the panel lives. The two trials load independently: one failing never hides the other. */
@Injectable()
export class TrialsService {
  private readonly api = inject(ModelsApi);

  readonly momentum = signal<MomentumSummary | null>(null);
  readonly decisions = signal<readonly MomentumDecision[]>([]);
  readonly momentumUnavailable = signal(false);

  readonly comparison = signal<ModelComparison | null>(null);
  readonly comparisonUnavailable = signal(false);

  constructor() {
    const timer = setInterval(() => void this.refresh(), POLL_MS);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
    void this.refresh();
  }

  async refresh(): Promise<void> {
    await Promise.all([this.loadMomentum(), this.loadComparison()]);
  }

  private async loadMomentum(): Promise<void> {
    try {
      const summary = await this.api.momentumSummary();
      this.decisions.set(await this.api.momentumDecisions(summary.symbol));
      this.momentum.set(summary);
      this.momentumUnavailable.set(false);
    } catch {
      this.momentumUnavailable.set(true);
    }
  }

  private async loadComparison(): Promise<void> {
    try {
      this.comparison.set(await this.api.shadowComparison());
      this.comparisonUnavailable.set(false);
    } catch {
      this.comparisonUnavailable.set(true);
    }
  }
}
