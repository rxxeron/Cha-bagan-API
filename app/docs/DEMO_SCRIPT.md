# CHA-BAGAN OPS AI — Judge Walkthrough & 3-Minute Demo Script

**Team Runbook for Final Lab Review (85 marks) and Top 15 Grand Finale (15 marks — 3m Demo + 2m Q&A).**

---

## Pre-Flight Checklist (2 Minutes Before Judges Arrive)

1. **Ensure Live Observability Stack is Up** (`~196 MiB` total RAM):
   ```powershell
   docker compose -f stack/docker-compose.yml up -d
   .\.venv\Scripts\python tools/replay_otlp.py I --shift-to-now
   ```
2. **Pre-Warm Ollama (`chabagan-ops:4b` default) So It Never Cold-Starts On Stage**:
   ```powershell
   ollama list   # confirm chabagan-ops:4b is present
   Invoke-RestMethod -Method Post -Uri http://localhost:11434/api/chat -ContentType application/json -Body '{"model":"chabagan-ops:4b","stream":false,"messages":[{"role":"user","content":"ping"}]}' | Out-Null
   ```
3. **Start Platform (Single-Node OR Full R17 HA Mode)**:
   - *Fast single-node:* `.\.venv\Scripts\python -m uvicorn app.api.app:app --host 0.0.0.0 --port 8000` → open `http://localhost:8000`
   - *Full R17 HA mode:* `.\app\infra\run_ha.ps1` → open `http://localhost:8080`
4. **Clean Demo State**: Click Operator Avatar → **`Reset Demo State`** (confirms via 2-step modal → calls `POST /admin/reset?seed=true`). Keep **Scenario A** and **Scenario B** ready in the sidebar.
5. **Pre-run `.\app\infra\verify_ha_chaos.ps1` in a side terminal tab** so you can flash the verified HA failover + idempotency proof in 10 seconds without waiting for Docker restarts on stage.

---

## The 3-Minute Grand Finale Script (4 High-Impact Beats — Zero Filler)

> **Pacing rule:** Never wait silently on a 20-second local LLM call. Trigger Scenario Q only if Ollama is pre-warmed, and narrate the prompt-injection banner + architecture while it completes — or show a pre-run LLM incident trajectory alongside live `fault` guardrail replay (instant).

### Beat 1 `[0:00 – 0:45]` — The Problem, RBAC & True Edge SLO vs. Noise (R1, R3, R8)
- **Hook (10s):** *"In a Sylhet tea garden, the sardar runs daily work inside strict boundaries, while the owner holds final authority. CHA-BAGAN OPS AI brings bounded autonomy to Kolapata Pay's FinTech payment mesh."*
- **Show:** Sign in as **`SRE on call`** (`HMAC-SHA256` Bearer session, fail-closed API, HA-shared logout revocation, tamper-evident hash-chained `audit_ledger`).
- **Compare Scenario B vs. Scenario A:**
  - **Scenario B:** Raw errors look like `14.2%` (`4,260 / 30,000`), but `canary-route` removes `4,242` canary failures → true user-visible edge SLI is **`99.93%`** (`18 / 25,758`) → **no false page**.
  - **Scenario A:** `14.2%` user-visible error rate (`142×` burn rate across the 4-tier MWMB ladder) → true **`SEV-1`**, attributed to `DestinationRule/ledger-service` (`maxConnections: 200 → 20`, `UO` overflow flags).
  - **Live Recompute (5s):** Edit SLO objective (`99.9% → 99.95%`) → click **Save (`PUT /slo`)** → burn rates and budget recompute instantly on stored observations.

### Beat 2 `[0:45 – 1:30]` — Non-Overridable Safety Gates & GitOps Conflict Avoidance (R4, R11)
- **Trigger & Show Scenario F (`30m Human Hold`):** Blocked with `409 HUMAN_RECENCY_HOLD` / `EMERGENCY_HOLD` because a human pushed an `EMERGENCY-` commit 22 minutes ago (`< 30m` window). The agent refuses to undo a human's emergency mitigation.
- **Trigger & Show Scenario G (`GitOps Self-Heal`):** Direct cluster patch is blocked with `409 SELF_HEAL_CONFLICT` because ArgoCD/Flux `selfHeal: true` would immediately revert an imperative patch. Instead, the platform proposes a **field-level GitOps Revert PR Saga** (with reverse compensation) so the controller applies the fix cleanly.

