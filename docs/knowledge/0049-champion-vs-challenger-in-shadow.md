---
number: 0049
title: "Champion vs challenger: two shadow models on the same trades"
type: decision
created: 2026-12-25
status: current
---

# Champion vs challenger in shadow

## Why
Shadow ran one model, so loading a new one stopped the current one collecting evidence for the gate (0037). v3 had 13 of the 30 ALLOW trades it needs. The registry had no real challenger either: v1 and v3 gave identical probabilities on 102 stored decisions, and v2 had the same data and settings.

## Decisions
- **The champion is the current shadow model (`SHADOW_MODEL`), the challenger is a second one (`CHALLENGER_MODEL`, default disabled).** Each has its own `ShadowBook`. Rows were already keyed by model version, so there is no migration.
- **This is a comparison in shadow only.** Neither model changes signals or orders. 0006 describes a challenger on paper next to a live model; there is no live model yet.
- **Only trades closed for both models count.** Both books open and close the same virtual trades, so P&L can differ only where one says ALLOW and the other BLOCK.
- **Verdict** (`GET /api/v1/shadow/comparison`, internal port):
  - `not_enough_data` until 14 days since the first shared trade **and** 30 disagreements. Both are first guesses.
  - `challenger_better` or `champion_better` only when the average difference per disagreement is more than 2 standard errors from zero, otherwise `no_clear_difference`. Without this a few lucky trades would look like a win.
- **Nothing swaps by itself.** The promotion gate is unchanged and judges the champion only.
- **The challenger must be the same kind of model, another version, and needs a loaded champion.** Otherwise it is refused with a reason.
- **A failing challenger never touches the champion or trading.** It uses the existing alert codes with "challenger" in the text, with its own 10-minute throttle.
- `/shadow/decisions` leaves out the challenger's rows, so the terminal does not show every trade twice. With the challenger switched off its old rows are listed again.

## First challenger: v4
Same recipe as v3, trained on 2026-11-25 to 2026-12-25 (517 samples). The question it answers: does fresher training data help?

| Walk-forward, out of sample | v3 | v4 |
|---|---|---|
| Baseline SMA net | −157.68 | −107.80 |
| Filtered net | −26.26 | −19.06 |
| ROC AUC | 0.609 | 0.591 |

The two columns cover different 60-day periods, so they do not show which model is better. Both still lose money after fees. On v3's 103 stored decisions v4 gave another verdict on 30 (ALLOW 34 against 14). v4 was trained on most of that period, so this only shows that the models differ.

## Check on the real stack (laptop, 2026-12-25)
Since 08:30 UTC v3 and v4 run side by side. Both loaded, v3 kept its 103 decisions, no alert, signal-service at 159 MiB of 256. The first shared BUY came at 08:46 UTC: v3 said BLOCK, v4 said ALLOW.

## Runbook
- **Start a challenger:** train (`POST /api/v1/experiments/regime-filter`), export (`POST /api/v1/models/{id}/export`), set `CHALLENGER_MODEL=enabled` and `CHALLENGER_MODEL_HOST_DIR` in `infra/compose/.env`, then recreate signal-service while the paper position is 0. Its evidence starts at its first tick.
- **Make it the champion:** swap the two folders in `.env` and recreate. Both keep their rows, so the gate then reads the new champion's evidence from its own first day.
- **Check:** both models show `loaded: true` in `/api/v1/shadow/comparison`.

## Limits
- Downtime is caught up for at most 7 days (0043).
- An open trade of a challenger that fails to load at start-up becomes `model_replaced`; its closed trades stay.
- Results are for virtual fills, not paper fills.
- Looking at the verdict every day and stopping at the first win makes a lucky win more likely than the 2 standard errors suggest.
- No terminal panel yet.
