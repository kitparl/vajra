package com.vajra.coreservice.connector.deribit;

/** A Deribit call failed: network error, non-2xx answer, an error or an unusable result, or a local rate-limit pause. */
class DeribitApiException extends RuntimeException {

    DeribitApiException(String message) {
        super(message);
    }

    DeribitApiException(String message, Throwable cause) {
        super(message, cause);
    }
}
