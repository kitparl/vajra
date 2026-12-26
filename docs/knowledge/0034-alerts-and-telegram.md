---
number: 0034
title: Alerts, the alert centre and Telegram (Phase 5 slice 5)
type: decision
created: 2026-12-05
status: current
---

# Alerts, the alert centre and Telegram

Problems and kill/resume now reach Pranshu on Telegram, even when the terminal is closed, and they show live in the terminal's alert centre. Telegram carries **only problems and kill/resume**. Pranshu chose this; there are no per-fill or daily-summary messages.

## Event and producers
- **Contract.** `contracts/proto/vajra/events/v1/alert_raised.proto` defines `AlertRaised {severity, source, code, message, occurred_at}`.
  - Severities are `ALERT_SEVERITY_INFO/WARN/CRITICAL`. The `ALERT_SEVERITY_` prefix is required by buf STANDARD.
  - Source is `core`, `signal` or `risk`.
  - It travels in the usual `EventEnvelope` on topic `alert.raised`, keyed by code. The topic is listed in `infra/kafka/create-topics.sh`.
- **core-service.** `AlertPublisher` writes through the transactional outbox, in the same transaction as the cause.
  | Code | Severity | Raised when | Limit |
  |---|---|---|---|
  | `RECONCILE_MISMATCH` | WARN | a reconcile run finds mismatches (one alert per run, with the count) | at most once per 10 min |
  | `ORDER_STUCK_UNKNOWN` | CRITICAL | an order enters `UNKNOWN` | once per order |
  | `STALE_SIGNAL` | WARN | a stale signal is rejected | none |
  | `RISK_CHECK_FAILED` (added by 0042) | WARN | risk-service gave no usable answer, so the order is rejected | none |
  | `VENUE_AUTH_FAILED` | CRITICAL | Delta answers 401/403 | at most once per 5 min per venue |
  | `STOP_LOSS` (added by 0060) | CRITICAL | a stop closed a position | none |
  | `STOP_LOSS_NOT_CLOSED` (added by 0060) | CRITICAL | a position is beyond its stop and could not be closed; no `RISK_CHECK_FAILED` for these orders | at most once per hour per symbol |
- **signal-service.** `SIGNAL_EXPIRED` (WARN) is written to `signal.alert_outbox` in the same transaction as the expiry. The existing republish loop drains it: oldest first, up to 50 rows per pass, and a row is marked published only after a successful send.
  - **Bad rows:** a row that cannot be built (for example an unknown severity) gets `failed_at`, an ERROR is logged, and the drain skips it.
  - **Kafka down:** a Kafka failure stops the pass and keeps the row.
  - **Single runner:** only one runner drains, because one `STRATEGY` runs in one instance. A second instance could publish duplicates.
- **Risk alerts, raised by gateway-bff.** risk-service is unchanged. `RiskAlertWatcher` polls risk every **5 s, always**, even with no terminal open.
  | Risk event | Alert code | Severity | Message |
  |---|---|---|---|
  | `KILL` | `KILL_SWITCH_KILL` | CRITICAL | "Trading halted: …" |
  | `RESUME` | `KILL_SWITCH_RESUME` | WARN | "Trading resumed: …" |
  | `FLATTEN` with `flattened=false` | `KILL_SWITCH_KILL` | CRITICAL | "Flatten NOT confirmed: …" |
  | each new risk rejection | `LIMIT_BREACH` | WARN | `<reason>: <side> <size> <symbol> (<venue>)` |

  Each watcher alert has a `source_event_id`: `risk-ks:<killSwitchEventId>` or `risk-rej:<decisionId>`. The unique column and `ON CONFLICT DO NOTHING` drop repeats, so a kill from anywhere, the terminal or risk's own API, alerts exactly once, and a DB blip mid-loop does not duplicate.
  - **Restart:** if `gateway.alert` already holds any `risk-ks:` or `risk-rej:` row, the watcher does not prime. The first poll raises only the events and rejections risk lists whose time (`at` / `decidedAt`) is at or after the newest `occurred_at` among stored `risk-` alerts; stored ones with an equal time are suppressed by the unique key. So a KILL during a gateway restart still reaches the phone, but an old KILL whose row was pruned (only 1000 rows are kept) is not paged again.
  - **First deploy:** with no such rows, the first poll only records what risk lists now, so history is not alerted.

