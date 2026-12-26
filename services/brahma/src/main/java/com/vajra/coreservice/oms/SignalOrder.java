package com.vajra.coreservice.oms;

import java.util.UUID;

/** The order that a strategy signal became. */
public record SignalOrder(UUID signalId, Order order) {}
