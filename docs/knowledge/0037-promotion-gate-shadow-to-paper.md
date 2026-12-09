---
number: 0037
title: "Promotion gate: shadow to paper, manual promote, fixed criteria (Phase 6 slice 3)"
type: decision
created: 2026-12-09
status: current
---

# Promotion gate: shadow -> paper (Phase 6 slice 3)

## Why
CLAUDE.md rule 5: registry, then shadow, then paper, then small live. Slice 2 (0036) produces shadow evidence. Slice 3 adds the deterministic gate that decides whether that evidence is enough for `shadow -> paper`. Only this step is built; `paper -> live` is not.

## Decisions
- **Gate is a pure function** (`research_service/promotion_gate.py`): `evaluate(summary, model_name, model_version) -> GateReport`. No ML, no I/O, no risk config touched (rule 3).
- **Fixed criteria in code**, not config (YAGNI). They are first guesses, set before any real shadow data exists, so revisit them once data does:
  - `model_loaded`: signal-service has the model loaded.
  - `version_matches`: the evidence is for the registry version being promoted (old evidence can never promote a new version).
  - `enough_trades`: at least 30 closed trades in both the ALLOW and the BLOCK group.
  - `enough_days`: at least 14 days observed.
  - `allowed_not_negative`: ALLOW net P&L is not below 0.
  - `allowed_beats_blocked`: ALLOW net P&L **per trade** is greater than BLOCK per trade (totals would favour the bigger group).
  - `error_rate_ok`: error decisions are at most 5% of all decisions.
- **Promotion is manual.** `GET /api/v1/models/{id}/gate` reports; `POST /api/v1/models/{id}/promote` re-evaluates and only then moves `shadow -> paper`. Otherwise 409 with the failing report. Unknown model 404. Signal-service unreachable or not configured 503. Status never changes on a non-200.
- **Atomic and audited.** `ModelRegistry.promote_to_paper` does one conditional `UPDATE ... WHERE status = 'shadow'` plus an insert into `research.model_promotion` (model, from, to, full gate report) in one transaction. Of two concurrent calls exactly one wins (rule 6).
- **Evidence comes over HTTP** from signal-service's `GET /api/v1/shadow/summary` (rule 1: research never reads the `signal` schema). The summary gained `days_observed` and `counts.model_replaced`.
- **Follow-up from 0036 done:** at start-up signal-service marks open rows left by an older model version as `model_replaced` (alembic `0006`).

## Not built, on purpose
- **No gateway proxy or UI card.** research-service runs on the laptop only (0014); the gateway is on the VPS and cannot reach it. The gate is used from the laptop. A terminal button would need research on the VPS plus its own auth review.
- `paper -> live`, champion vs challenger and drift monitoring (slice 4).
- Comparing shadow P&L with real paper fills.

## Runbook (laptop)
1. Shadow runs for at least 14 days on the VPS (0036).
2. Make signal-service's internal port 8091 reachable from the laptop and set `SIGNAL_BASE_URL` in `infra/compose/.env`. signal-service publishes no port, so this needs a tunnel to the VPS container (for example SSH forwarding to the container's address, and `SIGNAL_BASE_URL=http://host.docker.internal:<local port>`). **This tunnel step was not tested here.**
3. `scripts/compose.sh --profile research up -d research-service`.
4. `curl localhost:8092/api/v1/models/<id>/gate` and read the checks.
5. If it passes and you agree: `curl -X POST localhost:8092/api/v1/models/<id>/promote`.
6. Registry status is now `paper`. Running the model in paper trading is a later slice.

## Follow-ups
- Tune the thresholds once real shadow data exists (the demo window had no SMA cross).
- A tested, scripted way for the laptop to reach signal-service.
- Slice 4: `paper -> live` gate, champion vs challenger, drift.
