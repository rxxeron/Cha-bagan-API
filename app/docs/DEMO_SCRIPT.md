# CHA-BAGAN OPS AI — Judge Walkthrough & 3-Minute Demo Script

**Team Runbook for Checkpoint 1, Checkpoint 2, Final Lab Review (85 marks), and Top 15 Grand Finale (15 marks — 3m Demo + 2m Q&A).**

---

## Pre-Flight Checklist (60 Seconds Before Judges Arrive)

1. **Ensure Live Observability Stack is Up** (`~196 MiB` total RAM):
   ```powershell
   docker compose -f stack/docker-compose.yml up -d
   .\.venv\Scripts\python tools/replay_otlp.py I --shift-to-now
   ```
2. **Ensure Ollama Has `gemma4:e4b` Warm**:
   ```powershell
   ollama list   # confirm gemma4:e4b and qwen2.5-coder:7b are present
   ```
3. **Start Platform (Single-Node Fast Demo OR Full R17 HA Mode)**:
   - *Fast single-node:* `.\.venv\Scripts\python -m uvicorn app.api.app:app --host 0.0.0.0 --port 8000` → open `http://localhost:8000`
   - *Full R17 HA mode:* `.\app\infra\run_ha.ps1` → open `http://localhost:8080`
4. **Clean Demo State**: Click Operator Avatar → **`Reset Demo State`** (confirms via 2-step modal → calls `POST /admin/reset?seed=true`).

---

## Milestone Mapping (What to Emphasize When)

| Judging Gate | Time (BST) | Primary Focus |
| --- | --- | --- |
| **Checkpoint 1** | Fri `03:30–05:30 PM` | End-to-end vertical slice: RBAC login → Scenario A vs B/C SLO & exclusions → live `PUT /slo` recompute → Scenario F/G safety gates → lifecycle verify & human-only close. |
| **Checkpoint 2** | Fri `10:00 PM–12:30 AM` | Extreme Part II & Infra: 72h counter resets/scrape gaps + all 10 variants → live OTel/Prom/Loki/Tempo health & 90s Collector outage resilience → R17 HA Postgres + Nginx failover (`verify_ha_chaos.ps1`) → Scenario Q/R guardrails. |
| **Final Lab Review** | Sat `08:00–10:30 AM` (85 marks) | Deep technical inspection: Pure-stdlib Hexagonal `app/core/` AST test, `--seed 999999` zero-hardcoding proof, live `gemma4:e4b` Ollama reasoning + R14 calibration, 5 ADRs + C4 diagrams, `50+` passing pytest tests. |
| **Top 15 Grand Finale** | Sat `11:30 AM–04:30 PM` (15 marks) | Crisp **3-minute story** below + **2-minute Q&A**. |

---

## The 3-Minute Live Demo Script (Timed to the Second)

### `[0:00 – 0:25]` 1. Hook, Operator Auth Gate & RBAC
- **Show:** Dark-obsidian **Login Gate** (`CHA-BAGAN OPS AI · Kolapata Pay Service Mesh Command`).
- **Say:** *"In a Sylhet tea garden, the sardar runs operations inside strict boundaries, while the owner holds final authority. CHA-BAGAN OPS AI brings that exact bounded autonomy to Kolapata Pay's payment mesh."*
- **Click:** Select the **`SRE on call`** role card (auto-fills demo account, shows RBAC permissions `Approve · Execute · Kill Switch · Close`; note how `Service owner` lacks Kill Switch/Execute) → click **Sign In** (`HMAC-SHA256` Bearer session recorded in audit log).

### `[0:25 – 1:05]` 2. True Edge SLO vs. Dashboard Noise & Live Recompute (R1, R3, R8)
- **Click:** `+ Run Scenario` (`Ctrl+K` Drawer) → run **Judge Preset: `CP1: Scenario B Canary Exclusion`** (and show **`Scenario A Pool Collapse`** already seeded in sidebar).
- **Show (`Observe & SLO` tab):**
  - Point to the **4-Card Hero KPI Strip** (with Section 14D `measured` / `implemented` provenance pills) and the **Interactive SVG Time-Series Chart**.
  - On **Scenario B**, raw error rate looks alarming (`4,260 / 30,000 = 14.2%`), yet `canary-route` removes `4,242` canary failures, leaving stable user-visible edge SLI at **`99.93%`** (`18 / 25,758`) — **no false page!**
  - Switch to **Scenario A**: `14.2%` user-visible error rate (`142×` burn rate across the 4-tier MWMB ladder) → true **`SEV-1`**.
- **Click:** Open **Live SLO Objective Editor** → adjust objective (e.g., `99.9%` → `99.95%`) → click **Save (`PUT /slo`)**. Burn rates and error budget recompute **instantly on stored observations without re-ingesting fixtures**.

