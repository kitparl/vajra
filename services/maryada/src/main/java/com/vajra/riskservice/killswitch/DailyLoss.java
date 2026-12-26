package com.vajra.riskservice.killswitch;

import java.math.BigDecimal;
import java.time.LocalDate;

/** The newest check: {@code pnl} is null when unknown, {@code day} too when core-service did not answer. */
public record DailyLoss(LocalDate day, BigDecimal pnl, long limit) {}
