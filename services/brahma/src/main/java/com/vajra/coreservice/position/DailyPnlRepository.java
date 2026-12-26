package com.vajra.coreservice.position;

import com.vajra.coreservice.connector.Venue;
import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** Table {@code core.pnl_day}. */
@Repository
class DailyPnlRepository {

    private final JdbcClient jdbc;

    DailyPnlRepository(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    /**
     * Stores {@code net} as the newest total of the day and returns the total the day started from. A new day starts
     * from the newest total of an earlier day, so nothing that happened while core was off is lost; without one it
     * starts from {@code net}.
     */
    BigDecimal store(Venue venue, LocalDate day, BigDecimal net, Instant at) {
        return jdbc.sql("insert into pnl_day (venue, day, open_net, last_net, updated_at) values (:venue, :day, "
                        + "coalesce((select last_net from pnl_day where venue = :venue and day < :day "
                        + "order by day desc limit 1), :net), :net, :at) "
                        + "on conflict (venue, day) do update set last_net = excluded.last_net, "
                        + "updated_at = excluded.updated_at returning open_net")
                .param("venue", venue.name())
                .param("day", day)
                .param("net", net)
                .param("at", OffsetDateTime.ofInstant(at, ZoneOffset.UTC))
                .query(BigDecimal.class)
                .single();
    }
}
