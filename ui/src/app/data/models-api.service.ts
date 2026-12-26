import { Injectable, inject } from '@angular/core';
import { ApiService } from './api.service';
import {
  DriftReport,
  ModelComparison,
  MomentumDecision,
  MomentumSummary,
  PaperDecision,
  PaperSummary,
  ShadowDecision,
  ShadowSummary,
} from './models';

/** Reads of the shadow, paper and momentum trials. Only panels that load later use it, so it stays out of the first download. */
@Injectable({ providedIn: 'root' })
export class ModelsApi {
  private readonly api = inject(ApiService);

  shadowSummary(): Promise<ShadowSummary> {
    return this.api.get('/shadow/summary');
  }

  /** Newest first. */
  shadowDecisions(limit = 20): Promise<ShadowDecision[]> {
    return this.api.get(`/shadow/decisions?limit=${limit}`);
  }

  shadowDrift(): Promise<DriftReport> {
    return this.api.get('/shadow/drift');
  }

  shadowComparison(): Promise<ModelComparison> {
    return this.api.get('/shadow/comparison');
  }

  momentumSummary(): Promise<MomentumSummary> {
    return this.api.get('/momentum/summary');
  }

  /** Newest day first. */
  momentumDecisions(symbol: string, limit = 30): Promise<MomentumDecision[]> {
    return this.api.get(`/momentum/decisions?symbol=${encodeURIComponent(symbol)}&limit=${limit}`);
  }

  paperSummary(): Promise<PaperSummary> {
    return this.api.get('/paper/summary');
  }

  /** Newest first, across every deployed pin. */
  paperDecisions(limit = 20): Promise<PaperDecision[]> {
    return this.api.get(`/paper/decisions?limit=${limit}`);
  }
}
