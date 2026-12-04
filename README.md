# CHA-BAGAN OPS AI

**Agentic AI Incident Commander for a Service Mesh: AI Builders Hackathon 2026 Grand Finale challenge.**

Primary track: **Agentic AI & Autonomous Systems** (domain: FinTech). Build window: 24 hours of development inside the 24-hour event.

Build a bounded AI agent that decides whether an SLO is actually burning, attributes the failure to a specific configuration change, proposes a safe recovery action, and refuses to act when a human or a second controller already owns the outcome, under human control and code-enforced guardrails.

Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn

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
| **Driven Adapters** | `app/adapters/` | Config-swappable `fixture` & `live` (PromQL/LogQL/TraceQL) telemetry adapters; `rules`, `llm` (Ollama `gemma4:e4b` / OpenAI-compatible), and `fault` (`llm-faults.json`) reasoning adapters; `simulated` & `git_pr` remediation adapters; SQLAlchemy `sqlite` / `postgresql` Event Store + CQRS + Transactional Outbox + Idempotency store; SSE & alert notifications; `ResilientExecutor`. |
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

### 2. Setup & Installation

**Prerequisites:** Python `3.11+` (tested on `3.14.6`), Docker Desktop (for R17 HA Postgres/Nginx and the live OTel stack), Node.js `20+` (optional — `app/ui/dist/` is pre-built), and [Ollama](https://ollama.com) (for local LLM reasoning).

```powershell
# 1. Create virtual environment and install Python dependencies
python -m venv .venv
.\.venv\Scripts\pip install -r app/requirements.txt

# 2. Copy environment template (never commit .env)
Copy-Item .env.example .env

# 3. Pull lightweight local LLM in Ollama (4B effective model)
ollama pull gemma4:e4b

# 4. (Optional) Rebuild Svelte 5 Incident Commander UI
cd app/ui
npm install
npm run check
npm run build
cd ../..
```

---

### 3. Running the Platform (3 Modes)

#### Mode A — Single-Instance Dev Mode (SQLite, Zero Docker Required)
```powershell
$env:DATABASE_URL = "sqlite:///./data/platform.db"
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

### 4. Seeded Demo Operator Accounts, RBAC & Reset/Seed Workflow

Sign in at the UI Login Gate (or `POST /auth/login`). Demo password is read from `AUTH_DEMO_PASSWORD` (default: **`chabagan-2026`**):

| Username | Role | Team | Approve | Execute | Verify | Close (Human-Only) | Kill Switch / Admin Reset | Swap Adapters / SLO |
| --- | --- | --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `sre-oncall` | SRE on call | `TEAM-SRE` | Yes | Yes | Yes | Yes | Yes | Yes |
| `platform-engineer` | Platform engineer | `TEAM-PLATFORM` | Yes | Yes | Yes | Yes | Yes | Yes |
| `service-owner` | Service owner | `TEAM-PAYMENTS` | No | No | Yes | No | No (`403`) | No (`403`) |
| `engineering-manager` | Engineering manager | `TEAM-ENG` | Yes | No | Yes | Yes | Yes | No (`403`) |

**Clean Reset & Seed (`POST /admin/reset`):**
- **From UI:** Click the Operator Avatar (top right) → **`Reset Demo State`** → confirm in the 2-step Safety Modal (wipes incidents, audit events, outbox, idempotency keys, and re-seeds clean baseline incidents).
- **From CLI:**
  ```powershell
  Invoke-RestMethod -Method Post -Uri "http://localhost:8000/admin/reset?seed=true" -Headers @{"X-Actor-Role"="sre-oncall"; "X-Actor-Id"="demo-reset"}
  ```

---

### 5. Bounded AI Approach (`gemma4:e4b`) & 5 Code-Enforced Guardrail Layers

AI reasoning (`OllamaLLMReasoningAdapter`, default local model **`gemma4:e4b`**, also supporting `gemma4:e2b`, `qwen2.5-coder:7b`, or `.env` OpenAI-compatible endpoints) is **load-bearing** for unstructured log synthesis, commit/diff intent analysis, trace-to-owner correlation, and calibrated incident narratives — while **never trusted with direct cluster mutation**:

1. **Pre-LLM Input Guardrail:** Scans logs, commits, and annotations for indirect prompt injections (`prompt_injection_flagged`, Scenario Q) and isolates untrusted strings inside `<untrusted_telemetry>` delimiters.
2. **Bounded Read-Only Tool Loop:** Enforces per-stage tool allowlists plus strict step, tool-call, token, and repeated-plan loop budgets (`BUDGET_EXCEEDED` on 5× loops, Scenario R).
3. **Post-LLM Schema & Evidence-ID Validator:** Rejects malformed JSON and verifies every cited `metric`, `log`, `trace`, and `change_event` ID exists in retrieved telemetry — zero invented IDs accepted; abstains to `NEEDS_REVIEW` on blind spots (Scenario P).
4. **Deterministic 8-Link Safety Gate Chain:** Enforces `human-recency (<30m)` (Scenario F), `EMERGENCY-` hold, GitOps `self-heal` conflict avoidance (`SELF_HEAL_CONFLICT`, Scenario G), sync windows, idempotency, blast radius, autonomy level (`L0`–`L3`), and human approval.
5. **Global `L0` Kill Switch & R14 Calibration:** `POST /agent/kill-switch` drops autonomy to `L0` immediately; `GET /calibration` tracks precision, abstention rate, and reuses operator corrections (`operator_corrections`) on subsequent incidents.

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

- **Core Runtime Dependencies:** Python standard library (`app/core/`), FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, `psycopg2-binary`, `httpx`, PyYAML, OpenTelemetry SDK/OTLP exporter, `prometheus-client`, Svelte 5, Vite, Tailwind CSS v4, PostgreSQL 16, Nginx 1.27, and the organizer's OTel/Prometheus/Loki/Tempo/Grafana OSS stack.
- **Evidence Provenance (Section 14D) & Limitations:** Every output carries an explicit provenance badge (`measured` for real telemetry/SLO math, `implemented` for operator-confirmed records, `proposed` for model/rule hypotheses, and `simulated` for in-process mesh/Git PR remediation). Because no real Kubernetes/Istio/ArgoCD cluster is required, cluster mutations and Git PR merges execute against deterministic local state/PR artifacts rather than a live K8s API server, and local 4B/7B LLM latency depends on laptop GPU/CPU availability (gracefully falling back to deterministic rules / `NEEDS_REVIEW` on timeout).
