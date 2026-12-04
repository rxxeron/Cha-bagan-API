# Product Requirements Document (PRD): CHA-BAGAN OPS AI

**Project:** CHA-BAGAN OPS AI — Agentic AI Incident Commander for a Service Mesh  
**Domain:** Kolapata Pay Ltd. (FinTech Service Mesh — 8 Modeled Services, `gateway-edge` SLI)  
**Event:** Metropolitan University Inter-University AI Builders Hackathon 2026 (4–5 Dec 2026)  
**Status:** Phase 1–3 Implemented & Verified (Pending Pre-Checkpoint Commit at 03:00 PM & Team Submission Form)  
**Submission Form:** `https://forms.gle/T88ztvEnbzEG45xHA`

### Team Ownership & Contributions

| Track / Area | Owner (GitHub) | Scope |
| --- | --- | --- |
| **Backend Architecture & Platform** | **`rxxeron`** (Md Rakibul Hasan) | Hexagonal pure-stdlib domain core (`app/core/`), swappable telemetry/LLM/storage/resilience adapters (`app/adapters/`), FastAPI + RBAC + Transactional Outbox worker (`app/api/`), R17 HA infra (`app/infra/`), and automated test suites (`app/tests/`). |
| **Primary UI (Incident Commander Console)** | **`mazev-erse`** | Svelte 5 + Tailwind v4 Incident Commander dashboard, interactive Service Mesh Map, role-based Operator Login Gate, 2-step Safety Confirmation modals, and live scenario/variant runner UI (`app/ui/`). |
| **Secondary UI & Documentation** | **`NasehAreeb-web`** (Md. Naseh Areeb) | Secondary UI polish (Pipeline Health & PIR export modals), master PRD (`tasks/prd-cha-bagan-ops-ai.md`), 5 Architecture Decision Records (`app/docs/adr/`), C4 diagrams (`app/docs/architecture/`), root `README.md`, and 3-minute Judge Demo script. |

---

## 1. Introduction / Overview

**CHA-BAGAN OPS AI** is a bounded, human-controlled Agentic AI Incident Commander for a service mesh. When an alert fires or an operator inspects an incident, the platform executes an 8-stage Hexagonal pipeline (`Collect → Observe → Correlate → Attribute → Decide → Remediate → Verify → Learn`) to:

1. Distinguish true user-visible edge SLO burn from misleading raw dashboard error rates (filtering canary routes, Envoy `429`/`RL` rate-limit shedding, and retried attempts of already-failed requests).
2. Attribute failures to a specific control-plane object, field, old→new value, and change event across 4 change sources (`git`, `gitops`, `k8s_audit`, `feature_flag`), backed by concrete metric, log, and trace evidence—or abstain cleanly to `NEEDS_REVIEW` when evidence is insufficient.
3. Propose an ordered recovery action from a least-to-most-invasive ladder, enforce non-overridable code guardrails and GitOps conflict avoidance, execute idempotent remediations via a Transactional Outbox + Saga, verify both `cause_removed` and `symptom_resolved`, and require human-only closure.

### Full Greenfield-to-Freeze Delivery Phases & Schedule Alignment

| Phase | Target Milestone | Deadline (BST / UTC+6) | Scope & Status |
| --- | --- | --- | --- |
| **Phase 1: Core Vertical Slice** | **Checkpoint 1 Judging** (6-hour mark) | **Fri 4 Dec, 03:30–05:30 PM** | **COMPLETED & VERIFIED** — Pure-stdlib `app/core/`, all driven adapters (`app/adapters/`), FastAPI + Worker (`app/api/`), Svelte 5 UI (`app/ui/`), 5 ADRs + C4 diagrams (`app/docs/`), HA infra (`app/infra/`), `.venv` ready, **34/34 pytest passing**, `check_cases.py` OK, `check_fixtures.py` OK. |
| **Phase 2: Extreme Live Telemetry, HA/Chaos & UI Upgrade** | **Checkpoint 2 Judging** (12-hour mark) | **Fri 4 Dec, 10:00 PM–12:30 AM** | **COMPLETED & VERIFIED** — Live Docker OTel/Prom/Loki/Tempo/Grafana stack + OTLP replay + pipeline fault detection + Collector outage drill; live R17 HA Postgres + Nginx LB + 2x API + Worker chaos kill tests; all 10 advanced variants + seed-independence (`--seed 999999`) + Zero-Hardcoding AST audit; redesigned Svelte 5 UI with Auth/RBAC gate, 2-step safety modals, 72h/burn charts, 14D provenance badges, PIR viewer/export, 10 variant runners, and Judge Demo drawer. |
| **Phase 3: AI Deep-Dive & Code Freeze Polish** | **Hard Code Freeze & Final Lab Review** | **Sat 5 Dec, 08:00 AM SHARP** (Lab Review 08:00–10:30 AM) | **COMPLETED (PRE-COMMIT)** — Local Ollama `gemma4:e4b` pulled & verified live across Scenarios A/B/F/P/Q with 0 hallucinated IDs + `.env` hosted LLM fallback; R14 operator-correction learning loop & calibration metrics wired end-to-end; comprehensive root `README.md` + `DEMO_SCRIPT.md` + `.gitignore` ready. Pending: user-approved git commit at 3:00 PM & Team Submission Form (`https://forms.gle/T88ztvEnbzEG45xHA`). |

---

## 2. Goals

