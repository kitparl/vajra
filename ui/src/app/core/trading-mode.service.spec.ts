import { signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { LiveService } from '../data/live.service';
import { AuthService } from './auth.service';
import { TradingModeService } from './trading-mode.service';

function setup() {
  const core = signal(true);
  let release!: () => void;
  const loadSession = vi.fn(() => new Promise<void>((r) => (release = r)));
  const session = signal<{ tradingMode: string } | null>({ tradingMode: 'PAPER' });
  TestBed.configureTestingModule({
    providers: [
      { provide: AuthService, useValue: { session, loadSession } },
      { provide: LiveService, useValue: { coreAvailable: core, tradingMode: signal(null) } },
    ],
  });
  const svc = TestBed.inject(TradingModeService);
  TestBed.tick();
  return { svc, core, session, loadSession, release: () => release() };
}

describe('TradingModeService', () => {
  it('modeUnknownAfterCoreRecoveryUntilSessionReloaded', async () => {
    const { svc, core, session, release } = setup();
    expect(svc.raw()).toBe('PAPER');
    core.set(false);
    TestBed.tick();
    expect(svc.raw()).toBe('UNKNOWN');
    core.set(true);
    TestBed.tick();
    expect(svc.raw()).toBe('UNKNOWN');
    session.set({ tradingMode: 'DELTA_TESTNET' });
    release();
    await Promise.resolve();
    await Promise.resolve();
    expect(svc.raw()).toBe('DELTA_TESTNET');
  });

  it('sessionReloadTriggeredOnCoreRecovery', () => {
    const { core, loadSession } = setup();
    expect(loadSession).not.toHaveBeenCalled();
    core.set(false);
    TestBed.tick();
    expect(loadSession).not.toHaveBeenCalled();
    core.set(true);
    TestBed.tick();
    expect(loadSession).toHaveBeenCalledTimes(1);
  });
});
