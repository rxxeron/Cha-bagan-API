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

## Start here

1. **Read the statement:** [`statement/CHA-BAGAN-OPS-AI-statement.pdf`](statement/CHA-BAGAN-OPS-AI-statement.pdf) (or the [`.docx`](statement/CHA-BAGAN-OPS-AI-statement.docx)).
   - **Both parts are required.** Part I (Sections 1-16, Appendices A-D) and Part II (Sections 17-21). The complete build is **R1-R17** on scenarios **A-R**.
   - Part II takes precedence where Part I calls R1-R6 the whole build.
2. **Load a fixture:** `python starter/load_fixture.py A`
   - See the workflow's shape: `python starter/demo.py A` (a demo, not a solution)
3. **Follow "Your first hour"** in statement Section 4.6 and the [starter kit](starter/README.md).
4. **Work in your own team repository.** The rules require a dedicated repository with commits made during the event. Copy `fixtures/` (or regenerate it) into your repository; do not open pull requests here.

**Everything is free and runs on your own laptops** (statement Section 1: no organizer-hosted service, simulator or paid API is required): a local open-weight model or a provider's free tier, Docker, and open-source tools only. No paid service, cloud account or real cluster is needed. Python 3.10+ runs everything in `tools/` and `starter/` with the standard library only.

## Repository layout

| Path | What it is |
|---|---|
| `kolapata-pay/` | Our live 8-service Kolapata Pay mesh (OTLP metrics/logs/traces, Istio-style manifests, GitOps sync controller); drives Mode D |
| `statement/` | The final problem statement: `.docx` and a rendered `.pdf` |
| `fixtures/scenario-A…H.compact.json` | Part I fixtures in the shipped compact form (Appendix A.2); counts match Appendix A.3 |
| `fixtures/corrected/` | A-H on the corrected readings of Section 17 (Part II uses these) |
| `fixtures/advanced/scenario-I…Q.json` | Part II scenarios: 72 h of 1-minute counters, OTLP traces and logs, change events from all four sources |
| `fixtures/advanced/variants/` | HTTP/2, ambient waypoint, missing stats, partial and full outlier ejection, latency queueing, three GitOps hazards, authorship ambiguity |
| `fixtures/agentic/llm-faults.json` | Scenario R: faulty model outputs for your Reasoning fault adapter |
| `tools/make_fixtures.py` | Generator for all fixtures; deterministic per `--seed` |
| `tools/check_fixtures.py` | Checks every fixture against the statement |
| `tools/replay_otlp.py` | Sends a scenario's or variant's traces and logs to an OpenTelemetry Collector (`--split` for the R7 fault) |
| `tools/counters_to_openmetrics.py` | Converts 72 h counters to OpenMetrics for Prometheus backfill |
| `starter/` | Fixture loader and configuration templates for SLOs (`slo.example.yaml`) and the agent (`agent.example.yaml`). A starting point, not a solution |
| `stack/` | Free telemetry stack: Collector, Prometheus, Loki, Tempo, Grafana ([README](stack/README.md)) |
| `stack/faults/` | R7 pipeline faults: second Collector replica, Collector outage script |
| `stack/lb/` | R17 template: nginx in front of two platform API instances |
| `diagrams/` | Editable Excalidraw sources and the render pipeline for Figures 8-11 ([README](diagrams/README.md)) |
| `docs/FIXTURE_FORMAT.md` | Field-by-field description of every fixture |
| `docs/API.md` | Suggested API for your platform, error handling, and model access (no organiser API is provided) |
| `docs/SUBMISSION.md` | How to submit (team submission form) |
| `examples/api/` | Worked request bodies from statement Section 12 |
| `tests/` | Acceptance test cases for A-H (with corrected values) and I-R, and a checker |
| `.env.example` | Placeholder settings for a model provider; copy to `.env`, never commit it |

## Requirements and the data for each