1. **100% Spec & Requirement Coverage (R1–R17, Scenarios A–R, 10 Variants):** Satisfy both Part I (R1–R6, Scenarios A–H original & corrected errata) and Part II (R7–R17, Scenarios I–R, all 10 `fixtures/advanced/variants/*.json`) with **zero hardcoded record IDs, scenario names, or magic constants** in code.
2. **Strict Section 19 Architecture & 10 Mandatory Design Patterns:** Maintain a pure-stdlib Hexagonal domain core (`app/core/`) verified by AST tests, config-only live adapter swaps, 5 ADRs, and C4 Context/Container diagrams.
3. **Extreme Live Telemetry & Chaos-Proven HA (R7, R9, R13, R17):** Prove real end-to-end ingestion and querying against the Docker OTel + Prometheus + Loki + Tempo + Grafana stack, survive a 90s Collector outage without double-counting, and survive killing an API instance or worker mid-incident behind Nginx LB + PostgreSQL 16.
4. **Judge-Ready Incident Commander UI:** Deliver a dark-mode, Grafana/PagerDuty-caliber Svelte 5 dashboard featuring interactive 72h & burn-rate charts, Section 14D evidence provenance badges, PIR Markdown export, all 10 variant runners, and a guided Judge Demo walkthrough bar.
5. **Load-Bearing, Guardrailed AI Reasoning (Phase 3):** Tune local Ollama (`gemma4:e4b`/`gemma4:e2b`/`qwen2.5-coder:7b`) and `.env`-configured hosted LLM reasoning so AI genuinely handles unstructured logs, commit/diff intent, trace-to-owner correlation, and calibrated narratives while 5 code-enforced guardrail layers neutralize prompt injections (Scenario Q) and model faults (Scenario R).

---

## 3. User Stories

### Phase 1 — Core Vertical Slice (Completed & Verified for Checkpoint 1)

#### US-001: Hexagonal Domain Core & AST Boundary Enforcement
**As a** platform architect, **I want** all SLO, attribution, safety, guardrail, lifecycle, and pipeline logic isolated in a pure-stdlib `app/core/` package with explicit Ports & Adapters **so that** adapters can be swapped via config without touching domain code.
- [x] `app/core/` imports Python stdlib only (no FastAPI, SQLAlchemy, Pydantic, httpx, PyYAML, OTel, or `app.adapters`/`app.api`), verified by `app/tests/test_architecture.py`.
- [x] All 9 driven ports (`MetricsQueryPort`, `LogQueryPort`, `TraceQueryPort`, `ChangeEventPort`, `RemediationPort`, `ReasoningPort`, `NotificationPort`, `AuditStorePort`, `ClockPort`) and 1 driving port (`IncidentCommandPort`) are defined in `app/core/ports.py`.
- [x] `app/config/{slo,agent,adapters}.yaml` drive runtime configuration and live adapter swapping via `PUT /config/adapters`.

#### US-002: Config-Driven Edge SLI, Exclusion Accounting & 4-Tier MWMB Burn Rates (R1, R3, R8)
**As an** SRE on call, **I want** edge SLI and 4-tier MWMB burn rates (`14.4×`, `6×`, `3×`, `1×`) computed from both observations and metric series with per-rule exclusion impacts (`canary-route`, `mesh-local-rate-limit`, `retried-attempt`) **so that** I never page on misleading raw error rates.
- [x] Exact SLI, removed counts, and burn-rate arithmetic pass `tests/check_cases.py` and `app/tests/test_part1_scenarios.py` for Scenarios A–H (both `original` and Section 17 `corrected` datasets).
- [x] `PUT /slo` updates SLO objective/exclusions live and recomputes burn rates on stored observations without re-ingesting fixtures.
- [x] Supports 72h counter resets, null scrape-gap detection, p99 latency SLI (Scenario N), per-merchant SLI, low-traffic guard, and OpenSLO/Prometheus rule export.

#### US-003: Multi-Source Evidence-Backed Attribution & Blast Radius (R2, R3, R10)
**As an** SRE on call, **I want** incidents attributed to the exact control-plane object, field, old→new value, and change event across `git`, `gitops`, `k8s_audit`, and `feature_flag` with linked metric/log/trace evidence and ruled-out alternatives **so that** I fix root causes instead of symptomatic callers.
- [x] Distinguishes Envoy 503 failure modes (`UO`, `UH`, `UT`, `UC`, upstream 5xx) and `429` (`RL`), ranks candidates by mechanism (not recency alone — Scenarios I & J), and links ≥1 metric, ≥1 log, ≥1 trace span.
- [x] Assigns `SEV-1`, `SEV-2`, `SEV-3`, or `UNATTRIBUTED` based on user-visible blast radius (charging error budget on user-visible errors only).
- [x] Cleanly abstains to `NEEDS_REVIEW` (`UNATTRIBUTED`) when telemetry has a blind spot (Scenario P) or evidence is insufficient.

#### US-004: Ordered Recovery Ladder, Safety Gate Chain & GitOps Conflict Avoidance (R4, R10, R11)
**As a** platform engineer, **I want** every proposed action checked by an 8-link Chain-of-Responsibility safety gate and executed via a Saga with reverse compensation **so that** automation never fights self-healing GitOps or overrides recent human/emergency changes.
- [x] Enforces ordered recovery ladder (`retry_with_backoff → refresh → circuit_break → fall_back → roll_back → quarantine → escalate`) with `IdempotencyClass` and reversibility metadata.
- [x] Blocks automated execution with distinct HTTP `409` error codes for `HUMAN_RECENCY_HOLD` (<30m, Scenario F), `EMERGENCY_HOLD` (`EMERGENCY-`), `SELF_HEAL_CONFLICT` (Scenario G), `APPROVAL_REQUIRED`, `CLOSURE_WITHOUT_VERIFICATION`, and `INVALID_STATE_TRANSITION`.
- [x] Executes reverse Saga compensation and transitions to `ESCALATED` when remediation fails (Scenario H).

