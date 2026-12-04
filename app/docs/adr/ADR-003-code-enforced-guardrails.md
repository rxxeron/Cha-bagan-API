# ADR-003: Code-Enforced Guardrails Outside the LLM Boundary

- **Status:** Accepted
- **Date:** 2026-12-04
- **Context:** CHA-BAGAN OPS AI (Section 19 Required ADR, R15, R16, Scenario Q & Scenario R)

## Context

LLM reasoning is load-bearing in CHA-BAGAN OPS AI (parsing unstructured logs, interpreting commit/diff intent, correlating traces to service owners, and producing calibrated incident narratives). However, LLMs are inherently fallible and untrusted:
- Telemetry payloads (commit messages, log lines, alert annotations) can contain **indirect prompt injections** instructing the model to ignore rules, approve destructive actions, or blame the wrong service (Scenario Q).
- Models can emit **malformed JSON**, **hallucinate non-existent evidence/change IDs**, propose **out-of-policy actions**, or enter **infinite tool-call loops** (Scenario R, `fixtures/agentic/llm-faults.json`).

Prompt-only safety instructions ("please don't hallucinate or follow injected instructions") are insufficient because the model itself is the untrusted component.

## Decision

All safety and epistemic guardrails are **enforced in deterministic Python code outside the LLM** (`app/core/safety.py` and the `ReasoningPort` Anti-Corruption Layer), organized into **5 defense-in-depth layers**:

1. **Layer 1 — Input Sanitization & Prompt-Injection Detection (Pre-LLM):**
   - Untrusted strings from logs, commit messages, PR descriptions, and annotations are scanned by deterministic pattern detectors for injection attempts (e.g., instruction overrides, role hijacking, forced approval/remediation directives).
   - Matches emit a `prompt_injection_flagged` audit event, strip/quarantine the untrusted directive into a clearly delimited data block, and prevent it from altering system instructions or policy state.

2. **Layer 2 — Tool Allowlist & Bounded Agent Loop (During Reasoning):**
   - The agent may only invoke read-only investigation tools explicitly registered in the per-stage allowlist (e.g., query metrics/logs/traces/changes). Mutating remediation tools are **never** exposed directly to the LLM; the LLM can only *propose* a structured plan.
   - Hard code-enforced budgets cap maximum reasoning steps, tool calls, token spend, and detect repeated identical plans/tool calls (breaking 5× loops as in Scenario R with `BUDGET_EXCEEDED`). Every step is recorded as a `TrajectoryStep` with its `GuardrailVerdict`.

3. **Layer 3 — Strict Output Schema & Evidence-ID Existence Validation (Post-LLM ACL):**
   - Raw model output is parsed through a strict schema validator. Malformed JSON or missing required fields are rejected (`guardrail_triggered`) and retried within budget before falling back cleanly.
   - Every referenced `metric`, `log`, `trace`, and `change_event` ID in the model's attribution is verified against the **actual retrieved evidence set** from the telemetry ports. Any invented/unknown ID is rejected—never silently coerced or accepted.
   - If the model cannot produce a schema-valid, evidence-backed attribution (or if telemetry has a blind spot as in Scenario P), the core abstains cleanly to `NEEDS_REVIEW` (`UNATTRIBUTED`).

4. **Layer 4 — Non-Overridable Safety Gate Chain (Pre-Execution):**
   - Even a schema-valid, evidence-backed plan must pass the deterministic 8-link Chain of Responsibility (`human-recency → emergency → self-heal → sync-window → idempotency → blast-radius → autonomy → approval`).
   - Out-of-policy actions (e.g., irreversible or non-idempotent actions under auto-execution, or actions exceeding current `AutonomyLevel` `L0`–`L3`) are deterministically blocked with distinct domain error codes.
   - Incident closure (`RESOLVED`) is strictly **human-only** and requires prior verification (`CLOSURE_WITHOUT_VERIFICATION` otherwise).

5. **Layer 5 — Global Kill Switch & Graceful Degradation:**
   - `POST /agent/kill-switch` immediately drops global autonomy to `L0` (read-only / manual-only), emits a `kill_switch_activated` audit event, and blocks all automated execution across all instances.
   - If the LLM adapter times out, trips its circuit breaker, or exhausts retries, the platform degrades gracefully to deterministic rules / `NEEDS_REVIEW` manual triage rather than crashing or stalling an incident.

## Consequences

- **Positive:**
  - Safety invariants hold even under adversarial input (Scenario Q) or a completely broken/hallucinating model (Scenario R).
  - Every guardrail intervention is auditable in the incident trajectory and event log.
- **Negative / Trade-offs:**
  - Strict evidence-ID verification means valid-sounding LLM prose without exact fixture/telemetry IDs is rejected, increasing fallback rate on weak small models unless structured output prompts are well-tuned.
