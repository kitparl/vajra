---
number: 0032
title: Chart and order ticket (Phase 5 slice 3)
type: decision
created: 2026-11-28
status: current
---

# Chart and order ticket

The terminal can now place and cancel orders and shows a live chart with our own fills. Pranshu decided that **every order needs a confirmation step**.

## core-service
- `GET /api/v1/fills?symbol=&from=&to=` is read-only.
  - Newest first, at most 500 rows.
  - Each row is `{fillId, orderId, venue, symbol, side, size, price, fee, filledAt}`, with decimals as strings.
  - The query joins `fill`, `orders` and `instrument`, all of which are core tables.
  - `from >= to` or a missing parameter gives 400. An unknown symbol gives `[]`.
  - It returns **every venue** for a symbol, so the UI filters to the venue of the current mode.

## gateway-bff writes (`api.OrderWriteController`)
- **Routes:** only `POST /api/v1/orders` and `POST /api/v1/orders/{id}/cancel`. Both need a session and CSRF. The gateway adds no order logic and never sets the venue.
- **Idempotency key:** `Idempotency-Key` must be a canonical 36-character UUID. It is forwarded exactly as received. A missing, short-form or non-UUID key gives 400, and core is never called.
- **Body checks** (shape only; values are left to core and risk):
  - It must be a JSON object containing only `symbol, side, type, size, limitPrice, timeInForce, reduceOnly`.
  - These give 400: a `venue` or any unknown key, a duplicate key, a non-scalar value, or trailing tokens.
  - A body over 16 KiB gives 413.
  - `Content-Type` must be `application/json`, otherwise 415.
  - The **raw validated body string** is forwarded byte for byte, so a price is never rounded by re-serialisation.
- **Cancel** takes no body and needs no Content-Type. Angular sends `null`.
- **Responses and timeout:**
  - core's 201 (new) and 200 (same key, existing order), and its 400, 404 and 409, pass through unchanged.
  - Down, 5xx or 401/403 gives 503 `UPSTREAM_UNAVAILABLE`.
  - **Write timeout is 10 s** (`vajra.upstream.write-timeout`), because a place on testnet does a risk call plus a venue call. Reads stay at 3 s.
  - The gateway never retries a write.
- **Audit** (`gateway.audit_event`):
  - `ORDER_SUBMIT`: `{username, idempotencyKey, symbol, side, type, size, status, orderId?, state?}`
  - `ORDER_CANCEL`: `{username, orderId, status, state?}`
  - Nothing else from the body is stored, and never `limitPrice`. The `symbol`, `side`, `type` and `size` values are capped at 32 characters.
  - The row is written after core answers, including on 503.
  - A failed audit insert is logged at ERROR and **never changes the HTTP answer**. Otherwise a placed order could look failed and be placed again.

## UI
- **Chart** (`lightweight-charts@5.2.1`, pinned exactly, Apache-2.0):
  - The built-in attribution logo is kept, plus `ui/THIRD_PARTY_NOTICES.md`.
  - It shows 1-minute candles for the last 24 h of the symbol selected in the watchlist.
  - It refetches on reconnect and every 60 s.
  - The last candle updates from `quote` messages using **the quote's own time** (`venueTime`, else `receivedAt`). Quotes older than the last bar, or for another symbol, are ignored.
  - On a symbol switch the chart clears immediately, and a stale load is dropped by a sequence check.
  - The SMA overlay defaults to period 20 (allowed 2–200).
  - Fill markers are ▲ BUY and ▼ SELL, built from `/fills` plus live `fill` messages, only for the venue of the current mode. UNKNOWN shows no markers.
  - `Number()` is used for drawing only. No money value is computed for display.
  - **Sizing:** the drawing box is `clamp(320px, 55vh, 560px)`, or 360 px on phones. An unbounded host made autoSize grow the chart forever (a ResizeObserver loop), which was found only in a real browser.
  - **Locale:** `navigator.language` is used only if `Intl` accepts it, with `en-IN` as the fallback. An odd system locale (`en-US@posix`) made the tick formatter throw on every redraw.