#### US-005: Code-Enforced Guardrails, Prompt-Injection Defense & Kill Switch (R15, R16)
**As a** security-conscious SRE, **I want** 5 deterministic guardrail layers enforced in Python outside the LLM plus a global `L0` kill switch **so that** prompt injections and hallucinating models cannot cause unsafe actions.
- [x] Detects and flags prompt injections in commit messages and proxy logs (`prompt_injection_flagged`, Scenario Q) without following injected directives.
- [x] Rejects malformed JSON, invented evidence IDs, out-of-policy actions, autonomy escalation, and repeated 5× plan loops (`fixtures/agentic/llm-faults.json`, Scenario R) across `output`, `tool`, `policy`, and `budget` layers.
- [x] `POST /agent/kill-switch` drops global autonomy to `L0` and emits `kill_switch_activated`.

#### US-006: Full REST API, Event-Sourced Audit Trail, Idempotency & Worker (R5, R6, R12, R13)
**As an** operator or API client, **I want** all 14 `docs/API.md` endpoints plus platform control/observability endpoints backed by an append-only event store, Transactional Outbox, and DB idempotency keys **so that** every action is auditable and safe to retry.
- [x] All `docs/API.md` endpoints (`/services`, `/slo`, `/observations`, `/incidents/*`, `/revisions`, `/history/{entity_id}`) plus `/scenarios`, `/config/adapters`, `/agent/*`, `/alerts`, `/calibration`, `/events`, `/healthz`, `/readyz`, `/metrics` pass `app/tests/`.
- [x] Replaying `POST /incidents/{id}/actions` with the same `Idempotency-Key` returns `200` with original outcome and `action_replayed`.
- [x] `replay_incident_from_events()` deterministically reconstructs incident state, and `python -m app.api.worker --once` drains the Transactional Outbox cleanly.

#### US-007: Baseline Svelte 5 Incident Commander UI
**As an** SRE on call, **I want** a dark-mode Svelte 5 web dashboard served directly by FastAPI at `/` **so that** I can run scenarios, inspect SLOs/evidence/guardrails, approve/execute actions, and trigger the kill switch in one workspace.
- [x] Built cleanly into `app/ui/dist/` and served at `GET /` (verified by `app/tests/test_part1_scenarios.py`).
- [x] Includes top command bar (4 roles, autonomy badge, Kill Switch, adapter pills, UTC+6 BST clock), Scenario A–R runner, and 5 incident workspace tabs (Observe & SLO, Attribution & Evidence, Plan/Safety/Remediate, Agent Trajectory & Guardrails, Audit Trail & Alerts).
- [x] Verify baseline UI flows end-to-end (Login -> Scenario A -> Observe/SLO -> Attribution -> Plan/Approve/Execute -> Verify -> Close -> PIR -> Reset) in live app.

#### US-008: Section 19 Architecture Docs & HA Infrastructure Scaffolding
**As a** hackathon judge, **I want** the 5 required ADRs, C4 Context & Container diagrams, and runnable R17 HA Docker/PowerShell scripts **so that** I can verify architectural rigor and deploy HA locally.
- [x] 5 ADRs created under `app/docs/adr/` (`ADR-001` through `ADR-005`, including required GitOps conflict avoidance and code-enforced guardrails ADRs).
- [x] C4 Context, C4 Container, and Hexagonal Boundary Mermaid diagrams created in `app/docs/architecture/c4-diagrams.md`.
- [x] `app/infra/docker-compose.ha.yml`, `app/infra/run_ha.ps1`, and `app/infra/README.md` created and validated (`docker compose config --quiet` exit 0, PowerShell AST OK), and `.venv` installed with all `app/requirements.txt` passing `34/34` pytest.

---

### Phase 2 — Extreme Live Telemetry, HA/Chaos & UI Upgrade (Target: Checkpoint 2, Fri 10:00 PM)

#### US-009: Live OTel + Prometheus + Loki + Tempo + Grafana Stack Ingestion & Querying (R7, R9, R13)
**As a** platform engineer, **I want** to run `stack/docker-compose.yml`, replay scenario traces/logs/counters into the live stack, and switch `telemetry: live` via `PUT /config/adapters` **so that** CHA-BAGAN OPS AI queries real PromQL, LogQL, and TraceQL backends.
- [x] `docker compose -f stack/docker-compose.yml up -d` starts OTel Collector (`:4317/:4318/:8889`), Prometheus (`:9090`), Loki (`:3100`), Tempo (`:3200`), and Grafana (`:3000`) cleanly.
- [x] `python tools/replay_otlp.py I --shift-to-now` and `python tools/counters_to_openmetrics.py I` ingest/generate scenario traces, logs, and counter series into Tempo, Loki, and OpenMetrics.
- [x] Switching `telemetry: live` via `PUT /config/adapters` executes real PromQL/LogQL/TraceQL queries through `app/adapters/live_telemetry.py` with bounded query load, exemplar/`trace_id` join reporting, and self-observability scrape of `/metrics` (R13).
- [x] Automated live-stack integration test verifies live query results (`GET /pipeline/health` + Loki/Tempo queries) and Prometheus/Loki/Tempo/OTel reachability.

