-- Limit in whole USD over all symbols of a venue together, unfilled orders included (knowledge 0059), and the numbers
-- each decision was based on.
insert into risk_limit (name, value, updated_at) values ('max_total_exposure_usd', 150, now());

alter table risk_decision
    add column open_buy_size bigint,
    add column open_sell_size bigint,
    add column contract_usd numeric,
    add column other_exposure_usd numeric;
