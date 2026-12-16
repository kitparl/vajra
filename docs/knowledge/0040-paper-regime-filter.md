---
number: 0040
title: "Promoted regime filter in PAPER trading (Phase 6 slice 5)"
type: decision
created: 2026-12-16
status: current
---

# A promoted model may veto PAPER SMA entries

## Why

The gate in 0037 records approval on the laptop. The operator decides which immutable export to deploy. A registry change alone never starts inference on the VPS. The independent shadow book can keep observing another version. Drift remains monitoring only (0038).

## Rollout

1. Upgrade **core-service first**. SignalGenerated now carries optional-by-default bool `paper_only` at field 8. Older consumers ignore it. Verify `GET /api/v1/status` reports PAPER and keep both services in PAPER throughout activation. Let any earlier baseline signals drain before changing strategy configuration.
2. Upgrade research-service on the laptop. After the normal shadow gate and manual promotion, call `POST /api/v1/models/{id}/export-paper`. Unknown model returns 404. Non-paper status and a corrupt source artifact return 409. The response contains `bundle_path`, `manifest`, `manifest_sha256` and `model_version`. Export leaves the promotion record unchanged.
3. Copy both files from `research-artifacts/export-paper/sma_regime_filter-v<version>/` into `models/paper/` on the target. Create the folder as the operator before Docker mounts it. Keep the digest from the trusted **export response** separately. Hashing the deployed copy and trusting that value would accept a modified threshold. Each re-export can change the digest even for the same registry version.
4. Set `STRATEGY=sma_cross`, `TRADING_MODE=PAPER`, `PAPER_MODEL=enabled` and `PAPER_MODEL_MANIFEST_SHA256=<export digest>`. Set `PAPER_MODEL_HOST_DIR` only for a different path. Recreate signal-service with `scripts/compose.sh up -d --build --wait signal-service` locally or the VPS wrapper on the target. Alembic 0007 adds the decision audit and outbox flag. Both model directories are read-only inside the service.
5. Read `GET /api/v1/paper/summary` on signal-service (internal port 8091). Confirm enabled, loaded, version and digest. Counts cover this pin. `GET /api/v1/paper/decisions?limit=20` lists recent decisions across pins (default 50, maximum 200). These endpoints have no gateway proxy. A missing or incorrect pin leaves entries closed. Fix the configuration or bundle and recreate the service.

The pin binds the paper status, registry ID, version, threshold, features and model hash to the operator's choice. The loader verifies the exact manifest bytes, checks the strategy and loads hash-checked skops bytes. This assumes trusted export and deployment configuration. Offline inference cannot see later registry changes. No hot swap.

## Execution and audit

- A fresh SMA BUY while flat requests feature history through core's candle API. Drop the snapshot and any candles after the decision. Require the original decision candle. A valid probability at or above the threshold allows the signal. A lower score blocks it without an alert.
- Missing features, unreadable history or inference errors skip the BUY. The reason is recorded and PAPER_FILTER_ERROR is throttled to one WARN per 10 minutes per process. A startup load failure raises PAPER_MODEL_UNAVAILABLE. A database failure prevents publication when the audit cannot be stored.
- `signal.paper_decision` holds one verdict per strategy, symbol and candle. A successful allow and `signal.signal_log` insert commit together. Follow signal_id to the core order to check the actual result. ALLOW can still expire, be rejected by risk or fail to fill.
- SELL uses the normal short history regardless of model availability. Filtered-mode BUY and SELL keep `paper_only` through outbox retries. Core handles stale messages first. A fresh marked message outside PAPER is recorded as rejected with PAPER_ONLY_SIGNAL before any risk or venue call. Unmarked messages keep their previous behaviour.
- Shadow's virtual position and candle fills remain independent. Paper decisions and virtual trades need not line up. Fill comparisons, a terminal view and promotion beyond paper remain future work.

## Rollback

Set `PAPER_MODEL=disabled` and recreate signal-service to resume baseline SMA. Use `STRATEGY=none` to stop the strategy instead. Keep the upgraded producer, schema and consumer until pending rows and Kafka messages have drained or expired. An old producer or a schema downgrade can lose the outbox flag and an old core ignores the wire flag. Keep the audit history.