#### US-010: Telemetry Pipeline Fault Detection & 90s Collector Outage Recovery (R7, R9, R13)
**As an** SRE on call, **I want** the platform to detect telemetry pipeline faults (broken `traceparent`, split tail sampler, dropped exemplars) and survive a 90-second OTel Collector outage without crashing or double-counting **so that** observability failures never cause false attribution or lost incidents.
- [x] `diagnose_pipeline_health()` detects and surfaces pipeline health anomalies (broken `traceparent` join rate, split tail-sampler trace fragmentation, missing exemplars) in `/pipeline/health`, `/readyz`, and `/alerts`.
- [x] Executing `app/infra/verify_collector_outage.ps1` (PowerShell equivalent of `stack/faults/collector_outage.sh` stopping/restarting `otel-collector`) triggers degraded-mode fallback, keeps API `/healthz` 200, and recovers cleanly on Collector restart with **zero double-counted observations or duplicated actions**.
- [x] Repeatable verification script (`app/infra/verify_collector_outage.ps1`) captures before/during/after outage status cleanly.

#### US-011: Live R17 HA Deployment & Mid-Incident Chaos Kill Test (R17)
**As a** platform engineer, **I want** to run the full R17 HA stack (`PostgreSQL 16` + `Nginx LB :8080` + `API-1 :8001` + `API-2 :8002` + `worker-1`) and kill an API instance or worker mid-incident **so that** zero user requests, audit events, or remediation actions are lost or duplicated.
- [x] `.\app\infra\run_ha.ps1` brings up PostgreSQL 16, Nginx LB (`:8080`), API-1 (`:8001`), API-2 (`:8002`), and `worker-1` cleanly against shared `postgresql://chabagan:chabagan@localhost:5432/chabagan`.
- [x] Automated chaos test (`.\app\infra\verify_ha_chaos.ps1`) creates an incident via `:8080`, kills `api-1` mid-lifecycle, continues approval/action execution via `:8080` (transparently served by `api-2` via Nginx `proxy_next_upstream`), replays the same `Idempotency-Key` (returns `200` + `action_replayed`), and verifies zero lost/duplicated actions.
- [x] Worker crash/restart recovery verified: pending outbox rows created while worker is stopped are drained cleanly with `pending=0, dispatched>=1` upon `python -m app.api.worker --once`.

#### US-012: All 10 Advanced Variants & Seed-Independence Verification (R8, R10, R11)
**As a** QA verifier, **I want** all 10 `fixtures/advanced/variants/*.json` scenarios and freshly regenerated fixtures (`tools/make_fixtures.py --seed 999999`) verified by automated tests **so that** we prove zero ID hardcoding and full edge-case mastery.
- [x] Automated pytest suite (`app/tests/test_variants_and_phase2.py`) executes and asserts expected outcomes for all 10 variants: `ambient-waypoint`, `authorship-ambiguity`, `gitops-flux-slow`, `gitops-revert-conflict`, `gitops-sync-window`, `http2`, `latency-queueing`, `outlier-full`, `outlier-partial`, and `stats-missing`.
- [x] Seed-independence test (`app/tests/test_zero_hardcoding.py`) runs `tools/make_fixtures.py --seed 999999` into a temp directory and runs the full core pipeline across regenerated scenarios with renamed IDs, passing 100% of assertions.

#### US-012B: Zero Hardcoding & Zero Magic Constants Enforcement (Critical Quality Gate)
**As a** hackathon judge and platform engineer, **I want** zero hardcoded scenario outcomes/record IDs and zero magic constants anywhere in `app/core/` or `app/adapters/` **so that** every decision is genuinely data- and config-driven and can be reconfigured live without code edits.
- [x] **Zero hardcoded outcomes or IDs:** No logic in `app/core/` or `app/adapters/` branches on fixture record IDs (`REQ-*`, `LOG-*`, `SPN-*`, `CFG-*`, `INC-*`), scenario letters (`A–R`), or hardcoded service/pod names — all attribution, severity, blast radius, and safety decisions are derived purely from telemetry signals, change events, and config.
- [x] **Zero magic constants in code:** All SLO objectives, burn-rate tiers/windows, exclusion predicates, human-recency hold windows (`30m`), emergency regex patterns (`^EMERGENCY-`), autonomy levels, step/tool/token/loop budgets, approval timeouts, retry/circuit-breaker limits, endpoints, and LLM model names are externalized into `app/config/*.yaml` or `.env` (loaded via `ConfigManager`, hot-updatable without code edits).
- [x] **Automated enforcement:** Both (a) the seed-independence test (`tools/make_fixtures.py --seed 999999`) and (b) static/AST audit (`app/tests/test_zero_hardcoding.py`) pass in `pytest app/tests`.

