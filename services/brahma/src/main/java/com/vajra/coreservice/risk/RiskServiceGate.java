package com.vajra.coreservice.risk;

import com.vajra.coreservice.oms.Order;
import com.vajra.coreservice.position.DailyPnlService;
import com.vajra.coreservice.position.Exposure;
import com.vajra.coreservice.position.ExposureService;
import com.vajra.coreservice.position.Position;
import com.vajra.coreservice.position.PositionRepository;
import java.math.BigDecimal;
import java.time.Duration;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.client.RestClient;

/**
 * Asks risk-service to approve each order over REST. Fail closed (CLAUDE.md rule 3): an error, timeout,
 * non-200 status or incomplete answer rejects the order with {@code RISK_CHECK_FAILED}. Uses its own wire DTOs; core-service
 * never depends on risk-service's classes (rule 1).
 */
public class RiskServiceGate implements RiskGate {

    private static final Logger log = LoggerFactory.getLogger(RiskServiceGate.class);

    /** Body of {@code POST /api/v1/approvals}. */
    record ApprovalRequest(String clientOrderId, String venue, String symbol, String side, long size, String orderType,
            BigDecimal limitPrice, boolean reduceOnly, String source, long currentPosition, BigDecimal dayPnl,
            long openBuySize, long openSellSize, BigDecimal contractUsd, BigDecimal otherExposureUsd) {}

    /** risk-service's answer; {@code decision} is APPROVED or REJECTED. */
    record ApprovalAnswer(UUID decisionId, String decision, String reason) {}

    private final RestClient http;
    private final PositionRepository positions;
    private final DailyPnlService dailyPnl;
    private final ExposureService exposure;

    public RiskServiceGate(RestClient.Builder builder, String baseUrl, String apiToken, PositionRepository positions,
            DailyPnlService dailyPnl, ExposureService exposure) {
        this.http = builder.baseUrl(baseUrl).defaultHeader(HttpHeaders.AUTHORIZATION, "Bearer " + apiToken).build();
        this.positions = positions;
        this.dailyPnl = dailyPnl;
        this.exposure = exposure;
    }

    @Override
    public RiskDecision approve(Order order) {
        long start = System.nanoTime();
        try {
            ResponseEntity<ApprovalAnswer> response = http.post()
                    .uri("/api/v1/approvals")
                    .body(request(order))
                    .retrieve()
                    .toEntity(ApprovalAnswer.class);
            log.info("Risk check for order {} answered in {} ms", order.id(), millisSince(start));
            return decide(order, response);
        } catch (RuntimeException e) {
            log.warn("Risk check for order {} failed after {} ms ({}); rejecting", order.id(), millisSince(start),
                    e.toString());
            return RiskDecision.reject(RiskDecision.RISK_CHECK_FAILED);
        }
    }

    private static long millisSince(long startNanos) {
        return Duration.ofNanos(System.nanoTime() - startNanos).toMillis();
    }

    private ApprovalRequest request(Order order) {
        Exposure open = exposure(order); // before the position, for the same reason as inside ExposureService
        long currentPosition = positions.find(order.venue(), order.instrumentId()).map(Position::size).orElse(0L);
        return new ApprovalRequest(order.clientOrderId(), order.venue().name(), order.symbol(), order.side().name(),
                order.size(), order.type().name(), order.limitPrice(), order.reduceOnly(), order.source().name(),
                currentPosition, dayPnl(order), open.openBuySize(), open.openSellSize(), open.contractUsd(),
                open.otherExposureUsd());
    }

    /** Null when it cannot be known. It never stops the request: risk-service must still approve orders that close. */
    private BigDecimal dayPnl(Order order) {
        try {
            return dailyPnl.today(order.venue()).pnl();
        } catch (RuntimeException e) {
            log.warn("Daily P&L for order {} failed, sent as unknown: {}", order.id(), e.toString());
            return null;
        }
    }

    /** Unknown when it cannot be worked out, for the same reason as {@link #dayPnl}. */
    private Exposure exposure(Order order) {
        try {
            return exposure.around(order);
        } catch (RuntimeException e) {
            log.warn("Exposure for order {} failed, sent as unknown: {}", order.id(), e.toString());
            return Exposure.unknown();
        }
    }

    private static RiskDecision decide(Order order, ResponseEntity<ApprovalAnswer> response) {
        ApprovalAnswer answer = response.getBody();
        if (!response.getStatusCode().isSameCodeAs(HttpStatus.OK) || answer == null || answer.decisionId() == null) {
            return unusable(order, "status " + response.getStatusCode().value() + ", body " + answer);
        }
        return switch (String.valueOf(answer.decision())) {
            case "APPROVED" -> new RiskDecision(true, null, answer.decisionId());
            case "REJECTED" -> new RiskDecision(false, answer.reason(), answer.decisionId());
            default -> unusable(order, "unknown decision " + answer.decision());
        };
    }

    private static RiskDecision unusable(Order order, String what) {
        log.warn("Risk check for order {} got an unusable answer ({}); rejecting", order.id(), what);
        return RiskDecision.reject(RiskDecision.RISK_CHECK_FAILED);
    }
}
