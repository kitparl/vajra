---
number: 0035
title: "Regime filter: meta-labeling, purged walk-forward and the model registry (Phase 6 slice 1)"
type: decision
created: 2026-12-06
status: current
---

# Regime filter: meta-labeling, purged walk-forward and the model registry (Phase 6 slice 1)

## Why
Phase 4 (0028) showed that SMA 20/60 on 1-minute BTCUSD loses money mainly through fees and whipsaw. Phase 6 starts the learning loop (0006) with the smallest model that attacks this: a **regime filter** that decides, at each SMA entry, whether the trade is worth taking.

Slice 1 runs on the **laptop only**, inside research-service. Nothing touches the live path. Shadow (slice 2), the promotion gate (slice 3) and drift monitoring (slice 4) come later.

## Method
- **Meta-labeling.**
  - A sample is an SMA BUY decision taken while flat, exactly as `SmaCross.decide` produces it.
  - Label = 1 when the trade the backtester opens there has **net P&L > 0 after fees**.
  - The filter can only **block entries**. It never creates a trade and never blocks an exit.
- **Features** (`vajra_strategies.features.entry_features`): pure, using only closed candles up to the decision candle.
  - `ret_15/60/240`, `vol_15/60`, `efficiency_60`, `sma_gap`, `slow_slope_15`, `range_60`, `hour_utc`
  - A decision needs `history_needed(slow) = max(240, slow+15) + 1` candles, otherwise there are no features.
  - A test pins "no lookahead": changing any later candle does not change the features.
- **Labels** come from the same backtester (`run_backtest`), never from a separate replay. `Trade.decision_time` links each trade to its decision candle.
- **Purged walk-forward.**
  - Train on 30 days, test on the next 7, rolling by 7. A final partial window of at least 1 day is allowed.
  - Purge: a training sample is used only if its trade exited before the test window starts. `closed_at_end` samples (truncated labels) are never trained on.
  - A fold needs at least 100 training samples and both classes, otherwise it is skipped and recorded.
- **Model:** scikit-learn `HistGradientBoostingClassifier(class_weight='balanced', random_state=7)`, threshold 0.5, one fixed configuration. Pinned: scikit-learn 1.9.1, joblib 1.6.0, threadpoolctl 3.8.0.
- **Evaluation, out-of-sample only.**
  - The backtester runs twice over the full range: baseline, and filtered with an `entry_filter` hook.
  - At each entry, the filtered run computes features on the fly and asks the **fold model whose test window contains that decision**. Entries with no fold model are allowed and counted as `allowed_no_model`.
  - Metrics count only decisions on or after `eval_start` (range start + 30 days). Drawdown is on closed-trade P&L.
- **Final model:** trained on the last 30 days. It becomes the registry candidate. Its quality is the walk-forward result, never its in-sample fit.

## Registry and experiment log
- `research.experiment` records **every** run, failed ones included: params, metrics, folds, status, reason and code hash (git HEAD and dirty flag, plus sha256 of the `vajra_strategies` and `research_service` sources; inside the container git is `unknown`, so the source hashes are the real fingerprint). This is the guard against picking the best of many unrecorded tries.
- `research.model_version` records each model: name `sma_regime_filter`, a version that increases per name (under a Postgres advisory lock), training range, features, params, threshold, artifact path and sha256, and status `candidate`.
- Artifacts are joblib files in the git-ignored `research-artifacts/` folder, bind-mounted into research-service at `/artifacts`. Loading hashes the bytes first and loads only if the sha256 matches.
- If the model write fails, the original error and traceback are logged, and the experiment is re-recorded as `failed` with `model_registration_failed: <error class>`. This happened on the first real run (the container could not write `/artifacts`), and the failure was recorded correctly. The compose bind mount fixed it.
- API (laptop): `POST /api/v1/experiments/regime-filter`, `GET /api/v1/experiments[/{id}]`, `GET /api/v1/models[/{id}]`.

## First real result (BTCUSD testnet, 2026-09-07 → 2026-12-06)
Out-of-sample period: 60 days, from 2026-10-07. 9 folds, none skipped. 1,593 samples (2 without features, 1 `closed_at_end`).

| | Baseline SMA | Filtered SMA |
|---|---|---|
| Trades | 1,066 | 138 (931 blocked) |
| Gross P&L | −82.27 | −16.81 |
| Fees | 75.42 | 9.45 |
| Net P&L | **−157.68** | **−26.26** |
| Max drawdown (closed) | 162.86 | 28.21 |
| Win rate | 15.4% | 20.3% |

Classifier (out-of-sample): ROC AUC 0.609, precision 0.204, recall 0.171, base rate 0.154. The final model (v1) trained on 600 samples from 2026-11-06 to 2026-12-06.

**Reading it honestly:**
- The filter cut net losses by about 83%, mostly by trading about 87% less. Fees fell from 75 to 9.
- The win rate rose from 15.4% to 20.3%, and AUC 0.61 is a weak but real signal above chance.
- **The filtered strategy still loses money.** The filter makes a bad strategy less bad; it does not make it profitable. Gross P&L is negative even before fees.

**Reproducibility:** the same request run again gave identical metrics and registered v2. The v1 and v2 artifacts are byte-identical (same sha256).

## Follow-ups
- **Artifact format before the VPS:** joblib is pickle. That is acceptable for our own files on the laptop with the hash check, but slice 2 must revisit it before any model reaches the VPS.
- **Shadow needs history:** live shadow must pass at least `history_needed(slow)` closed candles, or the filter has no features. The live decide slice is shorter today.
- **The strategy itself is the bigger problem:** before or alongside slice 2, consider improving the base strategy or the features, since a filter cannot create edge that is not there.
- **Artifact path:** `artifact_path` stores the container path (`/artifacts/...`). Slice 2 should store the file name and resolve it against its own `artifacts_dir`.
- **Fresh Linux host:** if `research-artifacts/` does not exist, Docker creates it as root and the container cannot write. Create the folder first.
- **Artifact names after a DB reset:** versions restart at v1 and would overwrite an old file of the same name.
- **Gap rule with a large `slow`:** for `slow > 225` the gap check does not cover the whole slow-slope window. The default `slow=60` is unaffected.
- `threadpool_limits` is process-wide, and concurrent version numbering is untested.
