import { TestBed } from '@angular/core/testing';
import { HttpErrorResponse, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { ApiService, panelError } from './api.service';

describe('ApiService', () => {
  const auth = { loadSession: vi.fn(async () => undefined) };
  let nav: ReturnType<typeof vi.fn>;
  let http: HttpTestingController;
  let api: ApiService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useValue: auth },
        { provide: Router, useValue: { navigateByUrl: (nav = vi.fn(async () => true)) } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    api = TestBed.inject(ApiService);
  });

  it('getsSnapshotsFromGatewayPaths', async () => {
    const p = api.candles('BTC USD', new Date('2026-11-27T10:00:00Z'), new Date('2026-11-27T10:05:00Z'));
    const req = http.expectOne('/api/v1/candles?symbol=BTC%20USD&from=2026-11-27T10:00:00.000Z&to=2026-11-27T10:05:00.000Z');
    expect(req.request.method).toBe('GET');
    req.flush([]);
    expect(await p).toEqual([]);
    const o = api.orderDetails('x');
    http.expectOne('/api/v1/orders/x').flush({});
    await o;
  });

  it('getsFillsForASymbolAndWindow', async () => {
    const p = api.fills('BTCUSD', new Date('2026-11-27T10:00:00Z'), new Date('2026-11-28T10:00:00Z'));
    const req = http.expectOne('/api/v1/fills?symbol=BTCUSD&from=2026-11-27T10:00:00.000Z&to=2026-11-28T10:00:00.000Z');
    expect(req.request.method).toBe('GET');
    req.flush([]);
    expect(await p).toEqual([]);
  });

  it('getsRiskStatusLimitsAndRejections', async () => {
    const s = api.riskStatus();
    const req = http.expectOne('/api/v1/risk/status');
    expect(req.request.method).toBe('GET');
    req.flush({ halted: false, events: [] });
    expect(await s).toEqual({ halted: false, events: [] });
    const l = api.riskLimits();
    http.expectOne('/api/v1/risk/limits').flush([]);
    expect(await l).toEqual([]);
    const r = api.riskRejections();
    http.expectOne('/api/v1/risk/rejections?limit=50').flush([]);
    expect(await r).toEqual([]);
    const r2 = api.riskRejections(10);
    http.expectOne('/api/v1/risk/rejections?limit=10').flush([]);
    await r2;
  });

  it('placeOrderPostsBodyWithKeyAndReturnsStatus', async () => {
    const body = { symbol: 'BTCUSD', side: 'BUY' as const, type: 'LIMIT' as const, size: 1, limitPrice: '59000.50', reduceOnly: false };
    const p = api.placeOrder('11111111-1111-4111-8111-111111111111', body);
    const req = http.expectOne('/api/v1/orders');
    expect(req.request.method).toBe('POST');
    expect(req.request.headers.get('Idempotency-Key')).toBe('11111111-1111-4111-8111-111111111111');
    expect(req.request.headers.get('Content-Type')).toBe('application/json');
    expect(req.request.body).toEqual(body);
    expect(JSON.stringify(req.request.body)).not.toContain('venue');
    req.flush({ id: 'o1', state: 'ACKED' }, { status: 201, statusText: 'Created' });
    expect(await p).toEqual({ status: 201, order: { id: 'o1', state: 'ACKED' } });
  });

  it.each([400, 503])('placeOrderRejectsOn%s', async (status) => {
    const p = api.placeOrder('k', { symbol: 'X', side: 'BUY', type: 'MARKET', size: 1, reduceOnly: false });
    http.expectOne('/api/v1/orders').flush({ error: 'bad' }, { status, statusText: 'x' });
    await expect(p).rejects.toMatchObject({ status });
  });

  it('placeOrderTimesOutAfterTwelveSeconds', async () => {
    vi.useFakeTimers();
    try {
      const p = api.placeOrder('k', { symbol: 'X', side: 'BUY', type: 'MARKET', size: 1, reduceOnly: false });
      http.expectOne('/api/v1/orders');
      const outcome = expect(p).rejects.toMatchObject({ name: 'TimeoutError' });
      await vi.advanceTimersByTimeAsync(11_999);
      let settled = false;
      p.catch(() => (settled = true));
      await vi.advanceTimersByTimeAsync(0);
      expect(settled).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      await outcome;
    } finally {
      vi.useRealTimers();
    }
  });

  it('cancelOrderPostsNullBody', async () => {
    const p = api.cancelOrder('a b');
    const req = http.expectOne('/api/v1/orders/a%20b/cancel');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toBeNull();
    req.flush({ id: 'a b', state: 'CANCELED' });
    expect((await p).state).toBe('CANCELED');
  });

  it('killAndResumePostJsonWithOptionalReason', async () => {
    const k = api.kill('fat finger');
    const kr = http.expectOne('/api/v1/risk/kill');
    expect(kr.request.method).toBe('POST');
    expect(kr.request.body).toEqual({ reason: 'fat finger' });
    expect(kr.request.headers.get('Content-Type')).toBe('application/json');
    kr.flush({ halted: true, flattened: true, detail: null });
    expect((await k).halted).toBe(true);
    const r = api.resume();
    const rr = http.expectOne('/api/v1/risk/resume');
    expect(rr.request.body).toEqual({});
    rr.flush({ halted: false, flattened: null, detail: null });
    expect((await r).halted).toBe(false);
  });

  it.each(['kill', 'resume'] as const)('%s waits 17 s for the gateway before timing out', async (action) => {
    vi.useFakeTimers();
    try {
      let settled = false;
      const outcome = api[action]().then(() => 'ok', (e: unknown) => (e as Error).name).finally(() => (settled = true));
      http.expectOne(`/api/v1/risk/${action}`);
      await vi.advanceTimersByTimeAsync(16_999);
      expect(settled).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(await outcome).toBe('TimeoutError');
    } finally {
      vi.useRealTimers();
    }
  });

  it('unauthorizedClearsSessionAndGoesToLogin', async () => {
    const p = api.pnl();
    http.expectOne('/api/v1/pnl').flush(null, { status: 401, statusText: 'Unauthorized' });
    await expect(p).rejects.toBeTruthy();
    expect(auth.loadSession).toHaveBeenCalled();
    expect(nav).toHaveBeenCalledWith('/login');
  });

  it('panelErrorNamesUpstream', () => {
    const e = (status: number, error: unknown) => new HttpErrorResponse({ status, error });
    expect(panelError(e(503, { error: 'UPSTREAM_UNAVAILABLE', upstream: 'core' }))).toBe('core');
    expect(panelError(e(503, { upstream: 'risk' }))).toBe('risk');
    expect(panelError(e(503, null))).toBe('error');
    expect(panelError(e(500, { upstream: 'core' }))).toBe('error');
    expect(panelError(new Error('x'))).toBe('error');
  });
});
