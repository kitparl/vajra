---
number: 0036
title: "Shadow mode for the regime filter: export bundle, virtual book, Shadow panel (Phase 6 slice 2)"
type: decision
created: 2026-12-06
status: current
---

# Shadow mode for the regime filter (Phase 6 slice 2)

## Why
CLAUDE.md rule 5: a model reaches live only through registry, then **shadow**, then paper, then small live. Slice 1 (0035) registered `sma_regime_filter` as a `candidate`. Slice 2 runs it in shadow next to the live SMA strategy.

At each SMA entry, the model writes down whether it **would** have blocked the trade. It never changes a signal or an order. The output is the evidence for slice 3's gate: on new data, what was the P&L of the trades the model would have blocked, and of the ones it would have allowed?

Pranshu's choices:
- Build the pipeline first and improve the model later.
- A terminal Shadow panel, not a laptop report and not Telegram.
- Outcomes measured from candles with the backtester's rules, not from real paper fills, so shadow numbers are comparable with slice 1.

## How it works
1. **Export (laptop).** `POST /api/v1/models/{id}/export` on research-service:
   - Loads the artifact through the hash check.
   - Writes `research-artifacts/export/<name>-v<version>/` with `model.skops` and `manifest.json`. The manifest holds name, version, the model sha256, features, threshold, fast, slow, symbol, the cost parameters, the training range and the source artifact hash.
   - Moves the registry status `candidate → shadow`.
   - Only `candidate` or `shadow` can be exported, otherwise 409. Re-export rewrites the bundle.
2. **Model format.** skops 0.13.0, loaded with an explicit trusted-types list of 5 scikit-learn internals. Unknown types are refused, so a tampered file cannot run code.
   - signal-service accepts **only** `model.skops`, never pickle.
   - It hashes the bytes first and loads from those same bytes.
3. **Load (signal-service).** At start-up, when `SHADOW_MODEL=enabled`:
   - It reads `/models/shadow` (a read-only bind mount) and checks the sha256, that `fast`/`slow`/symbol equal the running strategy, and that the features equal `FEATURE_NAMES`.
   - Any failure turns shadow **off**. Trading is unchanged, health stays OK, and one WARN alert `SHADOW_MODEL_UNAVAILABLE` (source `signal`) is raised per start.
4. **Virtual book.** After the real signal step of every tick, the shadow step runs inside `try/except`. It makes its own core candle call: `history_needed(slow) + 8` candles, or up to 24 h when recovering an open row after a restart (superseded by: 0043, up to 7 days, also while flat).
   - It enters on `SmaCross.decide(closed, 0) == "BUY"` while virtually flat, and exits on `decide(closed, 1) == "SELL"`. It is independent of core's real position, so risk rejections or the kill switch do not distort it.
   - Fills use the shared `vajra_strategies.fills` rule, the same one `run_backtest` uses: next-candle open with slippage, a fee per leg, and the cost parameters from the manifest.
   - A test pins exact equality with `run_backtest` trades.
   - Rows go to `signal.shadow_decision` (alembic `0005`) with status `open | closed | no_features | error`. Rows are unique per model, version, symbol and decision candle, and at most one row is open.
   - `no_features` rows are recorded so skips are counted. `signal_id` links to the real BUY signal when one exists for the same candle.
   - A shadow failure is logged and raises `SHADOW_ERROR`, at most once per 10 minutes.
5. **Read path.**
   - signal-service serves `GET /api/v1/shadow/summary` and `GET /api/v1/shadow/decisions?limit=` on internal port 8091.
   - gateway-bff proxies both behind login (`SIGNAL_BASE_URL`).
   - The terminal's **Shadow** panel polls every 60 s and shows the model and version, ALLOW / BLOCK / all (trades, net P&L, win %), the counts and the newest 20 decisions. If a refresh fails, a banner says the data is stale.

## Key decisions
- **The real signal step never waits on shadow.** The first design widened the signal's candle fetch for shadow history. The task review found that a failing wide fetch after a restart could skip real signals indefinitely. Now the signal step fetches exactly the old window, and shadow makes a second, separate call afterwards. Cost: one extra core call per tick.
- **The SELL check includes the entry candle**, exactly like `run_backtest`.
- **signal-service memory limit stays 256m.** With scikit-learn loaded it measured 159 MiB (62%). `check-memory.sh` was OK, with 1,387 MiB used in total.
- **The UI loads the panel lazily.** The panel is loaded with a dynamic import, which keeps the initial bundle at 498.5 kB, under the 500 kB budget. `@defer` was tried and made the bundle larger.

## Runbook: deploy a model to shadow
On the VPS the folder is `/opt/vajra/models/shadow/<name>-v<version>`, and the change is applied with `deploy.sh` (0047).

1. **Export.** On the laptop, `POST http://127.0.0.1:8092/api/v1/models/<id>/export`.
2. **Copy.** First create the folder as your own user: `mkdir -p ~/vajra/models/shadow` on the VPS. Otherwise Docker creates it as root and scp fails. Then copy `research-artifacts/export/<name>-v<version>/` (both files) into `models/shadow/` on the target machine. On the VPS that is `~/vajra/models/shadow`, copied with scp over Tailscale. `models/` is git-ignored.
3. **Enable.** Set `SHADOW_MODEL=enabled` in that machine's `.env`. Set `SHADOW_MODEL_HOST_DIR` if the folder is elsewhere.
4. **Recreate signal-service.** Use `scripts/compose.sh up -d signal-service`, or `compose-vps.sh` on the VPS. The panel should show `<name> v<version>`.
5. **Swap models.** Copy the new bundle and recreate signal-service. There is no hot-swap, so "which model ran when" stays unambiguous.

## Demo (laptop, 2026-12-06)
- **Export:** v1 was exported (status `shadow`). The gateway summary showed `loaded: true`, v1.
- **Tamper test:** one byte of `model.skops` was flipped.
  - The summary showed `loaded: false`, "model sha256 does not match manifest".
  - `SHADOW_MODEL_UNAVAILABLE` arrived in the alert centre.
  - Health stayed OK and the runner kept ticking.
  - The good bundle was then restored.

## Follow-ups
- **Old open rows:** a row left `open` by an old model version stays open after a new version is deployed. Mark it `model_replaced` in slice 3.
- **Missed BUYs after a restart:** catch-up checks only the newest candle for a BUY, so a cross during an outage is not recorded. Superseded by: 0043
- **Exponent form:** money values are `str(Decimal)` and can appear as `0E-8`. The UI parses them as numbers.
- **Stuck placeholder:** a failed lazy chunk load leaves "Loading shadow…" on screen.
- **Bundle headroom:** the UI initial bundle has only about 1.5 kB left under its budget.
- **Real fills:** real-fill comparison waits for slice 3 (paper with the gate).
