package com.vajra.gatewaybff.alert;

import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Optional;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** Reads and writes gateway.alert; only the newest {@value #KEEP} rows are kept. */
@Repository
class AlertRepository {

    static final int KEEP = 1000;

    private final JdbcClient jdbc;
    private final Clock clock;

    AlertRepository(JdbcClient jdbc, Clock clock) {
        this.jdbc = jdbc;
        this.clock = clock;
    }

    /** Stores the alert; empty when an alert with the same {@code sourceEventId} is already stored. */
    Optional<Alert> insert(Severity severity, String source, String code, String message, Instant occurredAt,
            String sourceEventId) {
        return jdbc.sql("""
                        insert into alert (occurred_at, severity, source, code, message, received_at, source_event_id)
                        values (?, ?, ?, ?, ?, ?, ?)
                        on conflict (source_event_id) do nothing
                        returning id""")
                .param(OffsetDateTime.ofInstant(occurredAt, clock.getZone()))
                .param(severity.name())
                .param(source)
                .param(code)
                .param(message)
                .param(OffsetDateTime.ofInstant(clock.instant(), clock.getZone()))
                .param(sourceEventId)
                .query(Long.class)
                .optional()
                .map(id -> new Alert(id, occurredAt, severity, source, code, message));
    }

    /** Newest occurred_at among stored watcher alerts (kill-switch events and rejections); empty on a first deploy. */
    Optional<Instant> newestRiskAlertAt() {
        return jdbc.sql("select max(occurred_at) from alert where source_event_id like 'risk-ks:%' "
                        + "or source_event_id like 'risk-rej:%'")
                .query((rs, row) -> Optional.ofNullable(rs.getObject(1, OffsetDateTime.class)).map(OffsetDateTime::toInstant))
                .single();
    }

    void trim() {
        jdbc.sql("delete from alert where id <= (select max(id) from alert) - ?").param(KEEP).update();
    }

    List<Alert> newest(int limit) {
        return jdbc.sql("select id, occurred_at, severity, source, code, message from alert order by id desc limit ?")
                .param(limit)
                .query((rs, row) -> new Alert(
                        rs.getLong("id"),
                        rs.getObject("occurred_at", OffsetDateTime.class).toInstant(),
                        Severity.valueOf(rs.getString("severity")),
                        rs.getString("source"),
                        rs.getString("code"),
                        rs.getString("message")))
                .list();
    }
}
