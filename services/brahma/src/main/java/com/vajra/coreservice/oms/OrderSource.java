package com.vajra.coreservice.oms;

/** Who originated the order. */
public enum OrderSource {
    MANUAL,
    SIGNAL,
    /** Flatten order placed by the kill switch; reduce-only flattens are the only orders allowed while halted. */
    KILL_SWITCH,
    /** Closes a position that is beyond its stop, always reduce-only. Not allowed while halted: the kill switch closes. */
    STOP_LOSS
}