## gateway-bff
- **Storage.** `gateway.alert` (Flyway `V3`) keeps the newest 1000 rows.
  - `source_event_id` (unique, nullable) stores the envelope `event_id`, so a redelivered Kafka alert is stored only once.
  - If the retention delete fails, the error is logged and the alert is still stored.
- **Kafka consumer.** The `alert.raised` consumer has its own container.
  - It uses `auto.offset.reset=earliest`, so alerts are not lost when the group has no committed offset.
  - Decode errors and out-of-range timestamps are skipped. NUL characters are stripped from text.
  - On storage errors it retries, waiting 1 s and then 5 s between attempts, for at most 1 h. Integrity and time errors are not retried. After that it logs an ERROR with the topic, partition, offset and `event_id`, and skips the record.
  - This error handler applies only to the alert container.
- **`AlertService.raise`** stores the alert, then calls every `AlertListener`. Listeners run on the Kafka or watcher thread and must not block.
  - The WebSocket push (`{type:"alert", data:{id, occurredAt, severity, source, code, message}}`) is one listener.
  - Telegram is another listener.
- **API.** `GET /api/v1/alerts?limit=1..200` returns the newest alerts first (default 50) and needs a session.
- **Telegram (`TelegramNotifier`).**
  - **On or off:** it is on only when both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set. These are bound through `application.yml` and passed by compose. If either is missing it is off, and logs one INFO at startup.
  - **What is sent:** WARN and CRITICAL only. The format is `[CRITICAL] core VENUE_AUTH_FAILED — <message> (dd MMM HH:mm:ss IST)`, for example `(06 Dec 14:05:32 IST)`, capped at 3500 characters.
  - **Grouping, per code over 5 min:**
    - The first alert is sent at once.
    - Repeats are counted and sent as one `×N more in 5 min: <last message>` when the window closes.
    - A CRITICAL with a different message is sent at once.
    - A window that counted a CRITICAL produces a `[CRITICAL]` summary.
  - **Queue:** a single worker drains a queue of 100. CRITICALs jump ahead of WARNs. When full, the oldest WARN is dropped first.
  - **Timing:** one attempt is about 5 s (2 s connect + 3 s request). A failed WARN is retried once, after 10 s, then dropped. A failed CRITICAL is retried after 10 s, 30 s, 60 s and 120 s, then dropped with an ERROR log. A 4xx other than 429 (400/401/403/404) is permanent: the message is dropped at once with an ERROR carrying only the status code, never retried. On a 429 the wait is Telegram's `retry_after` (capped at 30 s) instead of that step. A retrying message holds the single worker, so later messages wait behind it.
  - **Worker safety:** an unexpected exception in the worker is logged at ERROR and the worker carries on. An `Error` (for example out of memory) is logged and rethrown.
  - **signal-service alerts** use a stable envelope `event_id` (`uuid5` of `signal-alert:<outbox row id>`), so a resend is deduped by the gateway.
  - **Host:** it is fixed to `https://api.telegram.org` and cannot be changed by env or properties. The token never appears in logs, exceptions or `toString`.

## UI
- **Alerts panel** (also a phone tab): the newest 50 alerts, prepended live and deduped by id (capped at 200).
  - It reloads on load and on reconnect.
  - Severity is shown as text. CRITICAL rows are red and say "CRITICAL".
