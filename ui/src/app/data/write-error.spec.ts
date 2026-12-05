import { HttpErrorResponse } from '@angular/common/http';
import { classifyWriteError } from './write-error';

const e = (status: number, error: unknown) => new HttpErrorResponse({ status, error });

describe('classifyWriteError', () => {
  it('fourXxUsesCoreErrorMessage', () => {
    expect(classifyWriteError(e(400, { error: 'size below minimum' }))).toEqual({ kind: 'rejected', message: 'size below minimum' });
  });

  it('gatewayDetailWinsOverError', () => {
    expect(classifyWriteError(e(400, { error: 'BAD_REQUEST', detail: 'BAD_REQUEST: unknown field: venue' }))).toEqual({
      kind: 'rejected',
      message: 'BAD_REQUEST: unknown field: venue',
    });
    expect(classifyWriteError(e(400, { error: 'BAD_REQUEST', detail: '' }))).toEqual({ kind: 'rejected', message: 'BAD_REQUEST' });
  });

  it('fourXxWithoutJsonFallsBackToStatus', () => {
    expect(classifyWriteError(e(413, '<html>too big</html>'))).toEqual({ kind: 'rejected', message: 'Rejected (HTTP 413)' });
    expect(classifyWriteError(e(409, null))).toEqual({ kind: 'rejected', message: 'Rejected (HTTP 409)' });
    expect(classifyWriteError(e(400, { error: '' }))).toEqual({ kind: 'rejected', message: 'Rejected (HTTP 400)' });
  });

  it('forbiddenWithoutJsonErrorSuggestsReload', () => {
    const reload = { kind: 'rejected', message: 'Session check failed — reload the page and try again.' };
    expect(classifyWriteError(e(403, '<html>Forbidden</html>'))).toEqual(reload);
    expect(classifyWriteError(e(403, null))).toEqual(reload);
    expect(classifyWriteError(e(403, { message: 'Invalid CSRF Token' }))).toEqual(reload);
    expect(classifyWriteError(e(403, { error: 'FORBIDDEN_BY_CORE' }))).toEqual({ kind: 'rejected', message: 'FORBIDDEN_BY_CORE' });
  });

  it('serverErrorsNetworkAndTimeoutAreUnknown', () => {
    expect(classifyWriteError(e(503, { upstream: 'core' }))).toEqual({ kind: 'unknown' });
    expect(classifyWriteError(e(500, null))).toEqual({ kind: 'unknown' });
    expect(classifyWriteError(e(0, null))).toEqual({ kind: 'unknown' });
    expect(classifyWriteError(new Error('Timeout has occurred'))).toEqual({ kind: 'unknown' });
  });
});
