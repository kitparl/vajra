---
number: 0038
title: "Drift monitoring for the regime filter: PSI against a training reference, alert only (Phase 6 slice 4)"
type: decision
created: 2026-12-16
status: current
---

# Drift monitoring for the regime filter (Phase 6 slice 4)

## Why
A model is only as good as the match between today's data and its training data. If the market moves into a regime the regime filter never saw, its ALLOW/BLOCK verdicts can quietly become noise while shadow P&L takes weeks to show it. Drift monitoring tells the operator early that the inputs no longer look like the training set.

## Decisions
- **Monitoring only.** Drift never blocks, delays or changes a signal, an order, a risk limit or a promotion (rules 3 and 5). It is not an input to the promotion gate (0037) in this slice.
- **Reference travels in the bundle (rule 1).** research-service builds a per-feature reference from the final training set (`research_service/drift_reference.py`), stores it in the registry `params.drift_reference`, and `export_bundle` writes it into `manifest.json`. signal-service never reads research tables and research never reads `signal.shadow_decision`.
- **Reference shape:** `{feature: {"edges": [9 floats], "expected": [10 floats]}}` for every name in `FEATURE_NAMES`. Edges are the interior deciles (0.1 ... 0.9) of the training values; `expected` is each bin's training proportion.
- **Bins are right-open** (`value < edge` goes to the lower bin, `numpy.searchsorted(..., side="right")`). Same rule on both sides, so a value on an edge is binned identically in training and live.
- **Metric: Population Stability Index** per feature, `sum((actual - expected) * ln(actual / expected))`, each proportion floored at `1e-4` (empty bins and constant training features do not divide by zero).
- **Window:** newest 200 shadow decisions of the loaded model version that stored features (`no_features` rows are ignored). Fewer than 200 gives `insufficient_data`: below a full window PSI noise on unchanged data (about chi2(9)/n per feature, ~0.18 at n=50) would raise false alerts almost every time (found in the final review).
- **Thresholds (conventional PSI bands, first guesses, not tuned):** `< 0.1` ok, `0.1 to 0.25` warn, `> 0.25` alert. Overall status is the worst feature status.
- **Alert:** `SHADOW_DRIFT`, WARN, only on overall `alert`, at most once per 24 h per process. The runner checks at most every 10 minutes, after the shadow step; a failing check is only logged and never reaches the signal step.
- **Old bundles keep working.** A manifest without `drift_reference` (or `null`) loads; drift status is `no_reference` and nothing alerts. A present but malformed reference (wrong counts, non-numbers, missing or extra feature) rejects the bundle, same as any other bad manifest field.
- **Jsonb key order:** Postgres `jsonb` does not keep object key order, so the reference's feature order is not meaningful; lookups are by name.

## Runbook
1. Models registered before this slice have no reference. Re-run the experiment (`POST /api/v1/experiments/regime-filter`) to register a new version with one, then export it (`POST /api/v1/models/{id}/export`) and restart signal-service with that bundle.
2. Read drift: `GET /api/v1/shadow/drift` on signal-service (internal port 8091, same reachability as `shadow/summary`). It returns `model`, `status`, `samples`, `window` and per-feature `{name, psi, status}`.
3. `alert` on one feature: look at what changed in the market for that input (for example volatility). Several features drifting: the model is likely out of its regime; do not promote it, and plan a retrain on newer data.

## Not built, on purpose
- `paper -> live` gate and champion vs challenger: both need a real paper run first.
- Feeding drift into the promotion gate, and automatic retraining triggers.
- A gateway proxy or terminal panel for drift (the endpoint is internal, like `shadow/summary`; a panel can be a follow-up).

## Follow-ups
- Tune the PSI thresholds and the window once real shadow data exists.
- Consider a drift check in the promotion gate once thresholds are trusted.
