import { Injectable, WritableSignal, signal } from '@angular/core';

/** The symbol the chart and the order ticket follow. Empty until the watchlist knows its first instrument. */
@Injectable({ providedIn: 'root' })
export class SelectionService {
  readonly selectedSymbol: WritableSignal<string> = signal('');
}
