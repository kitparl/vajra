---
number: 0054
title: "Terminal Trials panel: momentum trial and champion vs challenger"
type: decision
created: 2026-12-26
status: current
---

# Terminal Trials panel

## Why
Two trials run on their own: the momentum paper trial (0053) and champion against challenger (0049). Both were only on signal-service's internal port. The operator needs to see how far each one is, and whether a day went missing.

## Decisions
- **Own panel, not part of Shadow.** Shadow already has four parts, and momentum is not a shadow model.
- **Read-only.** Three gateway GETs behind login: `/api/v1/shadow/comparison`, `/api/v1/momentum/summary`, `/api/v1/momentum/decisions?symbol=&limit=`.
- **The production score is not shown.** It comes from research-service, which runs on the laptop only. The `forward` command (0053) stays its one source, and the panel says that paper P&L is not evidence of profit.
- **The trial period is in one place:** `vajra_strategies/trials.py`, used by signal-service and by research-service's verdict.
- **signal-service works out the missing days** (`momentum_api.py`), because it has the clock and all decisions. A day is due 30 minutes after it closes (06:00 IST). A `SKIPPED` day is decided, so it is not missing.
- **Off and refused are different.** `enabled: false` is the switch in `.env`; `enabled: true, running: false` comes with the reason.

## Lessons
- **Three lazy chunks change how Angular builds.** From three on, the CLI merges chunks in an extra step. That moved the raw initial bundle from 499.7 to 506.3 kB, above the 500 kB warning, while the compressed size went down by about 0.85 kB. The build script sets `NG_BUILD_OPTIMIZE_CHUNKS=false`, which keeps the layout as it was. Before removing it, look at the compressed size too.
- **Only 0.3 kB is left in the initial bundle.** Every new `ApiService` method counts, also for a lazy panel. The next UI feature must first free space (for example move the calls only lazy panels use into those panels) or change the budget on purpose.
- **A test must not wait a fixed time for a lazy panel.** With a second lazy panel, the 50 ms wait in the shell test failed once. It now waits for the condition.

## Checked (2026-12-26)
- Built terminal in a browser at 1512 and 390 px with data captured from the real signal-service: running, off, refused, skipped, missing days, unavailable. The phone tab row scrolls and the page does not get wider.
- Main stack: summary shows running, 1 of 182 days, nothing missing; the three routes answer 401 without login.

## Limits
- A decision that comes late looks the same as one on time; the table does not show the hour.
- If a laptop sleeps past midnight UTC, the warning shows until signal-service has caught up.
