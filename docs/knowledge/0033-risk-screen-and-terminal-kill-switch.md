---
number: 0033
title: Risk screen and the terminal kill-switch (Phase 5 slice 4)
type: decision
created: 2026-12-05
status: current
---

# Risk screen and the terminal kill-switch

The terminal can now halt and resume all trading, and it shows the risk state. risk-service still owns the kill-switch (CLAUDE.md rule 3). The gateway only forwards requests and audits them.

## gateway-bff (`api.KillSwitchWriteController`)
- **Routes:** `POST /api/v1/risk/kill` and `POST /api/v1/risk/resume`. Both need a session and CSRF.
- **Body:** `{reason?}`. It may be omitted, empty or `{}`.
  - When a body is present it must be a JSON object, and `reason` is its only allowed key.
  - A `reason` that is not a string (`123`, `true`) gives 400. `null` counts as no reason.
  - The body is capped at 16 KiB.
  - A POST with no body is accepted without checking `Content-Type`. Spring skips `consumes` when there is no body, and the emergency button must not fail on a header. CSRF is still required.
- **Reason sent to risk:** `"terminal (<username>): <reason or 'no reason given'>"`, trimmed and capped at 200 characters. The cap never splits an emoji (surrogate pair).
- **Upstream call:**
  - It uses risk's `POST /api/v1/kill-switch` and `/kill-switch/resume`, with the internal `RISK_API_TOKEN` bearer token.
  - The timeout is `vajra.upstream.risk-write-timeout` (default 15 s), longer than risk's own 1 s + 10 s wait on core. The UI waits 17 s for kill and resume.
  - Risk's `{halted, flattened, detail}` is passed through. A risk 4xx is passed through.
  - A risk 401/403, a 5xx, risk being down, or a timeout gives 503 `UPSTREAM_UNAVAILABLE upstream:"risk"`.
- **Audit:** `KILL_SWITCH_KILL` and `KILL_SWITCH_RESUME`, with `{username, reason, status, halted?, flattened?}`. A failed audit insert never changes the answer.
- **Shared code:** the write-request checks are shared with orders in `api.WriteRequests`: shape, size cap, audit-safe recording and capping. `RiskClient` has a write client again; it was removed in slice 3 while risk had no writes.

## UI
- **Kill switch button:** always shown and always enabled, even when the socket is down or the risk state is unknown, because the kill is a plain REST call. It is disabled only while its dialog is open.
  - While the shown state is halted, **Resume** is shown next to it. Kill stays reachable in case the shown state is stale. A repeated kill is safe at risk.
- **Dialog:** a native `<dialog>`.
  - Confirm works only when the typed text, trimmed and case-sensitive, is exactly `KILL` (or `RESUME`). A double click sends once.
  - Esc and Cancel never send. Esc is ignored while a request is in flight. If the browser closes the dialog anyway, it re-opens so the answer is not lost.
  - **The text follows risk's answer, never the button pressed:**
    - "Trading halted. Positions flattened."
    - "Trading halted. Flatten NOT confirmed — check positions.", in red with risk's detail
    - "Not halted — a later resume won. Press Kill again if needed."
    - "Trading resumed."
    - "Still halted — resume did not take effect."
    - On a 503: "Kill status unknown — risk unavailable. Retry." Retry is safe because risk's kill is idempotent.
  - The shown halted state is updated from risk's answer, never optimistically.
- **Order ticket:** while halted, Confirm and Retry are blocked, both on the buttons and inside `send()`. Risk also rejects orders while halted (`RISK_REJECTED HALTED`).
- **Risk panel:**
  - **Halted state:** shown as text with three states: "HALTED", "Trading active", or "Status unknown". "Status unknown" appears before the first answer and after any failed status call.
  - **Tables:** the last 20 kill-switch events, the limits (read-only), and the 50 newest rejections (scrollable on desktop).
  - **Refresh:** on load, on reconnect, every 30 s, and on `risk` messages (throttled to 2 s).
  - **Errors:** a risk 503 shows "risk unavailable" inline, ahead of any other error.

## Demo (laptop, 2026-12-05)
- **Through curl and nginx:**
  - kill without CSRF → 403
  - `{"reason":123}` → 400 `reason must be a string`
  - kill → `{halted:true, flattened:true, detail:"cancelled 0 orders, flatten orders 0"}`
  - a BUY while halted → `201 RISK_REJECTED HALTED`
  - risk's events show `KILL` / `FLATTEN` with reason `terminal (pranshu): slice 4 demo`
  - resume → `{halted:false, detail:"resumed"}`
  - the audit rows have exactly the allowed fields
  - with risk stopped, kill → 503
- **Headless Chromium:**
  - Focus lands on the confirmation input.
  - Typing `kill` keeps Confirm disabled, and `KILL` enables it.
  - The result reads "Trading halted. Positions flattened.", and the top bar then shows Resume and Kill switch.
  - Resume with `RESUME` → "Trading resumed.", and the Resume button goes away.
  - The phone Risk tab renders the panel.
- **Memory:** OK, 1446 MiB in total.
- **Laptop login:** the temporary demo password used for these checks is in `~/.vajra-demo-password` (mode 600, outside the repo). Its hash is in the git-ignored `.env`.

## Known limits and follow-ups
- **Stale risk message:** a stale live `risk` message can flip the shown state for up to about 12 s after a kill or resume. Risk still decides every order, and Kill stays reachable.
- **Resume while core is down:** risk answers 503 ("core unreachable; still halted"). The gateway maps every risk 5xx to 503 `UPSTREAM_UNAVAILABLE`, so the UI shows "Resume status unknown" rather than "still halted".
- **Shape rejections are not audited:** a 400 that never reaches risk leaves no audit row.