| Requirement | Data and tools in this repository |
|---|---|
| R1-R6 (Part I) | `fixtures/scenario-A…H` and `fixtures/corrected/` |
| R7 Collect | `advanced/*.json` → `tools/replay_otlp.py`; faults in `stack/faults/` |
| R8 Observe | 72 h counters (tiers, reset, gap, latency buckets, merchant `M-1007`, `/v1/payments/payout`); `variants/latency-queueing.json` |
| R9 Correlate | OTLP traces and logs (trace IDs, mixed attribute names, a label mismatch, orphan CLIENT spans); the stack for LogQL and TraceQL |
| R10 Attribute | `response_flags` × `reporter` counters; variants; change events from git, gitops, k8s_audit, feature_flag |
| R11 Remediate | `variants/gitops-revert-conflict`, `gitops-sync-window`, `gitops-flux-slow`; scenario M |
| R12 Verify | Scenario M (cause removed, symptom persists) |
| R13, R14 | Your platform's own telemetry; calibration on A-H (answers are in the statement) and I-Q |
| R15 Agent and human in the loop | Any scenario; `starter/config/agent.example.yaml` (autonomy levels, approvals, kill switch) |
| R16 Guardrails | Scenario Q (`advanced/scenario-Q.json`, prompt injection) and R (`agentic/llm-faults.json`) |
| R17 Load balancer | `stack/lb/nginx.conf` template |

Where Section 17 corrects a Part I number, the Part I fixture keeps the original value and adds an `errata` note; `fixtures/corrected/` holds the corrected version.

Judges may run `tools/make_fixtures.py` with another seed and rename identifiers. **Do not hard-code outcomes for record IDs.**

## Not in this repository

- **A reference solution.** It is kept separate from the student material.
- **Ground truth for calibration scoring.** It is held by the organisers. Because the generator is public, judges should use a fresh `--seed`.
- **The official hackathon rulebook.** Section 15 of the statement gives the deliverables and submission procedure; the organisers' rulebook governs conduct and evaluation.

## Verifying the repository

```bash
python tools/check_fixtures.py                              # every check should PASS
python tests/check_cases.py                                 # test cases agree with the fixtures
python tools/make_fixtures.py --out /tmp/regen && diff -r fixtures /tmp/regen   # reproducible
```

The same checks run in CI on every push (`.github/workflows/fixtures.yml`).


---

## Platform Implementation & Operations Guide (CHA-BAGAN OPS AI)

This repository contains our complete **R1–R17** implementation of **CHA-BAGAN OPS AI** covering **Scenarios A–R** (original, Section 17 corrected errata, and Part II 72-hour advanced telemetry) plus **all 10 advanced mesh/GitOps variants**.

### 1. Hexagonal Architecture & Mandatory Section 19 Design Patterns

Our implementation strictly separates pure domain policy from infrastructure I/O:

| Layer | Path | Responsibility |
| --- | --- | --- |
| **Pure Domain Core** | `app/core/` | **100% Python stdlib only** (enforced by AST test `app/tests/test_architecture.py`). Implements `models.py`, `ports.py` (9 driven + 1 driving port), `slo.py`, `attribution.py`, `safety.py`, `lifecycle.py`, and the 8-stage `pipeline.py`. |
| **Driven Adapters** | `app/adapters/` | Config-swappable `fixture` & `live` (PromQL/LogQL/TraceQL) telemetry adapters; `rules`, `llm` (Ollama `chabagan-ops:4b` (fine-tuned Qwen3-4B) / OpenAI-compatible), and `fault` (`llm-faults.json`) reasoning adapters; `simulated` & `git_pr` remediation adapters; SQLAlchemy `sqlite` / `postgresql` Event Store + CQRS + Transactional Outbox + Idempotency store; SSE & alert notifications; `ResilientExecutor`. |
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
Switch `telemetry` adapter live to `live` in the UI (`TopBar → Adapters`) or via `PUT /config/adapters`. Grafana is available at `http://localhost:3000`, Prometheus at `http://localhost:9090`.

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
incident goes to `NEEDS_REVIEW` with the failure visible. **Observed limitation:** on a laptop GPU/CPU, local 4B
inference takes ~15–25 s per call and can time out cold; pre-warm Ollama before live demos.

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
  - Model latency on a laptop is 20-25 s per analysis.
