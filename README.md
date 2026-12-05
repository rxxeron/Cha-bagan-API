# CHA-BAGAN OPS AI — Team Parasites

**Submitted by: Team Parasites** · **AI Builders Hackathon 2026 Grand Finale**  
**Agentic AI Incident Commander for a Service Mesh** — Primary track: **Agentic AI & Autonomous Systems** (domain: FinTech).

Build a bounded AI agent that decides whether an SLO is actually burning, attributes the failure to a specific configuration change, proposes a safe recovery action, and refuses to act when a human or a second controller already owns the outcome, under human control and code-enforced guardrails.

Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn

## How to Run the Whole Program (Quickstart)

**Prerequisites:** Python `3.11+`, Docker Desktop (for HA + live OTel stack), [Ollama](https://ollama.com) with `chabagan-ops:4b` registered (optional: `rules` mode runs with zero LLM).

```powershell
# 1. Clone & install Python dependencies
python -m venv .venv
.\.venv\Scripts\pip install -r app/requirements.txt

# 2. Configure environment (set AUTH_DEMO_PASSWORD & AUTH_TOKEN_SECRET in .env)
Copy-Item .env.example .env

# 3. Verify local Ollama model (fine-tuned Qwen3-4B: chabagan-ops:4b)
ollama list   # or register from training/ via: .\.venv\Scripts\python training/export_ollama.py

# 4A. Run Single-Node (fastest — zero Docker required)
$env:DATABASE_URL = "sqlite:///./data/platform.db"
$env:AUTH_DEMO_PASSWORD = "demo"
.\.venv\Scripts\python -m uvicorn app.api.app:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000  (sign in with username: sre-oncall, password: $env:AUTH_DEMO_PASSWORD)

# 4B. OR Run the Full R17 HA + Live Observability Stack (Postgres 16 + Nginx LB + 2x API + Worker + OTel/Prom/Loki/Tempo/Grafana)
.\app\infra\run_ha.ps1 -WithOtelStack
.\.venv\Scripts\python tools/replay_otlp.py I --shift-to-now
# Console: http://localhost:8080  |  Grafana: http://localhost:3000  |  Prometheus: http://localhost:9090
# Stop anytime: .\app\infra\run_ha.ps1 -Stop

# 5. Run the Full Verification Suite
.\.venv\Scripts\python tools/check_fixtures.py
.\.venv\Scripts\python tests/check_cases.py
.\.venv\Scripts\pytest app/tests -v
```

---

**Why the name:** in a Sylhet tea garden (*cha bagan*) the sardar runs the daily work, but the owner makes the big decisions. This challenge asks for the same thing: an AI agent that operates, inside guardrails, under human control.

The company in the challenge, Kolapata Pay Ltd., and every person, service and record in it are hypothetical.

## What we built (at a glance)

| | |
|---|---|
| **The platform** | CHA-BAGAN OPS AI (`app/`): a hexagonal Python/FastAPI incident commander with a Svelte 5 operator console. It replays the organisers' fixtures (scenarios A-R and 10 variants) **and** watches a live mesh, computes SLO burn, attributes the failure to a mesh object, field and commit, proposes a recovery plan, and refuses to act when a human or another controller owns the outcome. |
| **The AI** | `chabagan-ops:4b`, our own QLoRA fine-tune of Qwen3-4B (`training/`), served locally by Ollama. It judges change intent, picks the recovery step inside a code-computed safety envelope and writes the operator narrative. Code-enforced guardrails sit outside the model; a deterministic `rules` adapter is the fallback and baseline. |
| **The live system it runs against** | **Kolapata Pay** (`kolapata-pay/`): our own 8-service payment mesh with GitOps-managed Istio-style config, realistic traffic and real OTLP telemetry. See [Kolapata Pay: what it is and why it is here](#kolapata-pay-what-it-is-and-why-it-is-here). |
| **Production shape** | Two API instances behind Nginx, a separate outbox worker, PostgreSQL 16, OTel Collector + Prometheus + Loki + Tempo + Grafana, tamper-evident audit ledger, RBAC with four roles. |
| **Proof** | `pytest app/tests`: 121 tests (architecture, port contracts, scenarios A-R, all variants, fresh-seed independence, zero-hardcoding audit, guardrails, autonomy and plan edits, live model). `tests/check_cases.py`: every acceptance number matches. |

## Architecture

![CHA-BAGAN OPS AI architecture](docs/architecture-diagram.svg)

*Source: [`docs/architecture.mmd`](docs/architecture.mmd). Live end-to-end flow (Kolapata Pay → telemetry → agent → GitOps fix PR):*

![Live flow](docs/live-flow-diagram.svg)

How the pieces connect:

1. **Collect.** Telemetry reaches the platform through a `MetricsQuery` / `LogQuery` / `TraceQuery` port. Three adapters, switched by config only: `fixture` (organiser fixtures), `stack` (PromQL / LogQL / TraceQL against Prometheus, Loki, Tempo) and `mesh` (the live Kolapata Pay mesh, through the same stack plus its GitOps controller's state).
2. **Observe → Correlate → Attribute** run in the pure-stdlib domain core (`app/core/`): multi-window burn rates with config-driven exclusions, `response_flags × reporter` failure classification, trace correlation, and ranking of change candidates from four sources (git, GitOps, k8s audit, feature flags).
3. **Decide.** The `Reasoning` port (`rules` | `llm` | `fault`) proposes; an 8-link safety chain (human recency, emergency, self-heal controller, sync window, idempotency, blast radius, autonomy, approval) and four guardrail layers decide what may happen.
4. **Remediate.** The `Remediation` port (`simulated` | `git_pr` | `gitops`). With `gitops`, the fix is a real, field-level pull request against the mesh config repo, merged only with a human approval code.
5. **Verify → Learn.** Recovery is measured from telemetry with a hold period (cause removed and symptom resolved are recorded separately); operator corrections feed later decisions; every step lands in the append-only audit ledger.

Details: [ADRs](app/docs/adr/), [C4 diagrams](app/docs/architecture/c4-diagrams.md), [UI architecture](docs/UI_ARCHITECTURE.md), [API](docs/API.md).

## What the operator sees during an incident

| Feature | What it does |
|---|---|
| **The AI weighs real alternatives** | For each fault the safety ladder lists every fix it allows, each with when to choose it (config fault: revert or escalate; buggy canary: shift traffic off the canary, revert the release, or escalate). The model picks one and says why; the card shows every option, marks the AI's pick, and lets the operator choose another with **Use this fix**. |
| **Live AI work log** | After approval the operator watches each step as it happens: read the config from Git, write the fix (shown as a diff), create a branch, commit, open the pull request (linked). |
| **Fix diff and blamed commit** | The GitOps panel shows the commit that caused the incident and the exact diff the AI pushed. |
| **Why the AI did each step** | The agent log explains what it observed, its diagnosis, why it chose the fix and what it changed. |
| **Ask AI, per incident** | Every incident has a research chat grounded in that incident's evidence, plan, agent log, live changes and logs. Conversations are saved and every claim cites its source. |
| **No approval loops** | A fix that already ran is not asked for again; an approved plan never times out into "escalated"; approving twice is one decision; a fix that a later commit undid is refused with "re-run diagnosis" instead of being reported as done. |
| **Human-only merge and closure** | The AI opens PRs but never merges them; incidents close only after recovery is measured from telemetry. |

## Kolapata Pay: what it is and why it is here

**What it is.** The statement's Kolapata Pay Ltd. is a fictional payments company whose mesh exists only as recorded fixtures. We built a running version of it, documented here as an additional fictional system (statement Section 16 allows this). The source is in [`kolapata-pay/`](kolapata-pay/README.md):

| Piece | What it does |
|---|---|
| 8 services, `:9100-9107` | `gateway-edge` (public payment API and control UI), `payments-api`, `ledger-service`, `kyc-service`, `fx-rates-service` on the user-visible edge path; `ledger-canary`, `fx-rates-cache`, `settlement-service` off the edge, so exclusions have something real to exclude. Every payment crosses real HTTP hops with propagated trace IDs. |
| Envoy-style behaviour | A `DestinationRule`-style connection-pool limit enforced in `payments-api`'s client side; overflow returns `503` with response flag `UO`; the canary fails with `UPE`. The same flags the fixtures use, so the same classifier works on both. |
| Telemetry | OTLP/HTTP metrics, logs and traces to the OTel Collector (`KOLAPATA_OTLP_ENDPOINT`), Istio-style metric names. |
| GitOps controller, `:9108` | Argo CD-style: pulls `k8s/istio-mesh.yaml` from the config repo `rxxeron/kolapata-pay` and applies it to the running services; optional self-heal; exposes sync state and history at `/gitops/state` and `/gitops/changes`. |
| Traffic model | A realistic Bangladeshi payments day: Asia/Dhaka time-of-day curve, weekend and salary-day effects, bursts, per-merchant ticket sizes, mostly BDT. A day can be compressed into minutes for demos. |
| Storage | Database per service (local SQLite by default; Neon Postgres, CockroachDB, Upstash Redis optional). |
| "Deploy Bad Pool" | Opens and merges a real commit that sets `maxConnections: 2`, exactly the kind of change the brief describes. |
| "Deploy Bad Outlier Rule" | Merges a commit that ejects ledger hosts on their first 5xx (`consecutive5xxErrors: 5 -> 1`): 503 UH instead of UO. |
| "Promote Buggy Canary" | Merges a release commit that sends 40% of ledger traffic to a canary build with a bug (`v2.15.0-rc1`). The AI fixes this one by shifting traffic off the canary, not by rolling back. |

**How it helps the platform, and the judging.**

- **Detection on live data, not only replay.** The statement says *loading a fixture is not the same as detecting an incident in it*. With Kolapata Pay, CHA-BAGAN's live watcher (`LIVE_WATCH_INTERVAL_SECONDS`) finds a burning SLO in traffic nobody pre-recorded, so outcomes cannot be hard-coded.
- **Attribution to a real commit.** The bad change is a real Git commit with an author, time and message; the controller's history links it to what was applied. The agent names the object, the field and the commit, as R2/R10 ask.
- **Safety that is genuinely tested.** Because a real controller syncs the mesh, the "another controller owns this" and self-heal gates face real conflicts, and a human's recent change is a real commit by a person.
- **End-to-end closure.** The fix is a real pull request, merged after human approval, applied by the controller, and verified by measuring recovery from new telemetry (R11/R12) instead of asserting it.
- **One port swap away.** Switching `telemetry: fixture` to `mesh` and `remediation: simulated` to `gitops` runs the same core on the live system, which is the statement's "swap live" check.

Run it with **Mode D** below. The recorded scenarios A-R still run fully offline without it.

## Where each requirement is implemented

| Requirement | Implementation | Evidence |
|---|---|---|
| R1 SLO, exclusions, burn | `app/core/slo.py`, `app/config/slo.yaml` | `test_part1_scenarios.py`, `tests/check_cases.py`; SLO editable live (`PUT /slo`) |
| R2 Attribution | `app/core/attribution.py` | `test_part1_attribution_blast_radius_and_severities` |
| R3 Blast radius, severity | `attribution.py`, `/ownership`, `/error-budget` | same; role views |
| R4 Safety classification | `app/core/safety.py` (8-link chain) | `test_safety_gates_scenarios_f_g_h` |
| R5 Approval, execution | `app/core/lifecycle.py`, Remediation adapters | `test_full_lifecycle_idempotent_replay…`, `test_edited_plan_is_executed…` |
| R6 Verified closure, failed fix escalates | `lifecycle.py`, `pipeline.py` | scenario H tests |
| R7 Collect | `app/adapters/live_telemetry.py`, `live_mesh.py`, `stack/` | `verify_collector_outage.ps1`, `/pipeline/health` |
| R8 Observe (72 h, 4 tiers) | `slo.py`, `app/adapters/timeseries.py` | `test_burn_tier_window_eligibility…`, `test_incident_timeseries_endpoint_72h…` |
| R9 Correlate | `fixture_telemetry.py`, `live_telemetry.py` | scenarios I-Q tests |
| R10 Attribute (flags × reporter, 4 change sources) | `attribution.py` | `test_all_10_advanced_variants_end_to_end` |
| R11 Remediate via GitOps | `remediation.py`, `github_gitops.py` | `test_gitops_adapter.py` |
| R12 Verify | `pipeline.py` | `test_r12_scenario_m_…`, `test_declared_recovery_refused…` |
| R13 / R14 Own telemetry, calibration | `/metrics`, meta-alerts, calibration endpoint | `test_config_adapters_llm_model_hotswap_and_calibration`, `test_r14_operator_correction_alters_later_decision` |
| R15 Agent and human in the loop | `app/config/agent.yaml`, `/agent/*` | `test_global_kill_switch…`, `test_same_action_held_at_l2_and_executed_at_l3` |
| R16 Guardrails | `safety.py`, `reasoning.py` | `test_scenario_r_all_four_guardrail_layers_reject_faults`, scenario Q |
| R17 HA | `app/infra/`, `stack/lb/nginx.conf` | `verify_ha_chaos.ps1`, `test_ha_logout_revokes_token_across_api_instances` |
| Hexagonal, no hard-coding | `app/core/` stdlib only | `test_architecture.py`, `test_zero_hardcoding.py`, `test_seed_independence_with_regenerated_fixtures` |

## Repository layout

| Path | What it is |
|---|---|
| `app/core/` | Pure-stdlib domain: SLO maths, attribution, safety chain, lifecycle, pipeline, ports |
| `app/adapters/` | Telemetry (`fixture`, `stack`, `mesh`), reasoning (`rules`, `llm`, `fault`), remediation (`simulated`, `git_pr`, `gitops`), storage, notifications, resilience, assistant, PIR |
| `app/api/` | FastAPI HTTP + SSE API, auth/RBAC, audit ledger, live watcher; `worker.py` outbox worker |
| `app/ui/` | Svelte 5 operator console (command center, incident workspace, mesh map, GitOps panel, role views, audit log); built copy in `app/ui/dist/` |
| `app/config/` | `slo.yaml`, `agent.yaml`, `adapters.yaml`: every threshold, window, budget and model name |
| `app/infra/` | R17 HA compose file and chaos drills |
| `app/docs/` | ADRs, C4 diagrams, 3-minute demo script |
| `app/tests/` | 110 pytest tests |
| `kolapata-pay/` | Our live 8-service Kolapata Pay mesh and GitOps controller (section above) |
| `training/` | Dataset builders, QLoRA training, evaluation and Ollama export for `chabagan-ops:4b` |
| `stack/` | OTel Collector, Prometheus, Loki, Tempo, Grafana; `stack/lb/` Nginx; `stack/faults/` R7 faults |
| `fixtures/`, `statement/`, `tools/`, `starter/`, `tests/`, `examples/` | Organiser material: statement, fixtures A-R and variants, generator and checkers, acceptance cases |
| `docs/` | Architecture diagrams, API, UI architecture, fixture format |
| `.env.example` | Placeholder settings; copy to `.env`, never commit it |

## Training our model (`training/`)

`build_dataset.py` and the other `build_*.py` scripts generate instruction data from freshly seeded fixtures (so the evaluation seeds are never trained on), including security and prompt-injection refusals. `train_qlora.py` fine-tunes Qwen3-4B with QLoRA (Unsloth), `eval_model.py` and `eval_model_edge_cases.py` score any model against the rules baseline (valid JSON, invented evidence IDs, diagnosis and fix accuracy, abstention, injection resistance), and `export_ollama.py` registers the result as `chabagan-ops:4b`.

## Verifying the repository

```powershell
.\.venv\Scripts\python tools/check_fixtures.py   # organiser fixtures match the statement
.\.venv\Scripts\python tests/check_cases.py      # our numbers match every acceptance case
.\.venv\Scripts\pytest app/tests                 # 110 tests; add $env:RUN_LIVE_LLM_TESTS=1 to include the live model
cd kolapata-pay; ..\.venv\Scripts\pytest tests   # Kolapata Pay mesh tests
```

CI runs lint, the architecture check and the test suite on every push (`.github/workflows/ci.yml`), plus the fixture checks (`fixtures.yml`).


---

## Platform Implementation & Operations Guide (CHA-BAGAN OPS AI)

This repository contains our complete **R1–R17** implementation of **CHA-BAGAN OPS AI** covering **Scenarios A–R** (original, Section 17 corrected errata, and Part II 72-hour advanced telemetry) plus **all 10 advanced mesh/GitOps variants**.

### 1. Hexagonal Architecture & Mandatory Section 19 Design Patterns

Our implementation strictly separates pure domain policy from infrastructure I/O:

| Layer | Path | Responsibility |
| --- | --- | --- |
| **Pure Domain Core** | `app/core/` | **100% Python stdlib only** (enforced by AST test `app/tests/test_architecture.py`). Implements `models.py`, `ports.py` (9 driven + 1 driving port), `slo.py`, `attribution.py`, `safety.py`, `lifecycle.py`, and the 8-stage `pipeline.py`. |
| **Driven Adapters** | `app/adapters/` | Config-swappable `fixture`, `stack` (PromQL/LogQL/TraceQL) and `mesh` (live Kolapata Pay) telemetry adapters; `rules`, `llm` (Ollama `chabagan-ops:4b` (fine-tuned Qwen3-4B) / OpenAI-compatible), and `fault` (`llm-faults.json`) reasoning adapters; `simulated`, `git_pr` and `gitops` (real GitHub PR) remediation adapters; SQLAlchemy `sqlite` / `postgresql` Event Store + CQRS + Transactional Outbox + Idempotency store; SSE & alert notifications; `ResilientExecutor`. |
| **Driving API & Worker** | `app/api/` | FastAPI HTTP + SSE server (`app/api/app.py`), Pydantic v2 schemas (`schemas.py`), HMAC-SHA256 RBAC sessions, Prometheus `/metrics`, and standalone Transactional Outbox & timeout worker (`python -m app.api.worker`). |
| **Incident Commander UI** | `app/ui/` | Svelte 5 + Vite + Tailwind CSS v4 dark-obsidian console (`app/ui/dist/` served directly at `/`), featuring Operator Login Gate, interactive SVG 72h/burn-rate charts, Section 14D provenance badges, PIR Markdown export, 2-step Safety Confirm Modals, and Scenario/Variant/Judge Drawer. |
| **HA & Chaos Infra** | `app/infra/` | R17 `docker-compose.ha.yml` (PostgreSQL 16 + Nginx 1.27 LB), `run_ha.ps1`, `verify_ha_chaos.ps1`, `verify_collector_outage.ps1`, and [app/infra/README.md](app/infra/README.md). |
| **Architecture Docs** | `app/docs/` | 5 ADRs (`ADR-001`..`ADR-005`), C4 Context & Container Mermaid diagrams, and the 3-minute Judge Demo Script. |

**Architecture Documentation:**
- [ADR-001: Hexagonal Architecture & Pure-Stdlib Domain Core](app/docs/adr/ADR-001-hexagonal-architecture.md)
- [ADR-002: GitOps Conflict Avoidance, Revert PR Saga & Slow-Sync Prediction](app/docs/adr/ADR-002-gitops-conflict-avoidance.md)
- [ADR-003: Code-Enforced Guardrails Outside the LLM Boundary](app/docs/adr/ADR-003-code-enforced-guardrails.md)
- [ADR-004: Event Sourcing, CQRS Projections, Transactional Outbox & R17 HA](app/docs/adr/ADR-004-event-sourcing-outbox-ha.md)
- [ADR-005: Config-Driven MWMB SLO Arithmetic & Exclusions](app/docs/adr/ADR-005-multi-window-slo-and-exclusions.md)
- [C4 System Context & Container Diagrams](app/docs/architecture/c4-diagrams.md)
- [3-Minute Judge Walkthrough & Demo Script](app/docs/DEMO_SCRIPT.md)

**All 10 Section 19 Design Patterns Implemented:**
1. **Hexagonal Ports & Adapters** (`app/core/ports.py` + `app/adapters/`)
2. **Pipes & Filters** (8-stage `Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn` in `app/core/pipeline.py`)
3. **Strategy + Specification** (toggleable exclusion specifications, 4-tier MWMB ladder, ordered recovery ladder in `slo.py` & `safety.py`)
4. **Chain of Responsibility** (8-link non-overridable safety gate: `human-recency → emergency → self-heal → sync-window → idempotency → blast-radius → autonomy → approval`)
5. **State Pattern** (strict incident lifecycle transitions & distinct `409` domain error codes in `lifecycle.py`)
6. **Command + Saga** (multi-step remediation & GitOps Revert PR Saga with reverse compensation on failure)
7. **Transactional Outbox** (`outbox_messages` table + standalone `app.api.worker` atomic claim/dispatch)
8. **Event Sourcing + CQRS** (append-only `audit_events` stream + `replay_incident_from_events()` + read projections)
9. **Anti-Corruption Layer** (OTel/Envoy legacy attribute normalization & strict LLM JSON/evidence-ID translation)
10. **Circuit Breaker + Bulkhead + Retry Budget** (`app/adapters/resilience.py` wrapping outbound telemetry/LLM calls) & **Observer / Domain Events** (SSE live stream + 3 R13/14B meta-alerts)

---

**Tamper-evident audit ledger.** Everything the platform does is stored in the `audit_ledger` table:
every state-changing API request and every denied request (actor, role, body with secrets redacted, status,
latency, request ID), sign-ins and failed sign-ins, SLO and adapter changes with before/after values, every
incident decision, every agent step, and every model prompt and answer. Each entry carries a SHA-256 hash of
the previous entry, so editing, reordering or deleting any entry breaks the chain; database triggers refuse
`UPDATE` and `DELETE` on the table (SQLite and PostgreSQL), and a demo reset never clears it. Read it on the
**Audit log** page or via `GET /audit-log`, check it with `GET /audit-log/verify`, and export it for offline
verification with `GET /audit-log/export` (NDJSON). All require sign-in. Set `AUDIT_LOG_READS=1` to also record
read-only requests (off by default because the console polls).

---

### 2. Setup & Installation

**Prerequisites:** Python `3.11+` (tested on `3.14.6`), Docker Desktop (for R17 HA Postgres/Nginx and the live OTel stack), Node.js `20+` (optional — `app/ui/dist/` is pre-built), and [Ollama](https://ollama.com) (for local LLM reasoning).

```powershell
# 1. Create virtual environment and install Python dependencies
python -m venv .venv
.\.venv\Scripts\pip install -r app/requirements.txt

# 2. Copy environment template (never commit .env)
Copy-Item .env.example .env

# 3. Verify or register our fine-tuned local Ollama model (chabagan-ops:4b)
ollama list
# If not yet registered locally:
.\.venv\Scripts\python training/export_ollama.py

# 4. (Optional) Rebuild Svelte 5 Incident Commander UI
cd app/ui
npm install
npm run check
npm run build
cd ../..
```

---

### 3. Running the Platform (4 Modes)

#### Mode A — Single-Instance Dev Mode (SQLite, Zero Docker Required)
```powershell
$env:DATABASE_URL = "sqlite:///./data/platform.db"
$env:AUTH_DEMO_PASSWORD = "<choose one>"   # or set it in .env; required to log in
.\.venv\Scripts\python -m uvicorn app.api.app:app --host 0.0.0.0 --port 8000
```
Open **`http://localhost:8000`** (serves both the Svelte 5 Incident Commander UI and REST/SSE API).

#### Mode B — R17 High-Availability Mode (PostgreSQL 16 + Nginx LB + 2x API + Worker)
```powershell
.\app\infra\run_ha.ps1
```
Starts `postgres:16-alpine` (`:5432`), `nginx:1.27-alpine` load balancer (`:8080` using `stack/lb/nginx.conf`), `api-1` (`:8001`), `api-2` (`:8002`), and standalone outbox worker (`python -m app.api.worker`). Open **`http://localhost:8080`**. Stop anytime with `.\app\infra\run_ha.ps1 -Stop`.

#### Mode C — Full Live Observability Stack (OTel Collector + Prometheus + Loki + Tempo + Grafana)
```powershell
# Boot live OTel stack (or pass -WithOtelStack to run_ha.ps1)
docker compose -f stack/docker-compose.yml up -d

# Replay Scenario I traces & logs shifted to current wall-clock time
.\.venv\Scripts\python tools/replay_otlp.py I --shift-to-now
```
Switch the `telemetry` adapter to `stack` in the UI (`TopBar → Adapters`) or via `PUT /config/adapters`. Grafana is available at `http://localhost:3000`, Prometheus at `http://localhost:9090`.

---

#### Mode D — Live Kolapata Pay mesh with real GitOps (the full end-to-end demo)

Kolapata Pay is our own 8-service stand-in for the brief's mesh, a documented additional fictional system (statement
Section 16). Its full source is vendored in [`kolapata-pay/`](kolapata-pay/README.md); the GitHub repo
`rxxeron/kolapata-pay` plays the mesh's GitOps **config repository**, which is where fix PRs are opened and merged. It emits Istio-style metrics, logs and traces through the OTel Collector, and its mesh
config lives in Git. Start, each in its own terminal, after Mode C's Docker stack:

```powershell
# Terminal D: the 8 services (:9100-9107). Loads kolapata-pay/.env if present (copy kolapata-pay/.env.example; without DATABASE_URL it uses local SQLite) and a GitHub token for "Deploy Bad Pool"
cd D:\MU_Hackathon\kolapata-pay; if (Test-Path .env) { Get-Content .env | Where-Object { $_ -match '^[A-Za-z_][A-Za-z0-9_]*=' } | ForEach-Object { $k,$v = $_ -split '=',2; [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process') } }; $env:PYTHONPATH = "D:\MU_Hackathon\kolapata-pay"; $env:GITHUB_TOKEN = (gh auth token); D:\MU_Hackathon\.venv\Scripts\python -m kolapata_pay.launch_mesh

# Terminal A: the GitOps sync controller (:9108), Argo CD-style; self-heal off so a bad deploy stays visible
cd D:\MU_Hackathon\kolapata-pay; $env:GITOPS_SELF_HEAL = "false"; D:\MU_Hackathon\.venv\Scripts\python -m kolapata_pay.gitops_sync

# Terminal B: CHA-BAGAN on :8000, live by default, watching the mesh every 30 s
cd D:\MU_Hackathon; Get-Content .env | Where-Object { $_ -match '^[A-Za-z_][A-Za-z0-9_]*=' } | ForEach-Object { $k,$v = $_ -split '=',2; [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process') }; $env:GITHUB_TOKEN = (gh auth token); $env:MERGE_APPROVAL_CODE = "<choose one>"; $env:LIVE_WATCH_INTERVAL_SECONDS = "30"; $env:TELEMETRY_ADAPTER = "mesh"; $env:REMEDIATION_ADAPTER = "gitops"; $env:REASONING_ADAPTER = "llm"; .\.venv\Scripts\python -m uvicorn app.api.app:app --host 0.0.0.0 --port 8000
```

Flow: on `http://localhost:9100` click **Deploy Bad Pool** (opens and merges a PR that sets `maxConnections: 2`;
waits for the repo's required checks) → the controller applies it → payments fail with `503 UO` → the watcher opens
the incident → review the plan → **Approve** → **Execute** (opens a fix PR) → **Merge** with the approval code →
the controller applies the fix → **Measure from telemetry** → **Close**.

---

### 4. Demo Operator Accounts, Authentication & Reset/Seed Workflow

Sign in at the UI Login Gate (or `POST /auth/login`). The password is **whatever `AUTH_DEMO_PASSWORD` is set to**
(put it in `.env`; see `.env.example`). If it is unset, the server generates a random one at start-up and nobody can
log in, so set it. Tokens are signed with `AUTH_TOKEN_SECRET`; set the same value on every API instance so a token
keeps working after HA failover.

**The API fails closed.** Without a valid Bearer token a caller has no permissions. `X-Actor-Role` / `X-Actor-Id`
headers are ignored unless `ALLOW_HEADER_AUTH=1` is set, which only the automated tests do.

| Username | Role | Approve | Execute | Verify | Close (human only) | Kill switch / reset | Swap adapters | Update SLO |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `sre-oncall` | SRE on call | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| `platform-engineer` | Platform engineer | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| `service-owner` | Service owner | Yes | No (`403`) | Yes | Yes | No (`403`) | No (`403`) | Yes |
| `engineering-manager` | Engineering manager | Yes | No (`403`) | No (`403`) | Yes | Yes | No (`403`) | No (`403`) |

Merging a GitOps fix PR from the UI also needs the approval code in `MERGE_APPROVAL_CODE` (server environment only;
five wrong codes lock merging for that incident). Without it, merge on GitHub instead.

**Reset & seed (`POST /admin/reset`):** from the UI, Settings → *Reset demo state*. From the CLI, log in first:

```powershell
$t = (Invoke-RestMethod -Method Post -Uri http://localhost:8000/auth/login -ContentType application/json -Body (@{username="sre-oncall";password=$env:AUTH_DEMO_PASSWORD} | ConvertTo-Json)).access_token
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/admin/reset?seed=true" -Headers @{Authorization="Bearer $t"}   # seed=false: start empty
```

---

### 5. AI Approach: Deliberate Bounded Autonomy (Code Envelope + Model Reasoning)

**Model:** configured in `app/config/adapters.yaml` and `app/config/agent.yaml` to use the team's fine-tuned
local Ollama model **`chabagan-ops:4b`** (Qwen3-4B QLoRA, `training/`), with any OpenAI-compatible endpoint
also configurable via `.env`.
When a reasoning model emits `<think>...</think>`, the thinking block is shown for transparency and only the JSON
after it is validated. Deterministic rules (`reasoning: rules`) serve as the zero-latency fallback and comparison baseline.

**Why code owns math/classification and the model operates inside a safety envelope:**
In FinTech payment infrastructure, letting an LLM compute burn rates, invent Kubernetes patches, or self-approve
remediations is an unacceptable failure mode. We deliberately split responsibilities:

- **What code decides (deterministic, auditable, non-overridable):** SLO burn-rate arithmetic and exclusions,
  `response_flags × reporter` failure classification, 4-source candidate ranking, blast radius & severity,
  the allowed recovery ladder envelope, the 8-link safety gate chain, autonomy ceilings, and every state transition.
  No confidence percentage is shown: ranking is an evidence-backed heuristic order, not a calibrated probability.
- **What the model decides (unstructured reasoning inside the envelope):**
  - **Change intent (`mistake` vs `mitigation`):** reads commit messages, author context, and timing to judge whether
    a recent change was an accidental regression or a deliberate human mitigation. A `"mitigation"` reading forces
    human approval on every action.
  - **Recovery plan selection & rationale:** chooses among the allowed recovery ladder actions and explains why.
    If the proposal passes every R16 guardrail and sits inside the code-computed safety envelope, the platform adopts
    the model's choice and rationale; otherwise it keeps the rules' plan and shows the operator exactly why the
    model's proposal was refused.
  - **Operator narrative & unknowns:** produces a 2–4 sentence diagnosis/fix summary plus explicit evidence gaps
    (`unknowns`), labeled *proposed* on the Diagnose tab.

**Guardrails (code, outside the model):** input (prompt-injection patterns flagged as evidence, scenario Q); tool
allowlist and schema; output (JSON schema, every cited evidence ID must exist); policy (the model cannot raise
autonomy or skip approval); budget (steps, tool calls, tokens, actions per hour, repeated-plan loop, scenario R).

**When the model is unavailable or wrong:** a circuit breaker falls back cleanly, the input is preserved, and the
incident goes to `NEEDS_REVIEW` with the failure visible. **Observed limitation:** on a laptop, a warm local 4B call took 6–10 s per scenario in our last run and
can take 20 s or more cold; pre-warm Ollama before live demos.

**Read-only assistant ("Ask CHA-BAGAN")** answers questions from incidents, the live mesh, Git changes, the audit
log and logs, with checked citations. It cannot act and is a convenience, not the AI integration above.

**Measuring the model:** `training/eval_model.py` scores any model on held-out seeds (valid JSON, invented evidence,
diagnosis and fix accuracy, blind-spot abstention, prompt-injection resistance) against the rules baseline.

---

### 6. Verification, Chaos Drills & Zero-Hardcoding Guarantee

```powershell
# 1. Organizer fixture & acceptance case checks
.\.venv\Scripts\python tools/check_fixtures.py
.\.venv\Scripts\python tests/check_cases.py

# 2. Full automated test suite (Architecture AST, Port Contracts, Scenarios A-R,
#    all 10 Variants, --seed 999999 Seed-Independence, Zero-Hardcoding AST Audit)
.\.venv\Scripts\pytest app/tests -v

# 3. Live R17 HA Failover Chaos Drill (kills API-1 mid-incident, verifies Nginx LB
#    failover to API-2 + Postgres state + HTTP 200 action_replayed idempotency)
.\app\infra\verify_ha_chaos.ps1

# 4. Live OTel Collector Outage Drill (stops Collector, verifies degraded mode & clean catch-up)
.\app\infra\verify_collector_outage.ps1 -SecondsDown 10
```

**Zero Hardcoding / Zero Magic Constants (`app/tests/test_zero_hardcoding.py`):** All SLO objectives, MWMB burn-rate tiers, hold windows, regex patterns, budgets, resilience thresholds, endpoints, and LLM model names live in `app/config/{slo,agent,adapters}.yaml` or `.env`. Automated AST scanning + live fixture regeneration (`tools/make_fixtures.py --seed 999999`) verify zero hardcoded record IDs, scenario letters, or service names.

---

### 7. Dependencies, Attribution & Honest Limitations

- **Runtime dependencies:** Python standard library (`app/core/`), FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2,
  `psycopg2-binary`, `httpx`, PyYAML, OpenTelemetry SDK/OTLP exporter, `prometheus-client`; Svelte 5, Vite, Tailwind
  CSS v4; PostgreSQL 16, Nginx 1.27, OTel Collector, Prometheus, Loki, Tempo, Grafana; Ollama with `chabagan-ops:4b`;
  GitHub (pull requests, branch protection) for the GitOps path. Kolapata Pay uses Neon Postgres, CockroachDB and
  Upstash Redis free tiers.
- **Attribution:** the challenge statement, fixtures and acceptance cases are the organisers'. The team used AI coding
  assistants (Google Antigravity and Anthropic Claude Code) during development; per the statement, that is not the
  application's AI integration, which is described in section 5. All people, companies and records are fictional.
- **Evidence labels (14D):** outputs carry `measured`, `implemented`, `proposed` or `simulated` badges.
- **Limitations:**
  - No real Kubernetes, Istio or Argo CD: Kolapata Pay enforces the connection pool in-process, and a small GitOps
    controller stands in for Argo CD. The behaviour the brief asks to observe is the same.
  - Recorded Part I scenarios (A-H) have no post-fix telemetry, so their recovery is operator-asserted and labelled;
    every incident with counters (Part II, live mesh) must have recovery measured before closure.
  - Scenario N's fixture has latency data for one route, so the blast radius names one route.
  - The live demo needs network access (GitHub, the cloud databases); recorded scenarios A-R run offline.
  - Model latency on a laptop is about 6-10 s per analysis when warm, 20 s or more cold.
