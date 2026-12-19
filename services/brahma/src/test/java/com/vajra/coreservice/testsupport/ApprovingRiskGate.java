package com.vajra.coreservice.testsupport;

import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.risk.RiskDecision;
import com.vajra.coreservice.risk.RiskGate;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

/** Stands in for risk-service in Spring tests: approves every order with a fixed decision id (unless told otherwise) and counts the calls. */
public class ApprovingRiskGate implements RiskGate {

    public static final UUID DECISION_ID = UUID.fromString("0b7e4a3c-2d6f-4f0e-9c1a-5e8d7b6a4c21");

    private static final RiskDecision APPROVED = new RiskDecision(true, null, DECISION_ID);

    private final AtomicInteger calls = new AtomicInteger();
    private volatile RiskDecision answer = APPROVED;

    @Override
    public RiskDecision approve(Order order) {
        calls.incrementAndGet();
        return answer;
    }

    /** Answers every order with {@code decision} until {@link #reset()}. */
    public void answerWith(RiskDecision decision) {
        answer = decision;
    }

    public int calls() {
        return calls.get();
    }

    public void reset() {
        calls.set(0);
        answer = APPROVED;
    }
}