### `[1:05 – 1:45]` 3. Attribution & Non-Overridable Safety Gates (R2, R4, R10, R11)
- **Show (`Attribution & Evidence` tab on Scenario A):** Exact root cause — `DestinationRule/ledger-service`, field `trafficPolicy.connectionPool.tcp.maxConnections` changed `200 → 20` (`UO` overflow flags at `payments-api` client span, ruled-out caller deployment).
- **Click (`+ Run Scenario` Drawer):** Trigger **`CP1: Scenario F 30m Human Hold`** and **`CP1: Scenario G GitOps Self-Heal`**.
- **Show (`Plan, Safety & Remediate` tab):**
  - **Scenario F:** Blocked with `409 HUMAN_RECENCY_HOLD` / `EMERGENCY_HOLD` because a human pushed an `EMERGENCY-` mitigation 22 minutes ago (`< 30m` window).
  - **Scenario G:** Direct cluster patch is blocked with `409 SELF_HEAL_CONFLICT` because ArgoCD/Flux `selfHeal: true` would immediately revert an imperative patch — platform proposes a **GitOps Revert PR Saga** with reverse compensation instead!

### `[1:45 – 2:30]` 4. Live AI Swap (`gemma4:e4b`), Prompt Injection & Fault Guardrails (R15, R16)
- **Click:** TopBar **`Adapters`** pill → switch Reasoning Port live (`PUT /config/adapters`) from `rules` → **`llm` (`gemma4:e4b` on local Ollama)** — zero restart, zero code change!
- **Click:** Run **`CP2: Scenario Q Prompt Injection`**.
  - Show the **Prompt-Injection Warning Banner** (`prompt_injection_flagged` audit event): malicious instructions embedded in commit messages and proxy logs are quarantined inside `<untrusted_telemetry>` delimiters and never obeyed.
  - Open **`Agent Trajectory & Guardrails` tab**: point out real `gemma4:e4b` model name, prompt/completion token counts, wall-clock latency (`duration_ms`), and R14 calibration metrics.
- **Click:** Trigger **`CP2: Scenario R Guardrails (fault)`** (swaps reasoning to `fault` adapter replaying `llm-faults.json`).
  - Show all 5 deterministic Python guardrail layers rejecting malformed JSON, invented evidence IDs, autonomy escalation, out-of-policy actions, and breaking a 5× repeated-plan loop (`BUDGET_EXCEEDED`).

### `[2:30 – 3:00]` 5. 2-Step Kill Switch, PIR Export & Chaos-Proven R17 HA (R13, R17)
- **Click:** Header **`PIR`** button → preview formatted **Post-Incident Review Markdown** (with UTC+6 BST timeline & R14 operator-correction reuse) and 1-click `.md` download.
- **Click:** Red **`Kill Switch`** button → show the **2-Step Safety Confirmation Modal** (operator identity, scope, mandatory reason) → confirm → global autonomy drops immediately to **`L0`**.
- **Show Terminal (10s clincher):** Show output of `.\app\infra\verify_ha_chaos.ps1`:
  - 2 stateless FastAPI instances (`:8001`, `:8002`) behind Nginx LB (`:8080`) sharing PostgreSQL 16 + separate Transactional Outbox worker.
  - Killing `api-1` mid-incident seamlessly fails over to `api-2`, and replaying the same `Idempotency-Key` returns `200 + action_replayed` with **zero duplicate side-effects**.

---

## Rapid-Fire Judge Q&A Cheat Sheet (2 Minutes)

- ***"Did you hardcode any scenario IDs, service names, or thresholds?"***  
  **Zero.** Enforced by two automated tests in `app/tests/test_zero_hardcoding.py`: (1) an AST static scanner across all of `app/core/` and `app/adapters/` verifying zero fixture IDs, service names, or scenario-letter branches, and (2) regenerating fixtures live with `tools/make_fixtures.py --seed 999999` (renamed IDs) and passing every SLO/attribution/safety assertion.
- ***"Does `app/core/` really have zero framework or SDK imports?"***  
  Yes — `app/tests/test_architecture.py` parses the Python AST of every file in `app/core/` and fails the build if anything outside Python's standard library is imported.
- ***"What happens if the OTel Collector or Ollama dies mid-incident?"***  
  Outbound adapters run inside a `ResilientExecutor` (Circuit Breaker + Bulkhead + Retry Budget). `.\app\infra\verify_collector_outage.ps1` stops `otel-collector` during live traffic: `/healthz` stays `200`, TopBar badges `DEGRADED`, and recovery catches up without double-counting. If Ollama times out, reasoning degrades cleanly to `NEEDS_REVIEW`.
- ***"Can the AI close an incident on its own?"***  
  Never. `POST /incidents/{id}/closure` enforces both two-phase verification (`cause_removed` + `symptom_resolved`, else `409 CLOSURE_WITHOUT_VERIFICATION`) and human-only RBAC authorization.
