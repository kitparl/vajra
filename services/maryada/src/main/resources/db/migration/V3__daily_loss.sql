-- Daily loss limit in whole USD per UTC day (knowledge 0057), and the P&L each decision was based on.
insert into risk_limit (name, value, updated_at) values ('max_daily_loss_usd', 10, now());

alter table risk_decision add column day_pnl numeric;