### Beat 3 `[1:30 – 2:25]` — Bounded AI (`chabagan-ops:4b`) & 5-Layer Code Guardrails (R15, R16)
- **Show Adapter Hot-Swap:** Open TopBar **`Adapters`** pill — show live swap between `rules`, `llm` (our fine-tuned Qwen3-4B `chabagan-ops:4b` via Ollama), and `fault` with zero restart.
- **Show Scenario Q (`Prompt Injection`):** Highlight the **Prompt-Injection Warning Banner** (`prompt_injection_flagged` audit event): malicious instructions inside commit messages and proxy logs are quarantined inside `<untrusted_telemetry>` delimiters and never obeyed.
- **Trigger Scenario R (`llm-faults.json`, instant):** Open **`Agent Trajectory & Guardrails`** and show all 5 deterministic Python guardrail layers catching malformed JSON, invented evidence IDs, autonomy self-escalation, out-of-policy actions, and breaking a repeated-plan loop (`BUDGET_EXCEEDED`).

### Beat 4 `[2:25 – 3:00]` — Human Final Authority, Kill Switch & R17 HA Proof (R13, R17)
- **Click Red `Kill Switch`:** Show the **2-Step Safety Confirmation Modal** (operator identity, scope, mandatory reason) → confirm → global autonomy drops immediately to **`L0`**. Mention 1-click **PIR Markdown export** and **human-only verified closure** (`409 CLOSURE_WITHOUT_VERIFICATION` until both `cause_removed` and `symptom_resolved`).
- **10-Second Clincher (Terminal):** Flash the `verify_ha_chaos.ps1` output — 2 stateless FastAPI instances behind Nginx LB sharing PostgreSQL 16 + separate Transactional Outbox worker; killing `api-1` mid-incident fails over to `api-2`, and replaying the same `Idempotency-Key` returns `200 + action_replayed` with **zero duplicate side-effects**.

---

## Rapid-Fire Judge Q&A Cheat Sheet (2 Minutes)

- ***"Isn't this mostly a deterministic rules engine with an LLM on top?"***  
  **By design — that is the entire FinTech safety thesis.** Letting a 4B LLM do SLO math, classify Envoy flags, or write raw Kubernetes YAML is how autonomous agents cause outages. Code owns the deterministic math, classification, and the allowed recovery-ladder safety envelope; the LLM (`chabagan-ops:4b`) owns unstructured judgment inside that envelope — reading commit/log intent (`mistake` vs `mitigation`, where `mitigation` forces human approval), selecting/validating the recovery rung and rationale, and surfacing operator narratives and evidence gaps (`unknowns`). Every model output is validated outside the model boundary.
- ***"Did you hardcode any scenario IDs, service names, or thresholds?"***  
  **Zero.** Enforced by `app/tests/test_zero_hardcoding.py` (AST scan across all of `app/core/` and `app/adapters/` + regenerating Part I fixtures with `--seed 999999`) and `app/tests/test_fresh_seed_part2.py` (regenerating all Part II scenarios I–Q with `--seed 424242`).
- ***"Does `app/core/` really have zero framework or SDK imports?"***  
  Yes — `app/tests/test_architecture.py` parses the AST of every file in `app/core/` and fails if anything outside Python's standard library is imported.
- ***"What happens if the OTel Collector or Ollama dies mid-incident?"***  
  Outbound adapters run inside `ResilientExecutor` (Circuit Breaker + Bulkhead + Retry Budget). Stopping `otel-collector` keeps `/healthz` at `200`, badges the UI `DEGRADED`, and catches up without double-counting. If Ollama times out or fails, the input is preserved and the incident routes cleanly to `NEEDS_REVIEW`.
- ***"Can the AI close an incident on its own?"***  
  Never. `POST /incidents/{id}/closure` enforces two-phase verification (`cause_removed` + `symptom_resolved`, else `409 CLOSURE_WITHOUT_VERIFICATION`) and human-only RBAC authorization.