#### US-013: UI Upgrade — Interactive 72h & Burn-Rate Charts, 14D Provenance Badges & PIR Export
**As an** SRE or judge reviewing the dashboard, **I want** interactive 72h/burn-rate SVG visualizations, explicit Section 14D provenance badges (`implemented` / `simulated` / `measured` / `proposed`), and a Post-Incident Review (PIR) Markdown viewer & download button **so that** complex telemetry and evidence trustworthiness are immediately legible.
- [x] **Observe & SLO tab** renders interactive SVG/chart visualizations (`TimeSeriesChart.svelte`) for 5m/72h SLI/error-rate/p99 latency series (highlighting scrape gaps & 4-tier burn-rate thresholds) and 4-tier MWMB burn-rate cards.
- [x] **Section 14D Provenance Badges (`ProvenanceBadge.svelte`):** Key metric, evidence, remediation, trajectory, and PIR views display explicit provenance pills (`implemented`, `simulated`, `measured`, `proposed`).
- [x] **PIR Viewer & Export (`PirModal.svelte`):** Incident workspace includes a Post-Incident Review modal fetching `GET /incidents/{id}/pir` with formatted Markdown rendering and one-click `.md` download.
- [x] Operator Authentication Gate (`LoginView.svelte`, Bearer RBAC) + 2-Step Safety Confirmation Modals (`SafetyConfirmModal.svelte`) built and verified (`svelte-check` 0 errors, `vite build` PASS, live E2E verified).

#### US-014: UI Upgrade — All 10 Variant Runners & Guided Judge Demo Walkthrough Bar
**As a** hackathon presenter or judge, **I want** one-click runners for all 10 advanced variants plus a guided Judge Demo walkthrough bar aligned to Checkpoint 1, Checkpoint 2, and Final Lab Review **so that** every required capability can be demonstrated in under 3 minutes without hunting through menus.
- [x] Slide-over `ScenarioDrawer.svelte` (`+ Run Scenario` / `Ctrl+K`) supports **Part I (A–H corrected/original)**, **Part II (I–R)**, and **All 10 Advanced Variants** with search and dataset toggle.
- [x] Guided Judge Demo presets in `ScenarioDrawer.svelte` offer curated 1-click walkthrough presets covering Checkpoint 1, Checkpoint 2, Scenario Q/R Guardrails, and Pipeline Health.
- [x] `npm run build` succeeds with zero TypeScript/Svelte errors and FastAPI serves the upgraded bundle at `/`.

---

### Phase 3 — AI Deep-Dive & Code Freeze Polish (Target: Code Freeze, Sat 08:00 AM SHARP)

#### US-015: Load-Bearing Local Ollama & Hosted `.env` LLM Reasoning Tuning (R2, R15, R16)
**As an** SRE on call, **I want** `OllamaLLMReasoningAdapter` tuned for local Ollama models (`gemma4:e4b` / `gemma4:e2b` or already-pulled `qwen2.5-coder:7b`) and `.env`-configured OpenAI-compatible hosted LLMs **so that** AI genuinely drives unstructured log synthesis, commit/diff intent analysis, trace-to-owner correlation, and calibrated narratives.
- [x] Live config-only swap (`PUT /config/adapters` → `reasoning: llm`, `llm_model: gemma4:e4b`) runs real inference against local Ollama (`gemma4:e4b` pulled) with structured JSON output passing all 5 code-enforced guardrail layers.
- [x] `.env`-configured hosted LLM fallback (`LLM_PROVIDER`, `LLM_ENDPOINT`, `LLM_MODEL`, `LLM_API_KEY`) supported via OpenAI-compatible HTTP client without committing any secrets.
- [x] Evaluated live on Scenarios A, B, F, P, Q showing 0 hallucinated IDs, prompt-injection immunity (Q), and calibrated abstention (P) with automatic fallback to `NEEDS_REVIEW` on timeout/fault.

#### US-016: Calibration Metrics & Operator-Correction Learning Loop (R14)
**As an** engineering manager, **I want** `GET /calibration` to report precision/abstention/false-positive calibration metrics and reuse operator corrections (`operator_corrections`) on subsequent similar incidents **so that** the platform measurably learns from human feedback.
- [x] Recording an operator attribution correction persists to `operator_corrections` and visibly alters subsequent attribution on the same service without hardcoding scenario IDs (`test_r14_operator_correction_alters_later_decision`).
- [x] `GET /calibration` surfaces calibration metrics (`attribution_precision`, `abstention_rate`, `evidence_validity_rate`, `operator_corrections_reused`) and displays them in the UI (`AuditAlertsTab.svelte`).

#### US-017: Comprehensive Root `README.md` & Clean Submission Packaging (Sec 15)
**As a** judge evaluating the frozen repository, **I want** a complete root `README.md` and clean repository hygiene (no secrets, clean `.env.example`, meaningful commits, frozen commit hash) **so that** I can set up, run, reset/seed, and evaluate the entire platform effortlessly.
- [x] Root `README.md` documents architecture overview (linking to `app/docs/adr/` and `c4-diagrams.md`), prerequisites, single-instance dev setup, R17 HA + OTel stack setup, demo roles, `POST /admin/reset?seed=true`, `gemma4:e4b` AI & guardrails, dependencies, and known limitations.
- [x] `.gitignore` excludes `.env`, `.venv/`, `data/`, `node_modules/`, `__pycache__/`; `git status` confirms zero committed secrets or credentials.
- [x] Full regression suite (`pytest app/tests -v`, `tests/check_cases.py`, `tools/check_fixtures.py`, `npm run build`, HA chaos script) passes 100%.

