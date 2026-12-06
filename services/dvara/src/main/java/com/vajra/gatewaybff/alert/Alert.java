package com.vajra.gatewaybff.alert;

import java.time.Instant;

/** A stored alert, as served by the API and pushed over the socket. */
public record Alert(long id, Instant occurredAt, Severity severity, String source, String code, String message) {}
