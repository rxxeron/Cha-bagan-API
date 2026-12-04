# ADR-002: GitOps Conflict Avoidance, Revert PR Saga, and Slow-Sync Prediction

- **Status:** Accepted
- **Date:** 2026-12-04
- **Context:** CHA-BAGAN OPS AI (Section 19 Required ADR, R4, R10, Scenario F & Scenario G)

## Context

In Kolapata Pay's service mesh (`infra/mesh` for `DestinationRule`/`VirtualService` and `infra/services` for `Deployment`/`Service`), cluster state is reconciled continuously by a GitOps controller (Flux/ArgoCD-style) that may run with **self-heal enabled**.

If an autonomous incident commander patches live cluster state directly (`kubectl apply` / imperative patch) while self-heal GitOps owns the resource:
1. The GitOps controller detects drift and **immediately reverts the emergency fix back to the broken Git state** (Scenario G — "self-heal GitOps fights back"), creating an oscillation loop that prolongs the outage.
2. If a human operator pushed a change recently (`< 30m`) or marked it with an `EMERGENCY-` pattern (Scenario F), an automated revert can undo an intentional mitigation.
3. Even when a revert is committed to Git, GitOps reconciliation is asynchronous and may lag behind a slow sync window (Flux/ArgoCD reconciliation interval + backoff), so verification must distinguish between *commit merged*, *GitOps synced*, and *symptom resolved*.

## Decision

We enforce GitOps conflict avoidance through three coordinated mechanisms in the domain core and remediation adapters:

1. **Chain-of-Responsibility Safety Gate (`app/core/safety.py`):**
   Every proposed action traverses a fixed, non-overridable gate chain before execution:
   `human-recency (<30m) → emergency (EMERGENCY-) → self-heal → sync-window → idempotency → blast-radius → autonomy → approval`
   - **Self-Heal Gate:** If the target control-plane object is managed by a self-healing GitOps controller, direct imperative cluster patches are **blocked** (`SELF_HEAL_CONFLICT`, HTTP 409). The only permitted automated path is a **Git-backed revert PR/commit** (or escalating to a Platform Engineer to pause self-heal + merge).
   - **Human-Recency & Emergency Gates:** Changes authored by a human within the last 30 minutes (`HUMAN_RECENCY_HOLD`) or carrying an `EMERGENCY-` marker (`EMERGENCY_HOLD`) cannot be auto-reverted; they require explicit human approval.
   - **Sync-Window Gate:** Records and compares `commit_time`, `merge_time`, and `sync_time` separately to avoid firing a second conflicting remediation while a GitOps sync is already in flight.

2. **Command + Saga Pattern with Reverse Compensation (`app/core/lifecycle.py` & `RemediationPort`):**
   - Multi-step GitOps remediations (e.g., open revert branch → commit revert of bad `DestinationRule` field → open/merge PR → await GitOps sync → verify) are modeled as a **Saga** of discrete `RecoveryAction` commands, each tagged with an `IdempotencyClass` (`idempotent`, `non-idempotent`, `irreversible`) and a reversibility assessment.
   - If a downstream step fails (e.g., merge conflict, sync timeout, or post-action verification failure as in Scenario H), the Saga executes **reverse compensation** in reverse order (e.g., closing/reverting the draft PR or restoring the pre-action snapshot) and transitions the incident to `ESCALATED` / `NEEDS_REVIEW` with full audit trail.

3. **Slow-Sync Prediction & Two-Phase Verification:**
   - The verification stage tracks `cause_removed` (GitOps `sync_time` reflects the reverted revision and control-plane field matches expected value) independently from `symptom_resolved` (edge SLI returns above objective and burn rate drops).
   - When the GitOps controller's historical/configured sync interval predicts a slow sync window, the platform surfaces an explicit expected-sync ETA and suppresses duplicate remediation triggers during that window rather than double-acting.

## Consequences

- **Positive:**
  - Eliminates control-loop fighting between the AI Incident Commander and self-healing GitOps controllers (Scenario G).
  - Prevents accidental override of active human mitigations (Scenario F).
  - Preserves an auditable Git history of every control-plane change, with separate `commit_time`, `merge_time`, and `sync_time` timestamps.
- **Negative / Trade-offs:**
  - Git-based remediation has higher time-to-effect than an imperative cluster patch because it depends on PR merge + GitOps reconciliation latency; emergency break-glass therefore remains a human-approved escalation path.
