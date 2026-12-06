import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ApiService, panelError } from '../data/api.service';
import { LiveService } from '../data/live.service';
import { Alert, PanelError } from '../data/models';

const LIST_LIMIT = 50;
const MAX_ALERTS = 200;
const STORAGE_KEY = 'vajra.alerts.lastSeenId';

/** Newest-first, deduped by id (coerced to a number: the one entry point for REST and live alerts), capped. */
function merge(...lists: ReadonlyArray<readonly Alert[]>): Alert[] {
  const byId = new Map<number, Alert>();
  lists.flat().forEach((a) => byId.set(Number(a.id), { ...a, id: Number(a.id) }));
  return [...byId.values()].sort((a, b) => b.id - a.id).slice(0, MAX_ALERTS);
}

/** Alert list and unseen count shared by the Alerts panel and the top-bar bell. Provided by the shell, so it dies with the session. */
@Injectable()
export class AlertsService {
  private readonly api = inject(ApiService);
  private readonly live = inject(LiveService);

  readonly alerts = signal<readonly Alert[]>([]);
  readonly error = signal<PanelError | null>(null);
  /** Falls back to memory when localStorage is unavailable. */
  private readonly lastSeenId = signal(readLastSeen());
  /** WARN and CRITICAL alerts newer than the last one the operator saw. */
  readonly unseen = computed(() => this.alerts().filter((a) => a.severity !== 'INFO' && a.id > this.lastSeenId()).length);

  private loadSeq = 0;

  constructor() {
    const destroyRef = inject(DestroyRef);
    this.live.messages$.pipe(takeUntilDestroyed()).subscribe((m) => {
      if (m.type === 'alert') {
        this.alerts.update((list) => merge([m.data], list));
      }
    });
    destroyRef.onDestroy(this.live.onReconnect(() => this.load()));
    this.load();
  }

  /** Reloads the newest alerts; a stale answer (a newer load started meanwhile) is dropped. Live alerts that arrived meanwhile are kept. */
  load(): void {
    void this.fetch();
  }

  markSeen(): void {
    const newest = this.alerts()[0]?.id;
    if (newest === undefined || newest <= this.lastSeenId()) {
      return;
    }
    this.lastSeenId.set(newest);
    try {
      localStorage.setItem(STORAGE_KEY, String(newest));
    } catch {
      // Storage blocked: the in-memory value still clears the bell for this session.
    }
  }

  private async fetch(): Promise<void> {
    const loadId = ++this.loadSeq;
    try {
      const loaded = await this.api.alerts(LIST_LIMIT);
      if (loadId === this.loadSeq) {
        this.alerts.update((list) => merge(loaded, list));
        this.error.set(null);
      }
    } catch (err) {
      if (loadId === this.loadSeq) {
        this.error.set(panelError(err));
      }
    }
  }
}

function readLastSeen(): number {
  try {
    const value = Number(localStorage.getItem(STORAGE_KEY));
    return Number.isSafeInteger(value) && value > 0 ? value : 0;
  } catch {
    return 0;
  }
}
