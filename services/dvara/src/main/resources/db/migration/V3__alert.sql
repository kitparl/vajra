-- Every alert the operator should hear about (owned by gateway_svc). The newest 1000 rows are kept.
CREATE TABLE alert (
    id          BIGSERIAL PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL,
    severity    TEXT        NOT NULL,
    source      TEXT        NOT NULL,
    code        TEXT        NOT NULL,
    message     TEXT        NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    -- envelope event_id of a Kafka alert, so a redelivered event is stored once; null for gateway-raised alerts
    source_event_id TEXT UNIQUE
);
CREATE INDEX alert_id_desc_idx ON alert (id DESC);
