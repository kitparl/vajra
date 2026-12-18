---
number: 0041
title: "Terminal view of drift and the paper filter (Phase 6 slice 6)"
type: decision
created: 2026-12-17
status: current
---

# Terminal view of drift and the paper filter (Phase 6 slice 6)

## Why
Drift (0038) and the paper regime filter (0040) only exposed internal signal-service endpoints. On the VPS, reading them needed a tunnel. The next weeks are about collecting paper and shadow data, so the operator needs to see both in the terminal. This builds on 0038 ("a panel can be a follow-up") and 0040 ("these endpoints have no gateway proxy").

Pranshu let Claude Code pick this slice (2026-12-17). Phase 7 waits until Phase 6 is stable (0010), and the remaining Phase 6 items (champion vs challenger, `paper -> live`) need real paper data first.

## Decisions
- **Gateway: three read-only passthroughs** behind login, same as the shadow routes:
  - `GET /api/v1/shadow/drift`
  - `GET /api/v1/paper/summary`
  - `GET /api/v1/paper/decisions[?limit=N]`
  
  Bodies stay `JsonNode`. Signal-service down gives 503 `UPSTREAM_UNAVAILABLE`, and upstream errors such as a 422 on a bad limit pass through. No write route: nothing here can change a signal, order, limit or model (rules 2 and 3).
- **Same Shadow panel, two new sections:**
  - "Drift": status, `samples/window`, and a per-feature PSI table when there are features.
  - "Paper filter": model, version, threshold, the first 12 characters of the pin, verdict counts, and the newest 20 decisions.
  
  The panel name, the grid and the lazy chunk are unchanged.
- **Independent loading.** `ShadowService` loads shadow, drift and paper separately. One failing source, such as an older signal-service without paper routes, shows "... unavailable" in its own section and never hides the others. Drift and paper render even when shadow is off.
- **Bundle budget:** the new UI code is in the lazy shadow chunk (5.07 to 8.19 kB). The initial bundle grew only by the three `ApiService` methods (498.50 to 498.89 kB). **Only about 1.1 kB is left before the 500 kB warning**, so the next UI feature should plan for that (lazy-load, or revisit the budget deliberately).

## Not built, on purpose
- No actions from the panel (no export, promote, enable or disable). Those stay laptop or operator steps (0037, 0040).
- No comparison of paper verdicts with shadow outcomes or real fills (needs data first).
- No drift or paper alerts beyond the existing `SHADOW_DRIFT`, `PAPER_*` codes.
