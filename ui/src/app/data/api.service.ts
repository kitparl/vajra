import { HttpClient, HttpErrorResponse, HttpResponse } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, firstValueFrom, timeout } from 'rxjs';
import { AuthService } from '../core/auth.service';
import {
  Alert,
  Candle,
  Instrument,
  Order,
  OrderDetails,
  PanelError,
  PlaceOrderBody,
  PlaceOrderResult,
  PnlSummary,
  RiskActionResult,
  RiskLimit,
  RiskRejection,
  RiskStatus,
  DriftReport,
  ModelComparison,
  MomentumDecision,
  MomentumSummary,
  PaperDecision,
  PaperSummary,
  ShadowDecision,
  ShadowSummary,
  Position,
  Quote,
  SymbolFill,
} from './models';

const API = '/api/v1';
/** The gateway gives core 10 s on a write; wait a little longer so its 503 arrives before our own timeout. */
const WRITE_TIMEOUT_MS = 12_000;
/** Kill and resume: risk waits up to 11 s on core and the gateway gives risk 15 s, so the 503 must arrive before our timeout. */
const RISK_WRITE_TIMEOUT_MS = 17_000;

/** A 503 with a known upstream names it; anything else is a generic error. */
export function panelError(err: unknown): PanelError {
  if (err instanceof HttpErrorResponse && err.status === 503) {
    const upstream = (err.error as { upstream?: string } | null)?.upstream;
    if (upstream === 'core' || upstream === 'risk') {
      return upstream;
    }
  }
  return 'error';
}

/** Gateway calls: snapshot reads plus the order writes. A 401 ends the session and goes to /login, then the error still propagates. */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  instruments(): Promise<Instrument[]> {
    return this.get('/instruments');
  }

  quotes(): Promise<Quote[]> {
    return this.get('/quotes');
  }

  positions(): Promise<Position[]> {
    return this.get('/positions');
  }

  pnl(): Promise<PnlSummary> {
    return this.get('/pnl');
  }

  orders(): Promise<Order[]> {
    return this.get('/orders');
  }

  orderDetails(id: string): Promise<OrderDetails> {
    return this.get(`/orders/${encodeURIComponent(id)}`);
  }

  candles(symbol: string, from: Date, to: Date): Promise<Candle[]> {
    const query = `symbol=${encodeURIComponent(symbol)}&from=${from.toISOString()}&to=${to.toISOString()}`;
    return this.get(`/candles?${query}`);
  }

  fills(symbol: string, from: Date, to: Date): Promise<SymbolFill[]> {
    const query = `symbol=${encodeURIComponent(symbol)}&from=${from.toISOString()}&to=${to.toISOString()}`;
    return this.get(`/fills?${query}`);
  }

  riskStatus(): Promise<RiskStatus> {
    return this.get('/risk/status');
  }

  riskLimits(): Promise<RiskLimit[]> {
    return this.get('/risk/limits');
  }

  /** Newest first. */
  riskRejections(limit = 50): Promise<RiskRejection[]> {
    return this.get(`/risk/rejections?limit=${limit}`);
  }

  /** Newest first. */
  alerts(limit = 50): Promise<Alert[]> {
    return this.get(`/alerts?limit=${limit}`);
  }

  shadowSummary(): Promise<ShadowSummary> {
    return this.get('/shadow/summary');
  }

  /** Newest first. */
  shadowDecisions(limit = 20): Promise<ShadowDecision[]> {
    return this.get(`/shadow/decisions?limit=${limit}`);
  }

  shadowDrift(): Promise<DriftReport> {
    return this.get('/shadow/drift');
  }

  shadowComparison(): Promise<ModelComparison> {
    return this.get('/shadow/comparison');
  }

  momentumSummary(): Promise<MomentumSummary> {
    return this.get('/momentum/summary');
  }

  /** Newest day first. */
  momentumDecisions(symbol: string, limit = 30): Promise<MomentumDecision[]> {
    return this.get(`/momentum/decisions?symbol=${encodeURIComponent(symbol)}&limit=${limit}`);
  }

  paperSummary(): Promise<PaperSummary> {
    return this.get('/paper/summary');
  }

  /** Newest first, across every deployed pin. */
  paperDecisions(limit = 20): Promise<PaperDecision[]> {
    return this.get(`/paper/decisions?limit=${limit}`);
  }

  /** Rejects with HttpErrorResponse (any non-2xx) or a TimeoutError; the caller decides what "unknown" means. */
  async placeOrder(idempotencyKey: string, body: PlaceOrderBody): Promise<PlaceOrderResult> {
    const response = await this.send(
      this.http
        .post<Order>(`${API}/orders`, body, { headers: { 'Idempotency-Key': idempotencyKey, 'Content-Type': 'application/json' }, observe: 'response' })
        .pipe(timeout(WRITE_TIMEOUT_MS)),
    );
    return { status: response.status, order: response.body as Order };
  }

  /** Cancel is idempotent at core, so a retry after an unknown outcome is safe. */
  async cancelOrder(id: string): Promise<Order> {
    const response = await this.send(
      this.http
        .post<Order>(`${API}/orders/${encodeURIComponent(id)}/cancel`, null, { observe: 'response' })
        .pipe(timeout(WRITE_TIMEOUT_MS)),
    );
    return response.body as Order;
  }

  /** Halts all trading. Rejects like placeOrder; an unknown outcome is safe to retry (risk's kill is idempotent). */
  kill(reason?: string): Promise<RiskActionResult> {
    return this.riskAction('kill', reason);
  }

  resume(reason?: string): Promise<RiskActionResult> {
    return this.riskAction('resume', reason);
  }

  private async riskAction(action: 'kill' | 'resume', reason: string | undefined): Promise<RiskActionResult> {
    const body = reason ? { reason } : {};
    const response = await this.send(
      this.http
        .post<RiskActionResult>(`${API}/risk/${action}`, body, { headers: { 'Content-Type': 'application/json' }, observe: 'response' })
        .pipe(timeout(RISK_WRITE_TIMEOUT_MS)),
    );
    return response.body as RiskActionResult;
  }

  private async get<T>(path: string): Promise<T> {
    return (await this.send(this.http.get<T>(`${API}${path}`, { observe: 'response' }))).body as T;
  }

  private async send<T>(request: Observable<HttpResponse<T>>): Promise<HttpResponse<T>> {
    try {
      return await firstValueFrom(request);
    } catch (err) {
      if (err instanceof HttpErrorResponse && err.status === 401) {
        await this.auth.loadSession();
        await this.router.navigateByUrl('/login');
      }
      throw err;
    }
  }
}