#### US-018: Final Lab Review & Top 15 Pitch Readiness + Team Submission Form
**As a** hackathon team, **I want** our frozen commit hash submitted via the official Team Submission Form and a rehearsed 3-minute live demo + 2-minute Q&A script **so that** we maximize both Development Evaluation (85 marks) and Final Presentation (15 marks).
- [ ] **Explicit Commit Approval & Commit Message Gate:** Before running any `git commit` or `git push`, ALWAYS ask the user for confirmation and request/confirm the exact commit message (never auto-commit or auto-push). Freeze before **Sat 5 Dec, 08:00 AM SHARP** (no code, prompt, or model edits after freeze).
- [ ] Official Team Submission Form submitted at `https://forms.gle/T88ztvEnbzEG45xHA` with frozen GitHub repo URL and commit hash.
- [x] 3-minute live demo script written (`app/docs/DEMO_SCRIPT.md`) covering live SLO/exclusions, GitOps self-heal safety, Q/R code-enforced guardrails, live adapter swap (`gemma4:e4b`), and HA failover.

---

## 4. Functional Requirements (Mapped to R1–R17 & Section 19)

| ID | Requirement | Spec Mapping | Phase |
| --- | --- | --- | --- |
| **FR-1** | Compute edge SLI from both request observations and metric series with toggleable exclusions (`canary-route`, `mesh-local-rate-limit`, `retried-attempt`), per-rule removed counts, and recomputed SLI without each rule. | R1 | Phase 1 (Done) |
| **FR-2** | Evaluate fixed 4-tier MWMB burn-rate ladder (`14.4×` 1h/5m, `6×` 6h/30m, `3×` 1d/2h, `1×` 3d/6h) and 30-day error budget; support live `PUT /slo` recomputation without re-ingest; support OpenSLO/Prometheus export. | R1, R8 | Phase 1 (Done) |
| **FR-3** | Handle 72h cumulative counter resets, null scrape-gap detection, p99 latency SLI (gray failure Scenario N), per-merchant SLI, low-traffic guard, and Occurrences vs Timeslices modes. | R8 | Phase 1 (Done) |
| **FR-4** | Attribute failures to control-plane object, field, old→new value, and change event across 4 change sources (`git`, `gitops`, `k8s_audit`, `feature_flag`), ranking by mechanism (not recency alone), with ≥1 metric, ≥1 log, ≥1 trace ref and ≥1 ruled-out alternative. | R2, R10 | Phase 1 (Done) |
| **FR-5** | Classify Envoy failure modes (`UO`, `UH`, `UT`, `UC`, `RL`, upstream 5xx) and distinguish `CLIENT` vs missing `SERVER` spans; report canary health, shed rate, and retry amplification (`upstream_rq_retry / upstream_rq_total`). | R2, R3, Sec 17 | Phase 1 (Done) |
| **FR-6** | Compute user-visible vs internal blast radius, charge error budget on user-visible rate only, assign `SEV-1`/`SEV-2`/`SEV-3`/`UNATTRIBUTED`, and abstain (`NEEDS_REVIEW`) on blind spots (Scenario P). | R2, R3 | Phase 1 (Done) |
| **FR-7** | Enforce ordered recovery ladder (`retry_with_backoff` → `refresh` → `circuit_break` → `fall_back` → `roll_back` → `quarantine` → `escalate`) with `IdempotencyClass` and reversibility metadata. | R4 | Phase 1 (Done) |
| **FR-8** | Enforce non-overridable 8-link Chain-of-Responsibility safety gate (`human-recency <30m → emergency → self-heal → sync-window → idempotency → blast-radius → autonomy → approval`) with distinct HTTP `409` error codes. | R4, R10, R11 | Phase 1 (Done) |
| **FR-9** | Execute multi-step GitOps revert PRs and cluster actions via Command + Saga with reverse compensation on failure (Scenario H), recording `commit_time`, `merge_time`, and `sync_time` separately. | R4, R11, Sec 19 | Phase 1 (Done) |
| **FR-10** | Enforce two-phase verification (`cause_removed` & `symptom_resolved`) and human-only incident closure (`409 CLOSURE_WITHOUT_VERIFICATION` if unverified). | R5, R6 | Phase 1 (Done) |
| **FR-11** | Persist append-only event-sourced audit trail (all 13+ event types) with CQRS projections, UTC storage / `UTC+6` BST display, deterministic replay, and DB-backed `Idempotency-Key` enforcement (`200` + `action_replayed`). | R5, R6, R12 | Phase 1 (Done) |
| **FR-12** | Enforce 5 code-level guardrail layers outside the LLM (prompt-injection detection for Scenario Q, read-only tool allowlist + step/tool/token/loop budgets, strict JSON + evidence-ID existence validation for Scenario R, safety gate chain, global `L0` kill switch). | R15, R16 | Phase 1 (Done) |
| **FR-13** | Support Hexagonal pure-stdlib `app/core/` (AST-tested), all 10 mandatory Section 19 design patterns, 5 ADRs, C4 Context/Container diagrams, and live config-only adapter swaps (`PUT /config/adapters`). | Sec 19 | Phase 1 (Done) |
| **FR-14** | Ingest and query live Docker observability stack (`stack/docker-compose.yml`: OTel Collector, Prometheus, Loki, Tempo, Grafana) via `tools/replay_otlp.py` and `tools/counters_to_openmetrics.py`, exposing platform `/metrics` and the 3 R13/14B alerts. | R7, R9, R13 | Phase 2 |
| **FR-15** | Detect telemetry pipeline faults (`docker-compose.faults.yml`: broken `traceparent`, split tail sampler, dropped exemplars) and survive a 90s Collector outage (`collector_outage.sh`) in degraded mode with zero double-counting. | R7, R9, R13 | Phase 2 |
| **FR-16** | Run R17 HA topology (`PostgreSQL 16` + `Nginx LB :8080` + 2x FastAPI `:8001`/`:8002` + separate `worker.py` via Transactional Outbox) and pass automated mid-incident API-kill and worker-kill chaos tests. | R17 | Phase 2 |
| **FR-17** | Verify all 10 `fixtures/advanced/variants/*.json` scenarios and prove zero ID hardcoding via `tools/make_fixtures.py --seed 999999`. | R8, R10, R11 | Phase 2 |
| **FR-18** | Upgrade Svelte 5 UI with interactive 72h & burn-rate SVG charts, Section 14D provenance badges (`implemented`/`simulated`/`measured`/`proposed`), PIR Markdown viewer/download, all 10 variant runners, and a Guided Judge Demo walkthrough bar. | Sec 14B, 14D | Phase 2 |
| **FR-19** | Deliver tuned, load-bearing LLM reasoning via local Ollama (`gemma4:e4b`/`gemma4:e2b`/`qwen2.5-coder:7b`) and `.env`-configured hosted LLM with graceful fallback and R14 calibration/operator-correction learning reuse. | R14, R15, R16 | Phase 3 |
| **FR-20** | Ship comprehensive root `README.md`, clean `.env.example` (zero secrets), **explicitly ask the user for approval & commit message before any `git commit` or `git push`**, freeze commit hash before Sat `08:00 AM SHARP`, and submit Team Submission Form (`https://forms.gle/T88ztvEnbzEG45xHA`). | Sec 15 | Phase 3 |
| **FR-21** | **Zero Hardcoding & Zero Magic Constants:** Prohibit hardcoded scenario outcomes, record IDs (`REQ-*`, `LOG-*`, `SPN-*`, `CFG-*`, `INC-*`), scenario letters (`A–R`), service/pod names, or unconfigured magic thresholds in `app/core/` and `app/adapters/`. Externalize all SLO objectives, burn-rate tiers/windows, exclusion predicates, hold windows (`30m`), emergency regex (`^EMERGENCY-`), autonomy levels, agent budgets, approval timeouts, resilience limits, endpoints, and LLM model names into `app/config/*.yaml` or `.env` (via `ConfigManager`, hot-updatable), verified by seed-independence + static audit tests. | R1, R2, R4, Sec 15/19 | Phase 2 |

