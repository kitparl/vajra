package com.vajra.coreservice.connector;

/** Where orders and market data come from. PAPER is the simulated venue; DERIBIT_TESTNET has market data only (0055). */
public enum Venue {
    DELTA_TESTNET,
    DERIBIT_TESTNET,
    PAPER
}