- **Order ticket and confirmation:**
  - **Inputs:** symbol from the watchlist, side, MARKET or LIMIT, size (an integer ≥ 1), limit price (`^\d+(\.\d+)?$`, > 0, sent exactly as typed) and reduce-only. Validation is a pure function.
  - **Review:** opens a confirmation with an exact summary, such as `SELL 1 BTCUSD MARKET · PAPER` or `BUY 1 BTCUSD LIMIT @ 59000.5 · PAPER · reduce-only`. The form is a disabled fieldset while the confirmation is open, and the symbol is locked.
  - **Key lifecycle:**
    - One `crypto.randomUUID()` is created per opened confirmation.
    - The key is kept across retries.
    - It is dropped on Back, after a definitive answer (201, 200 or 4xx), or when the mode changes to a different known mode.
  - **Mode rule:**
    - Confirm and Retry work only while the socket is live and the live mode is known **and equal to the mode the confirmation was opened under**. `send()` enforces this too.
    - **After core recovers**, the mode stays UNKNOWN until a fresh `/session` load has finished. A session mode cached from before a core restart could otherwise show PAPER for up to 15 s while core already runs TESTNET.
    - A switch to UNKNOWN only disables the buttons, and the key is kept.
    - A switch PAPER→TESTNET closes the confirmation with "Mode changed (A → B). Order not sent — review it again." If a request is in flight, this waits until it finishes.
  - **503 or client timeout (12 s):** shows "Status unknown — core unavailable. Retry is safe (same order, no duplicate). Check orders before placing a new one."
    - There is **no Back** button here, only **Retry** and **"Discard — I checked orders"**.
    - Retry sends the **same body and same key**, so core returns the existing order (200) if the first try actually landed.
    - Discard drops the key, but "Check orders before placing again." stays on screen until the next definitive result.
  - **Result:** shows core's state and **the venue core used**, for example "FILLED · PAPER". If that venue differs from the one the confirmation showed, a warning reads "Warning: order went to X, not Y."
  - **Errors:** 4xx messages go through the shared `classifyWriteError`, which uses the gateway's `detail` when present, otherwise the `error` field. A non-JSON 4xx shows "Rejected (HTTP n)".
- **Cancel:** shown only for `ACKED`, `PARTIALLY_FILLED` and `CANCEL_REQUESTED`, with its own confirmation ("Cancel order …?"). A 409 shows core's message inline.

## Demo (laptop, 2026-11-28)
- **Through the gateway (curl):**
  - A PAPER BUY MARKET gave 201 FILLED. The same key again gave 200 with the same order id, and no second order.
  - The WebSocket showed NEW → APPROVED → SENT → ACKED → FILLED, then the fill. `/fills` listed it.
  - Rejections, each with no core call:
    - no CSRF: 403
    - `venue` in the body: 400 `unknown field: venue`
    - no key: 400
  - `size: 0` went to core and came back 400 `size must be greater than or equal to 1`.
  - A LIMIT BUY at 30000 was ACKED. Cancel gave 200 CANCELLED, and a second cancel gave 409 `order is CANCELLED and cannot be cancelled`.
  - The audit rows hold exactly the allowed fields, with no `limitPrice`.
  - With core stopped, a place gave 503.
- **Real browser** (headless Chromium through nginx, at 1440×900 and 390×844):
  - Login worked, and the chart drew candles, the SMA, BUY/SELL markers and the attribution logo.
  - The ticket summaries were exactly "BUY 1 BTCUSD MARKET · PAPER" and "SELL 1 BTCUSD MARKET · PAPER". Both were confirmed and FILLED, and the position returned to its starting size.
  - After the sizing and locale fixes the console showed no errors, except the expected 401 from the pre-login session check.
- **Memory:** OK, 1309 MiB in total.

## Known limits and follow-ups
- **Body cap:** the 16 KiB cap is checked after Spring reads the body into memory. It needs a logged-in session to abuse.
- **Mode change after status unknown:** if the mode changes after a "status unknown" result, the key is dropped, and the user is told to check orders before placing again. A new key could then create a second order if the first did land.
- **Session reload failure:** if the `/session` reload after a core recovery fails with something other than 401 (for example a timeout), the old mode is treated as fresh. The socket-live gate covers the usual case, a gateway outage.
- **Double cancel:** the orders row and the order detail each have a Cancel button. Two cancels for one order are possible, but core makes this harmless.
- **Rejections and audit:** shape rejections (400 before core) are not audited.
- **Minor:**
  - There is no index on `fill.at`.
  - `FillView` lives in `api` but is returned by an `oms` repository.
  - A garbage `venueTime` does not fall back to `receivedAt`.
