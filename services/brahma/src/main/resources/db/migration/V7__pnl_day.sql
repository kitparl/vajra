-- P&L per venue and UTC day, for the daily loss limit of risk-service (knowledge 0057). Totals since the beginning:
-- open_net where the day started (the newest value of the day before), last_net the newest one.
create table pnl_day (
    venue      text        not null,
    day        date        not null,
    open_net   numeric     not null,
    last_net   numeric     not null,
    updated_at timestamptz not null,
    primary key (venue, day)
);
