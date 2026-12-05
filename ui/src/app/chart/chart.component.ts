import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  effect,
  inject,
  signal,
  untracked,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  CandlestickSeries,
  ColorType,
  IChartApi,
  ISeriesApi,
  ISeriesMarkersPluginApi,
  LineSeries,
  SeriesMarker,
  Time,
  UTCTimestamp,
  createChart,
  createSeriesMarkers,
} from 'lightweight-charts';
import { ThemeService } from '../core/theme.service';
import { TradingModeService, VENUE_BY_MODE } from '../core/trading-mode.service';
import { ApiService, panelError } from '../data/api.service';
import { LiveService } from '../data/live.service';
import { Candle, PanelError, Quote, SymbolFill } from '../data/models';
import { PanelNoticeComponent } from '../data/panel-notice.component';
import { SelectionService } from '../data/selection.service';
import { applyQuote } from './live-candle';
import { sma } from './sma';

const MINUTE_MS = 60_000;
const WINDOW_MS = 24 * 60 * MINUTE_MS;
const REFRESH_MS = 60_000;
const DEFAULT_PERIOD = 20;
const MIN_PERIOD = 2;
const MAX_PERIOD = 200;


/** Fallbacks apply only if a token is missing from the stylesheet. */
const FALLBACK = { text: '#e6e9ee', border: '#2d3642', surface: '#161b22', ok: '#3ecf8e', danger: '#ff6b6b', accent: '#5b9dff' };

