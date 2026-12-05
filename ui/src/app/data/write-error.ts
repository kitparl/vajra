import { HttpErrorResponse } from '@angular/common/http';

/** A definitive 4xx with the gateway's detail or core's message, or "unknown": the request may or may not have reached core. */
export type WriteFailure = { kind: 'rejected'; message: string } | { kind: 'unknown' };

/** A 403 without core's or risk's JSON error is the gateway's own (CSRF) rejection. */
const SESSION_CHECK_TEXT = 'Session check failed — reload the page and try again.';

/** 4xx is core's (or the gateway's) answer. A 5xx, network error or our own timeout leaves the outcome unknown. */
export function classifyWriteError(err: unknown): WriteFailure {
  if (err instanceof HttpErrorResponse && err.status >= 400 && err.status < 500) {
    const body = err.error as { detail?: unknown; error?: unknown } | null;
    const given = [body?.detail, body?.error].find((m): m is string => typeof m === 'string' && m !== '');
    const fallback = err.status === 403 ? SESSION_CHECK_TEXT : `Rejected (HTTP ${err.status})`;
    return { kind: 'rejected', message: given ?? fallback };
  }
  return { kind: 'unknown' };
}
