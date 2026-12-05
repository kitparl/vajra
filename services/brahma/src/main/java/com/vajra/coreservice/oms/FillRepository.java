package com.vajra.coreservice.oms;

import com.vajra.coreservice.api.FillView;
import com.vajra.coreservice.connector.Venue;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** Table {@code core.fill}. */
@Repository
public class FillRepository {

    private final JdbcClient jdbc;

    public FillRepository(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    /** Returns false when a fill with the same {@code (venue, venueFillId)} already exists (replay). */
    public boolean insertIfNew(Fill f) {
        int rows = jdbc.sql("insert into fill (id, order_id, venue, venue_fill_id, price, size, fee, liquidity, at) "
                        + "values (:id, :orderId, :venue, :venueFillId, :price, :size, :fee, :liquidity, :at) "
                        + "on conflict (venue, venue_fill_id) do nothing")
                .param("id", f.id())
                .param("orderId", f.orderId())
                .param("venue", f.venue().name())
                .param("venueFillId", f.venueFillId())
                .param("price", f.price())
                .param("size", f.size())
                .param("fee", f.fee())
                .param("liquidity", f.liquidity())
                .param("at", OffsetDateTime.ofInstant(f.at(), ZoneOffset.UTC))
                .update();
        return rows == 1;
    }

    public List<Fill> findByOrder(UUID orderId) {
        return jdbc.sql("select id, order_id, venue, venue_fill_id, price, size, fee, liquidity, at "
                        + "from fill where order_id = :orderId order by at, id")
                .param("orderId", orderId)
                .query((rs, row) -> new Fill(
                        rs.getObject("id", UUID.class),
                        rs.getObject("order_id", UUID.class),
                        Venue.valueOf(rs.getString("venue")),
                        rs.getString("venue_fill_id"),
                        rs.getBigDecimal("price"),
                        rs.getLong("size"),
                        rs.getBigDecimal("fee"),
                        rs.getString("liquidity"),
                        rs.getObject("at", OffsetDateTime.class).toInstant()))
                .list();
    }

    /** Fills of the instrument {@code symbol} with {@code from <= at < to}, newest first, at most {@code limit}. */
    public List<FillView> findRecent(String symbol, Instant from, Instant to, int limit) {
        return jdbc.sql("select f.id, f.order_id, f.venue, i.symbol, o.side, f.size, f.price, f.fee, f.at "
                        + "from fill f join orders o on o.id = f.order_id join instrument i on i.id = o.instrument_id "
                        + "where i.symbol = :symbol and f.at >= :from and f.at < :to "
                        + "order by f.at desc, f.id limit :limit")
                .param("symbol", symbol)
                .param("from", OffsetDateTime.ofInstant(from, ZoneOffset.UTC))
                .param("to", OffsetDateTime.ofInstant(to, ZoneOffset.UTC))
                .param("limit", limit)
                .query((rs, row) -> new FillView(
                        rs.getObject("id", UUID.class),
                        rs.getObject("order_id", UUID.class),
                        Venue.valueOf(rs.getString("venue")),
                        rs.getString("symbol"),
                        Side.valueOf(rs.getString("side")),
                        rs.getLong("size"),
                        rs.getBigDecimal("price"),
                        rs.getBigDecimal("fee"),
                        rs.getObject("at", OffsetDateTime.class).toInstant()))
                .list();
    }

    /** When we last recorded a fill on {@code venue}. */
    public Optional<Instant> latestAt(Venue venue) {
        // max() over no rows is one row holding null, which single() refuses
        OffsetDateTime latest = jdbc.sql("select max(at) from fill where venue = :venue")
                .param("venue", venue.name())
                .query((rs, row) -> rs.getObject(1, OffsetDateTime.class))
                .list()
                .get(0);
        return Optional.ofNullable(latest).map(OffsetDateTime::toInstant);
    }

    /** True when a stored fill row carries {@code venueFillId}, alone or inside its comma-joined merged id. */
    public boolean containsVenueFillId(Venue venue, String venueFillId) {
        return jdbc.sql("select exists (select 1 from fill where venue = :venue "
                        + "and :id = any (string_to_array(venue_fill_id, ',')))")
                .param("venue", venue.name())
                .param("id", venueFillId)
                .query(Boolean.class)
                .single();
    }
}