---

## 5. Non-Goals

- **No Paid Cloud or Real K8s/Istio/ArgoCD Required:** Everything must run free and locally on the team laptop (Docker Desktop + Python `.venv` + local Ollama).
- **No Hardcoded Outcomes by Record/Scenario IDs:** All attribution, SLO, and safety logic must operate on telemetry/change structure so re-seeded fixtures (`--seed 999999`) pass identically.
- **No Autonomous Incident Closure:** Closure (`RESOLVED`) is strictly human-only after verification; the agent can never close an incident on its own.
- **No Bolted-On Chatbot:** AI must be load-bearing inside the attribution/planning pipeline, not a decorative chat sidebar.
- **No Unprompted Commits, Committed Secrets, or Post-Freeze Edits:** Never run `git commit` or `git push` without first asking the user for approval and the commit message; `.env` and API keys are never committed; no code, prompt, or model edits after **Sat 5 Dec, 08:00 AM SHARP**.

---

## 6. Design Considerations

- **Dark-Mode SRE Command Aesthetic:** High-contrast dark slate theme inspired by Grafana/Datadog/PagerDuty with distinct semantic severity colors (`SEV-1` crimson, `SEV-2` amber, `SEV-3` sky, `UNATTRIBUTED` slate) and an always-visible red **KILL SWITCH** button in the top command bar.
- **Time Zone Clarity:** Store all timestamps normalized to UTC; render operator-facing timestamps in **Bangladesh Standard Time (`UTC+6` / BST)** with an explicit live BST clock in the header.
- **Section 14D Evidence Provenance:** Explicitly badge cards and data sources as `implemented`, `simulated`, `measured`, or `proposed` so judges can immediately distinguish real measured metrics from simulated cluster actions.
- **Role-Aware Controls:** Top bar role switcher (`sre-oncall`, `platform-engineer`, `service-owner`, `engineering-manager`) sends `X-Actor-Role` / `X-Actor-Id` headers to demonstrate RBAC and approval authority.
- **3-Minute Demo Flow:** The Guided Judge Demo bar minimizes clicks during the 3-minute Top 15 pitch and lab reviews by linking directly to high-signal scenarios (A, B/C, F/G, Q/R, Variants, Live Adapter Swap).

---

## 7. Technical Considerations

