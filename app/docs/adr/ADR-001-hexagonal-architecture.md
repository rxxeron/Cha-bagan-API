# ADR-001: Hexagonal Architecture (Ports & Adapters) with Pure-Stdlib Domain Core

- **Status:** Accepted
- **Date:** 2026-12-04
- **Context:** CHA-BAGAN OPS AI (Section 19 Architecture Requirements, R1–R17)

## Context

CHA-BAGAN OPS AI must operate identically against deterministic offline fixture datasets (Scenarios A–R, including regenerated/re-seeded fixtures during judging) and against live local telemetry, reasoning, and remediation backends (OTel Collector / Prometheus / Loki / Tempo, Ollama local LLMs, Git PR remediation, and PostgreSQL). Judges also test **live config-only adapter swaps** (e.g., swapping `reasoning: rules` ↔ `llm` ↔ `fault`, or `telemetry: fixture` ↔ `live`) without modifying domain logic.

Coupling SLO arithmetic, attribution logic, safety gates, or lifecycle transitions to FastAPI, SQLAlchemy, httpx, or an LLM SDK would make the core untestable in isolation, brittle under live swap, and non-compliant with Section 19.

## Decision

We adopt **Hexagonal Architecture (Ports & Adapters)** with a strict dependency rule:

1. **Pure-Stdlib Domain Core (`app/core/`):**
   - Owns all domain models (`models.py`), port interfaces (`ports.py`), SLO & MWMB burn-rate arithmetic (`slo.py`), attribution & correlation (`attribution.py`), recovery ladder, safety gate chain & guardrails (`safety.py`), incident lifecycle state machine (`lifecycle.py`), and the 8-stage Pipes & Filters pipeline (`pipeline.py`).
   - Imports **Python standard library modules only** (`dataclasses`, `enum`, `typing`, `datetime`, `re`, `math`, `abc`, `uuid`, `json`, `collections`). Zero imports from frameworks, DB drivers, HTTP clients, LLM SDKs, OTel libraries, `app.adapters`, or `app.api`.

2. **Explicit Driven and Driving Ports (`app/core/ports.py`):**
   - **9 Driven Ports:** `MetricsQueryPort`, `LogQueryPort`, `TraceQueryPort`, `ChangeEventPort`, `RemediationPort`, `ReasoningPort`, `NotificationPort`, `AuditStorePort`, `ClockPort`.
   - **1 Driving Port:** `IncidentCommandPort` (invoked by the FastAPI HTTP layer and Svelte 5 UI).

3. **Pluggable Adapters (`app/adapters/`) & Config-Only Swap (`app/config/adapters.yaml` + `PUT /config/adapters`):**
   - **Telemetry (`MetricsQuery`, `LogQuery`, `TraceQuery`, `ChangeEvent`):** `fixture` adapter (reads scenario JSON/JSONL) and `live` adapter (queries Prometheus, Loki, Tempo, and change feeds).
   - **Reasoning:** `rules` (deterministic baseline), `llm` (Ollama / OpenAI-compatible local endpoint with Anti-Corruption Layer), and `fault` (`fixtures/agentic/llm-faults.json` for Scenario R).
   - **Remediation:** `simulated` (in-process mesh/cluster simulator) and `git_pr` (local Git branch/PR revert adapter).
   - **Persistence (`AuditStore`):** `sqlite` (single-instance dev) and `postgres` (R17 HA mode).
   - Every outbound adapter is wrapped with **Circuit Breaker + Bulkhead + Retry Budget** resilience controls so an unhealthy OTel Collector or Ollama instance degrades gracefully rather than cascading.

4. **Automated Architecture Enforcement:**
   - An AST-based architecture test parses every `.py` file under `app/core/` and fails the test suite if any non-stdlib module or `app.adapters`/`app.api` import is detected.

## Consequences

- **Positive:**
  - Domain logic is 100% deterministic, fast to unit test, and immune to external SDK/transport changes.
  - Config-only live adapter swaps (`PUT /config/adapters` or `app/config/adapters.yaml`) require zero changes in `app/core/`.
  - Contract tests can run the same suite against both fixture and live adapters for every port.
- **Negative / Trade-offs:**
  - Requires explicit mapping at the adapter boundary (Anti-Corruption Layer) between external payloads (e.g., legacy Envoy `http.status_code` vs `http.response.status_code`, or raw LLM JSON) and core dataclasses.
  - Slightly more boilerplate for port interfaces and dependency wiring in `app/api/`.
