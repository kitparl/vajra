import { TestBed } from '@angular/core/testing';
import { HttpErrorResponse, provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Router } from '@angular/router';
import { AuthService } from '../core/auth.service';
import { ModelsApi } from './models-api.service';

describe('ModelsApi', () => {
  const nav = vi.fn(async () => true);
  let http: HttpTestingController;
  let api: ModelsApi;

  beforeEach(() => {
    nav.mockClear();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: AuthService, useValue: { loadSession: async () => undefined } },
        { provide: Router, useValue: { navigateByUrl: nav } },
      ],
    });
    http = TestBed.inject(HttpTestingController);
    api = TestBed.inject(ModelsApi);
  });

  it('readsEveryTrialFromItsGatewayPath', async () => {
    const calls: [() => Promise<unknown>, string][] = [
      [() => api.shadowSummary(), '/api/v1/shadow/summary'],
      [() => api.shadowDecisions(), '/api/v1/shadow/decisions?limit=20'],
      [() => api.shadowDrift(), '/api/v1/shadow/drift'],
      [() => api.shadowComparison(), '/api/v1/shadow/comparison'],
      [() => api.momentumSummary(), '/api/v1/momentum/summary'],
      [() => api.momentumDecisions('ETH USD'), '/api/v1/momentum/decisions?symbol=ETH%20USD&limit=30'],
      [() => api.paperSummary(), '/api/v1/paper/summary'],
      [() => api.paperDecisions(), '/api/v1/paper/decisions?limit=20'],
    ];
    for (const [call, url] of calls) {
      const answer = call();
      const request = http.expectOne(url);
      expect(request.request.method).toBe('GET');
      request.flush({ from: url });
      expect(await answer).toEqual({ from: url });
    }
  });

  it('anExpiredSessionGoesToLogin', async () => {
    const answer = api.shadowSummary();
    http.expectOne('/api/v1/shadow/summary').flush(null, { status: 401, statusText: 'Unauthorized' });
    await expect(answer).rejects.toBeInstanceOf(HttpErrorResponse);
    expect(nav).toHaveBeenCalledWith('/login');
  });
});