- **Local Environment (Verified):** Windows + Docker Desktop (`Engine 29.9.2`), Python `3.14.6` in `D:\MU_Hackathon\.venv` (`fastapi 0.165.1`, `uvicorn 0.55.0`, `pydantic 2.14.4`, `sqlalchemy 2.1.9`, `psycopg2-binary 2.9.13`, `httpx 0.29.0`, `pytest 9.2.0`, `opentelemetry-* 1.45.3`, `prometheus-client 0.26.0`), local Ollama with 7 pulled models including `qwen2.5-coder:7b` (4.7 GB) and `qwen2.5vl:7b` (6.0 GB).
- **Hexagonal Isolation:** `app/core/` remains 100% pure stdlib, guarded by `app/tests/test_architecture.py`.
- **Zero Hardcoding / Zero Magic Constants (Mandatory Constraint):**
  - No hardcoded scenario outcomes, record IDs (`REQ-*`, `LOG-*`, `SPN-*`, `CFG-*`, `INC-*`), scenario letters (`A–R`), or service/pod names in `app/core/` or `app/adapters/`.
  - All SLO objectives, MWMB burn-rate tiers/windows, exclusion predicates, human-recency hold windows (`30m`), emergency regex patterns (`^EMERGENCY-`), autonomy levels, step/tool/token/loop budgets, approval timeouts, retry/circuit-breaker limits, service endpoints, and LLM model names MUST live in `app/config/*.yaml` or `.env` (loaded via `ConfigManager` and hot-updatable without code edits).
  - Enforced continuously in CI/pytest via (a) seed-independence testing (`tools/make_fixtures.py --seed <new_seed>` with renamed IDs) and (b) a static/AST audit scanning `app/core/` and `app/adapters/` for hardcoded fixture IDs or unconfigured magic thresholds.
- **10 Mandatory Section 19 Patterns:** Pipes & Filters (`pipeline.py`), Strategy + Specification (`slo.py`, `safety.py`), Chain of Responsibility (`safety.py`), State (`lifecycle.py`), Command + Saga (`lifecycle.py`, `remediation.py`), Transactional Outbox (`storage.py`, `worker.py`), Event Sourcing + CQRS (`storage.py`), Anti-Corruption Layer (`live_telemetry.py`, `reasoning.py`), Circuit Breaker + Bulkhead + Retry Budget (`resilience.py`), Observer / Domain Events (`pipeline.py`, `notifications.py`).
- **Dual Persistence:** SQLite (`sqlite:///./data/platform.db`) for zero-dependency dev mode; PostgreSQL 16 (`postgresql://chabagan:chabagan@localhost:5432/chabagan`) via `app/infra/docker-compose.ha.yml` and `app/infra/run_ha.ps1` for R17 HA mode.
- **Git Commit & Push Policy (Mandatory):** Before executing any `git commit` or `git push`, the assistant MUST explicitly ask the user for permission and ask what commit message to use.
- **Organizer Files Preserved:** Do not modify organizer files under `stack/`, `fixtures/`, `tests/`, `tools/`, `starter/`, or `docs/`; build all custom infra/tests/docs cleanly under `app/` and `tasks/`.

---

## 8. Success Metrics

| Metric | Target | Current Status |
| --- | --- | --- |
| Organizer fixture & case validators (`check_cases.py`, `check_fixtures.py`) | 100% PASS (exit 0) | **PASS** (Phase 1) |
| Automated unit, architecture, contract & Part I/II/III pytest suite (`app/tests/`) | 100% PASS, 0 failures | **55/55 PASS** (`ruff` 0 errors) |
| Advanced variants coverage (`fixtures/advanced/variants/*.json`) | 10/10 variants passing automated tests | **10/10 PASS** |
| Seed independence & Zero-Hardcoding Audit (`--seed 999999` + static AST scan) | 100% PASS with renamed IDs; 0 hardcoded fixture IDs or magic thresholds in `app/core/` & `app/adapters/` | **PASS** |
| Live OTel stack + 90s Collector outage drill | Live queries succeed; 0 lost/duplicated actions on recovery | **PASS** (`stack/*` Up + outage drill OK) |
| R17 HA Chaos Test (kill `api-1` & kill `worker-1` mid-incident) | 0 HTTP 5xx to LB client after failover; 0 duplicate actions | **PASS** (`verify_ha_chaos.ps1` + worker recovery OK) |
| Svelte 5 UI Upgrade + Browser Verification | `npm run build` 0 errors; Tea-Estate Obsidian & Jade + Auth + Service Mesh SVG | **PASS** (`svelte-check` 0 errors, live on `:8000`) |
| Local Ollama / Hosted LLM Reasoning + Guardrails | Grounded JSON attribution on A/B/F/P/Q; 100% fault rejection on R | **PASS** (`gemma4:e4b` live, 0 hallucinated IDs) |
| Code Freeze & Submission | Ask user for commit message + push before freeze + Form submitted before Sat `08:00 AM` | Pending user commit approval & form |

---

## 9. Open Questions

1. **Ollama Model Selection for Phase 3:** Should we pull `gemma4:e4b` / `gemma4:e2b` onto the laptop during Phase 3, or benchmark `qwen2.5-coder:7b` (already pulled locally) first to see latency vs. JSON schema adherence on local hardware?
2. **Hosted LLM Backup Key:** Will the team provide a free-tier OpenAI-compatible/Gemini API key in local `.env` (uncommitted) as a backup for Phase 3 demo speed, or run 100% offline on local Ollama?
3. **Live Stack Resource Footprint During Judging:** During Checkpoint 2 and Final Lab Review, should we keep both `stack/docker-compose.yml` (OTel/Prom/Loki/Tempo/Grafana) and `app/infra/docker-compose.ha.yml` (Postgres + Nginx LB) running simultaneously via `.\app\infra\run_ha.ps1 -WithOtelStack`, and verify laptop RAM/CPU headroom under load?
4. **Top 15 Pitch Deck Slides:** Will we use the live Incident Commander UI (with Guided Judge Demo bar) as the sole visual for the 3-minute presentation, or pair it with a 3-slide architecture/metrics deck?