function token(name: string, fallback: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

/** The browser language when Intl accepts it; a malformed tag would make the library's tick formatter throw. */
function chartLocale(): string {
  try {
    if (Intl.DateTimeFormat.supportedLocalesOf([navigator.language]).length > 0) {
      return navigator.language;
    }
  } catch {
    // RangeError for a structurally invalid tag: fall through to the default
  }
  return 'en-IN';
}

function seconds(iso: string): UTCTimestamp {
  return Math.floor(Date.parse(iso) / 1000) as UTCTimestamp;
}

/** Number() is for drawing only; nothing computed here is ever shown as a money value. */
function bar(c: Candle) {
  return { time: seconds(c.openTime), open: Number(c.open), high: Number(c.high), low: Number(c.low), close: Number(c.close) };
}

/**
 * The terminal chart: 24 h of 1-minute candles for the selected symbol, an optional SMA overlay and fill markers.
 * The only place that touches the chart library.
 */
@Component({
  selector: 'app-chart',
  imports: [PanelNoticeComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="controls">
      <strong class="symbol">{{ selection.selectedSymbol() || '—' }}</strong>
      <label><input type="checkbox" class="sma-toggle" [checked]="smaOn()" (change)="smaOn.set(!smaOn())" /> SMA</label>
      <label>
        Period
        <input
          type="number"
          class="period"
          [min]="minPeriod"
          [max]="maxPeriod"
          step="1"
          [value]="periodText()"
          [attr.aria-invalid]="periodValid() ? 'false' : 'true'"
          (input)="onPeriod($event)"
        />
      </label>
    </div>
    @if (error(); as e) {
      <app-panel-notice [error]="e" />
    }
    <div #host class="canvas" role="img" aria-label="Candlestick chart"></div>
  `,
  styles: `
    :host { display: block; }
    .controls { display: flex; align-items: center; gap: var(--space-3); margin-bottom: var(--space-2); }
    .period { width: 5em; font-family: var(--font-mono); }
    .period[aria-invalid='true'] { border-color: var(--danger); }
    /* A height that does not depend on content: autoSize would otherwise feed back on its own host. */
    .canvas { height: clamp(320px, 55vh, 560px); position: relative; overflow: hidden; }
    @media (max-width: 1023px) { .canvas { height: 360px; } }
  `,
})
export class ChartComponent {
  private readonly api = inject(ApiService);
  private readonly live = inject(LiveService);
  private readonly mode = inject(TradingModeService);
  private readonly theme = inject(ThemeService);
  private readonly destroyRef = inject(DestroyRef);
  protected readonly selection = inject(SelectionService);

  private readonly host = viewChild.required<ElementRef<HTMLElement>>('host');
  private readonly ready = signal(false);
  private readonly fills = signal<readonly SymbolFill[]>([]);
  private loadSeq = 0;
  private chart: IChartApi | null = null;
  private candleSeries: ISeriesApi<'Candlestick'> | null = null;
  private smaSeries: ISeriesApi<'Line'> | null = null;
  private markersPlugin: ISeriesMarkersPluginApi<Time> | null = null;
  private bars: Candle[] = [];
  /** The last bar as built from live quotes; it survives a refetch that does not have its minute yet. */
  private liveBar: Candle | null = null;

  protected readonly minPeriod = MIN_PERIOD;
  protected readonly maxPeriod = MAX_PERIOD;
  protected readonly error = signal<PanelError | null>(null);
  protected readonly smaOn = signal(true);
  protected readonly period = signal(DEFAULT_PERIOD);
  protected readonly periodText = signal(String(DEFAULT_PERIOD));
  protected readonly periodValid = signal(true);

  private readonly markers = computed<SeriesMarker<Time>[]>(() => {
    const venue = VENUE_BY_MODE[this.mode.raw() ?? ''];
    if (venue === undefined) {
      return [];
    }
    const markerColor = { BUY: token('--ok', FALLBACK.ok), SELL: token('--danger', FALLBACK.danger) };
    this.theme.theme(); // colours are re-read when the theme flips
    return this.fills()
      .filter((f) => f.venue === venue && (f.side === 'BUY' || f.side === 'SELL'))
      .map((f) => ({
        time: (Math.floor(Date.parse(f.filledAt) / MINUTE_MS) * 60) as UTCTimestamp,
        position: f.side === 'BUY' ? ('belowBar' as const) : ('aboveBar' as const),
        shape: f.side === 'BUY' ? ('arrowUp' as const) : ('arrowDown' as const),
        color: markerColor[f.side as 'BUY' | 'SELL'],
        text: f.side,
      }))
      .sort((a, b) => (a.time as number) - (b.time as number));
  });

  constructor() {
    afterNextRender(() => {
      this.createChartAndSeries();
      this.ready.set(true);
    });
    this.destroyRef.onDestroy(() => {
      this.chart?.remove();
      this.chart = null;
    });

    effect(() => {
      if (this.ready()) {
        this.selection.selectedSymbol();
        untracked(() => {
          this.resetForSymbolSwitch();
          void this.load();
        });
      }
    });
    effect(() => {
      const markers = this.markers();
      if (this.ready()) {
        this.markersPlugin?.setMarkers(markers);
      }
    });
    effect(() => {
      this.smaOn();
      this.period();
      if (this.ready()) {
        untracked(() => this.renderSma());
      }
    });
    effect(() => {
      this.theme.theme();
      if (this.ready()) {
        untracked(() => this.applyTheme());
      }
    });

    this.live.messages$.pipe(takeUntilDestroyed()).subscribe((m) => {
      if (m.type === 'quote') {
        this.onQuotes(m.data);
      } else if (m.type === 'fill' && m.data.symbol === this.selection.selectedSymbol()) {
        const f = m.data;
        const row: SymbolFill = {
          fillId: f.fillId,
          orderId: f.orderId,
          venue: f.venue,
          symbol: f.symbol,
          side: f.side,
          size: f.size,
          price: f.price,
          fee: f.fee,
          filledAt: f.filledAt ?? new Date().toISOString(),
        };
        this.fills.update((all) => (all.some((x) => x.fillId === row.fillId) ? all : [...all, row]));
      }
    });
    this.destroyRef.onDestroy(this.live.onReconnect(() => void this.load()));
    const timer = setInterval(() => void this.load(), REFRESH_MS);
    this.destroyRef.onDestroy(() => clearInterval(timer));
  }

  protected onPeriod(event: Event): void {
    const text = (event.target as HTMLInputElement).value;
    const value = Number(text);
    const valid = text.trim() !== '' && Number.isInteger(value) && value >= MIN_PERIOD && value <= MAX_PERIOD;
    this.periodValid.set(valid);
    if (valid) {
      this.period.set(value);
    }
  }

  private createChartAndSeries(): void {
    const chart = createChart(this.host().nativeElement, {
      autoSize: true,
      localization: { locale: chartLocale() },
      layout: { background: { type: ColorType.Solid, color: FALLBACK.surface }, textColor: FALLBACK.text },
    });
    this.chart = chart;
    this.candleSeries = chart.addSeries(CandlestickSeries, {});
    this.smaSeries = chart.addSeries(LineSeries, { lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
    this.markersPlugin = createSeriesMarkers(this.candleSeries, []);
  }

  private applyTheme(): void {
    const text = token('--text', FALLBACK.text);
    const border = token('--border', FALLBACK.border);
    const ok = token('--ok', FALLBACK.ok);
    const danger = token('--danger', FALLBACK.danger);
    this.chart?.applyOptions({
      layout: { background: { type: ColorType.Solid, color: token('--surface', FALLBACK.surface) }, textColor: text },
      grid: { vertLines: { color: border }, horzLines: { color: border } },
      rightPriceScale: { borderColor: border },
      timeScale: { borderColor: border, timeVisible: true },
    });
    this.candleSeries?.applyOptions({
      upColor: ok,
      downColor: danger,
      wickUpColor: ok,
      wickDownColor: danger,
      borderVisible: false,
    });
    this.smaSeries?.applyOptions({ color: token('--accent', FALLBACK.accent) });
  }

  /** Nothing of the old symbol may stay on screen or accept live quotes while the new one loads. */
  private resetForSymbolSwitch(): void {
    this.loadSeq++;
    this.bars = [];
    this.liveBar = null;
    this.error.set(null);
    this.candleSeries?.setData([]);
    this.smaSeries?.setData([]);
    this.fills.set([]);
  }

  private async load(): Promise<void> {
    const symbol = this.selection.selectedSymbol();
    if (!this.chart || symbol === '') {
      return;
    }
    const seq = ++this.loadSeq;
    const to = new Date(Date.now() + MINUTE_MS);
    const from = new Date(to.getTime() - WINDOW_MS);
    try {
      const [candles, fills] = await Promise.all([this.api.candles(symbol, from, to), this.api.fills(symbol, from, to)]);
      if (seq !== this.loadSeq || !this.chart) {
        return;
      }
      this.bars = this.withLiveBar([...candles].sort((a, b) => Date.parse(a.openTime) - Date.parse(b.openTime)));
      this.candleSeries?.setData(this.bars.map(bar));
      this.renderSma();
      const restIds = new Set(fills.map((f) => f.fillId));
      this.fills.update((current) => [...fills, ...current.filter((f) => f.symbol === symbol && !restIds.has(f.fillId))]);
      this.error.set(null);
    } catch (err) {
      if (seq === this.loadSeq) {
        this.error.set(panelError(err));
      }
    }
  }

  /** The server's bar wins when it has the live minute; otherwise the live bar stays so its high and low survive. */
  private withLiveBar(server: Candle[]): Candle[] {
    const live = this.liveBar;
    if (!live) {
      return server;
    }
    const liveMs = Date.parse(live.openTime);
    if (server.some((c) => Date.parse(c.openTime) === liveMs)) {
      this.liveBar = null;
      return server;
    }
    const lastMs = server.length > 0 ? Date.parse(server[server.length - 1].openTime) : Number.NEGATIVE_INFINITY;
    return liveMs > lastMs ? [...server, live] : server;
  }

  private renderSma(): void {
    if (!this.smaSeries) {
      return;
    }
    if (!this.smaOn()) {
      this.smaSeries.setData([]);
      return;
    }
    const values = sma(
      this.bars.map((c) => Number(c.close)),
      this.period(),
    );
    const points: { time: UTCTimestamp; value: number }[] = [];
    values.forEach((value, i) => {
      if (value !== null) {
        points.push({ time: seconds(this.bars[i].openTime), value });
      }
    });
    this.smaSeries.setData(points);
  }

  private onQuotes(quotes: readonly Quote[]): void {
    const quote = quotes.find((q) => q.symbol === this.selection.selectedSymbol());
    const last = this.bars.at(-1);
    if (!quote || quote.stale || quote.markPrice === null || !last || last.symbol !== quote.symbol || !this.candleSeries) {
      return;
    }
    // The minute bucket comes from the quote's own time, never the browser clock.
    const at = new Date(quote.venueTime ?? quote.receivedAt);
    const minute = Math.floor(at.getTime() / MINUTE_MS);
    if (Number.isNaN(minute) || minute < Math.floor(Date.parse(last.openTime) / MINUTE_MS)) {
      return;
    }
    const next = applyQuote(last, quote.markPrice, at);
    if (next.openTime === last.openTime) {
      this.bars[this.bars.length - 1] = next;
    } else {
      this.bars.push(next);
    }
    this.liveBar = next;
    this.candleSeries.update(bar(next));
    this.updateSmaTail(next);
  }

  private updateSmaTail(latest: Candle): void {
    const period = this.period();
    if (!this.smaOn() || !this.smaSeries || this.bars.length < period) {
      return;
    }
    const tail = this.bars.slice(-period).map((c) => Number(c.close));
    const value = sma(tail, period).at(-1);
    if (value !== null && value !== undefined) {
      this.smaSeries.update({ time: seconds(latest.openTime), value });
    }
  }
}