- **Bell in the top bar:** counts unseen WARN and CRITICAL alerts. "Seen" is a per-device `localStorage` value, `vajra.alerts.lastSeenId`; if storage is unavailable it is kept in memory.
  - On a phone, the bell opens the Alerts tab, and the alerts count as seen only once the tab is showing.
  - On desktop, the bell scrolls to the panel.
  - On a first visit, existing WARN and CRITICAL alerts (at most 50) count as unseen once.

## Runbook: turn on Telegram (Pranshu)
1. In Telegram, open **@BotFather**, send `/newbot`, choose a name, and copy the **bot token**.
2. Open the new bot and send it any message, for example "hi".
3. On the laptop or VPS, read the token without echoing it, so it never lands in shell history, then ask Telegram for the chat id:
   ```
   read -rs TG_TOKEN && curl -s "https://api.telegram.org/bot${TG_TOKEN}/getUpdates"; unset TG_TOKEN
   ```
   Read `result[0].message.chat.id`. That number is the **chat id**.
4. Put both into the git-ignored `infra/compose/.env`. First check the file ends with a newline (lesson from 0030), then add:
   ```
   TELEGRAM_BOT_TOKEN='<token>'
   TELEGRAM_CHAT_ID=<chat id>
   ```
5. Recreate gateway-bff: `scripts/compose.sh up -d gateway-bff` on the laptop, or `scripts/compose-vps.sh up -d gateway-bff` on the VPS. The startup log must no longer say "Telegram alerts off".
6. To test, type `KILL` and then `RESUME` in the terminal. Two Telegram messages should arrive.

**Deploying this release:** run `kafka-init` **before** recreating core-service (`scripts/compose.sh run --rm kafka-init`, or the VPS equivalent), so that topic `alert.raised` exists.
Topic auto-create is off, and core's outbox stops a batch at the first failed send. If core writes its first alert before the topic exists, every later `order.updated`, `fill.created` and `position.updated` waits behind it, and the terminal's live data freezes until the topic is created.

## Demo (laptop, 2026-12-05)
- `kafka-init` created `alert.raised`, and core, signal, gateway and ui were rebuilt.
- **Risk watcher:** with no terminal involved, the watcher alone raised `KILL_SWITCH_KILL` (CRITICAL), `KILL_SWITCH_RESUME` and `LIMIT_BREACH` ("ORDER_SIZE_LIMIT: BUY 2 BTCUSD (PAPER)") from risk's own state.
- **Kafka path:** a `SIGNAL_EXPIRED` alert published from inside signal-service arrived in `GET /alerts` as `WARN signal SIGNAL_EXPIRED`.
- **WebSocket:** a listener received `alert` messages for KILL (CRITICAL) and RESUME (WARN) live.
- **Gateway restart:** the count stayed at 8 and nothing old was re-raised.
- **Telegram:** with no token set, the startup log says "Telegram alerts off". Sending is covered by the notifier tests against a local stub. No real Telegram call was made.
- **Session expiry seen during the demo:** the laptop slept between steps, so the Docker clock jumped and the 30 min idle timeout ended the session. This is not a code issue.

## Known limits and follow-ups
- **Lost rejections and events:** more than 50 rejections, or more than 20 kill-switch events, inside one 5 s poll means the older ones are not alerted.
- **Reconcile throttle:** a new reconcile mismatch inside the 10 min throttle shows only in the logs and audit until the window ends.
- **Late CRITICAL:** a CRITICAL can wait up to about 35 s behind a WARN retry that is in progress.
- **signal-service failure states:**
  - A failed `alert_outbox` row is visible only in the ERROR log.
  - If a send succeeds but `mark_published` then fails, the alert is sent again (at-least-once).
- **Auth alert transaction:** the `VENUE_AUTH_FAILED` alert joins any surrounding transaction. Today no Delta call runs inside one. A future change that wraps a Delta call in a transaction should use REQUIRES_NEW.
- **Message length:** venue error codes inside alert messages are not length-capped.
