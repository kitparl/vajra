# Knowledge base

High-level design, service responsibilities, important flows, strategies, concepts and learnings for the project. Committed with the code.

## Rules
- Files are named `NNNN-slug.md` with the **next free number**. Numbers are sequential, never reused, never renumbered, so reading in order = reading in the order things were learned.
- Every new design decision, flow, strategy, concept or lesson becomes a **new file**. Old files are only corrected or marked `Superseded by: NNNN`.
- Add the new file to the index below in the same change.
- Frontmatter: `number`, `title`, `type` (design | service | flow | strategy | concept | learning | decision), `created`, `status` (current | superseded).

## Index
| # | Title | Type |
|---|---|---|
| 0001 | Project overview | design |
| 0002 | Tech stack and versions | decision |
| 0003 | Architecture and data ownership | design |
| 0004 | Service responsibilities | service |
| 0005 | Trade lifecycle flow | flow |
| 0006 | Self-learning loop | design |
| 0007 | Exchange connector design (Delta first) | design |
| 0008 | UI design direction | design |
| 0009 | Backtesting and learning pitfalls | learning |
| 0010 | Build phases and roadmap | design |
| 0011 | Backend uses only Java and Python (no NestJS) | decision |
| 0012 | Repository layout (monorepo) | decision |
| 0013 | Service folder names (Sanskrit) | decision |
| 0014 | Deployment split - live path on VPS, research on laptop | decision |
| 0015 | Topic folders get a number prefix | decision |
| 0016 | Database roles, schemas and migrations (Phase 1) | design |
| 0017 | Contracts pipeline (Protobuf, buf, code generation) | design |
| 0018 | Phase 1 build decisions, versions and memory measurements | decision |
| 0019 | Lessons from LifeOS (same VPS) | learning |
| 0020 | Every release doc gets its own version | decision |
| 0021 | Task type decides the version bump, plus commit message rule | decision |
| 0022 | Market data by REST polling from Delta testnet (Phase 2 slice 1) | decision |
| 0023 | Order management and paper trading in brahma (Phase 2 slice 2) | decision |
| 0024 | Risk gate and kill-switch (maryada + brahma, Phase 2 slice 3) | decision |
| 0025 | Role names in code, Sanskrit only in folder names | decision |
| 0026 | Heartbeat strategy and the Kafka signal path (Phase 2 slice 4) | decision |
| 0027 | Delta testnet trading and reconciliation (Phase 2 slice 5) | decision |
| 0028 | SMA-cross strategy, shared decision code and the backtester (Phase 4) | decision |
| 0029 | Incident: Kafka lost its topics and old heartbeat signals became paper orders | learning |
| 0030 | Terminal access over Tailscale, gateway login and consumer-side signal age (Phase 5 slices 0 and 1) | decision |
| 0031 | Read screens and the live stream: gateway reads, WebSocket, Kafka fan-out (Phase 5 slice 2) | decision |
| 0032 | Chart and order ticket: fills endpoint, gateway writes, confirm step, idempotency key (Phase 5 slice 3) | decision |
| 0033 | Risk screen and the terminal kill-switch: typed KILL, truthful results, kill always reachable (Phase 5 slice 4) | decision |
| 0034 | Alerts, alert centre and Telegram: alert.raised, outboxes, risk watcher, grouping (Phase 5 slice 5) | decision |
| 0035 | Regime filter: meta-labeling, purged walk-forward and the model registry (Phase 6 slice 1) | decision |
| 0036 | Shadow mode for the regime filter: export bundle, virtual book, Shadow panel (Phase 6 slice 2) | decision |
| 0037 | Promotion gate: shadow to paper, manual promote, fixed criteria (Phase 6 slice 3) | decision |
| 0038 | Drift monitoring for the regime filter: PSI against a training reference, alert only (Phase 6 slice 4) | decision |
| 0039 | AGENTS.md: other coding agents (Codex) follow CLAUDE.md | decision |
| 0040 | Promoted regime filter in PAPER trading, pinned export and entry audit (Phase 6 slice 5) | decision |
| 0041 | Terminal view of drift and the paper filter (Phase 6 slice 6) | decision |
| 0042 | Slow risk answers rejected paper orders: 2 s read timeout and an alert | learning |
| 0043 | Shadow catches up on entries missed during downtime | learning |
| 0044 | Versioned images, amd64 builds and log rotation (VPS deploy part 1) | decision |
| 0045 | Release, preflight, deploy and rollback on the VPS (VPS deploy part 2) | decision |
| 0046 | Daily database backup, copy off the VPS and restore (VPS deploy part 3) | decision |
| 0047 | Runbook: first PAPER deploy on the VPS, daily care and emergencies (VPS deploy part 4) | design |
| 0048 | A missed SELL now closes the long late instead of waiting for the next cross | learning |
| 0049 | Champion vs challenger: two shadow models on the same trades | decision |
| 0050 | Production candle history for strategy research (Strategy Lab part 1) | decision |
| 0051 | Strategy Lab part 2: seven tries compared, none passed | decision |
| 0052 | Momentum on long history: long only passes, narrowly | decision |
| 0053 | Momentum paper trial: daily orders on ETH, score on production prices | decision |
| 0054 | Terminal Trials panel: momentum trial and champion vs challenger | decision |
| 0055 | Second exchange: Deribit testnet for data and paper orders | decision |
| 0056 | Paper versus backtest report: is SMA fit for real money? | decision |
| 0057 | Daily loss limit: risk-service halts trading at 10 USD | decision |
| 0058 | A SELL that core or risk refused is sent again | learning |
| 0059 | Total position limit: 150 USD over all symbols, unfilled orders included | decision |
| 0060 | Stop loss: every position is closed 10% beyond its average entry | decision |

## Hinglish topic notes (beginner friendly)
Numbered files above are the formal design record. The **topic folders** below explain the same ideas in simple Hinglish so that everyone can understand easily. Read them in this order if you are new.

Topic folders are named `NN-topic/` with the next free two-digit number (never renumbered or reused). A new topic goes at the end of this table.

| Folder | Kya seekhoge |
|---|---|
| `01-trading-basics/` | Spot, futures, leverage, liquidation, order types, candles |
| `02-risk-management/` | Stop loss (aur hamara 10% stop), position size, drawdown, risk engine, kill-switch, daily loss limit, total position limit |
| `03-architecture-basics/` | Service, monolith vs microservices, API, data ownership |
| `04-java-spring-boot/` | Spring Boot kya hai, layers, scheduler, WebSocket |
| `05-python-fastapi/` | FastAPI, Pydantic, Python kyun ML ke liye |
| `06-databases/` | PostgreSQL, schema, migrations, Redis |
| `07-kafka-and-events/` | Event, topic, producer/consumer, Kafka kyun |
| `08-order-lifecycle/` | Order state machine, idempotency, reconciliation |
| `09-exchange-connector/` | Adapter pattern, Delta Exchange, doosra exchange (Deribit testnet), API keys, rate limits, instruments, candles |
| `10-backtesting-and-learning/` | Backtest, lookahead, overfitting, shadow/paper, model registry, drift, paper entry filter |
| `11-ai-llm-usage/` | LLM kahan use karna hai aur kahan nahi |
| `12-devops-basics/` | Docker, compose, CI, secrets, testnet vs live |
| `13-frontend-angular/` | Terminal UI, Angular basics, UI sirf gateway se baat karta hai |
