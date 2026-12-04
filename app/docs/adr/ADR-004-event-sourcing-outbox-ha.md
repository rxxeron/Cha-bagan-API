# ADR-004: Event Sourcing, CQRS Projections, Transactional Outbox, and HA Deployment

- **Status:** Accepted
- **Date:** 2026-12-04
- **Context:** CHA-BAGAN OPS AI (Section 19 Architecture Patterns, R5, R6, R12, R17)

## Context

CHA-BAGAN OPS AI must provide:
1. A complete, tamper-evident chronological audit trail covering all 13+ lifecycle, approval, guardrail, verification, and closure event types (`GET /history/{entity_id}`, `GET /revisions`), replayable to reconstruct state.
2. Safe, **at-most-once** remediation execution under client retries, duplicate webhook deliveries, or server crashes (`Idempotency-Key` enforcement).
3. **High Availability (R17):** at least two stateless API instances (`:8001`, `:8002`) behind a local load balancer (`stack/lb/nginx.conf` on `:8080`) plus a separate background worker process (`python -m app.api.worker`), surviving mid-incident termination of any API instance or the worker with zero lost or duplicated actions.

In-memory state or local-only SQLite files per API process would immediately diverge across two API instances and lose pending work on crash.

## Decision

We combine **Event Sourcing + CQRS**, **Transactional Outbox**, and **DB-backed Idempotency** over a shared relational store:

1. **Append-Only Event Store & CQRS Projections:**
   - Every state transition, attribution decision, approval, guardrail trigger, agent trajectory step, action dispatch, verification check, and human closure is appended as an immutable `AuditEvent` row with monotonic sequence/revision numbers and UTC timestamps (rendered in `UTC+6` BST in the UI).
   - Read-optimized projections (`incidents`, `slo_configs`, `plans`, `approvals`, `actions`) are updated transactionally alongside the event append, while `GET /history/{entity_id}` and `GET /revisions` serve directly from the append-only event stream. Replaying the event stream deterministically reconstructs incident state.

2. **Transactional Outbox + Separate Worker (`python -m app.api.worker`):**
   - When an API instance accepts an approved remediation action or notification, it writes both the domain event/state update and an `outbox` row **in the same database transaction**.
   - The API returns immediately without blocking on external side effects.
   - The standalone worker (`app.api.worker`) polls/claims pending outbox entries using atomic row locking (`SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL; atomic claim update on SQLite), dispatches through `RemediationPort` / `NotificationPort`, and marks the entry completed or schedules bounded retry on transient failure.
   - Killing an API instance mid-request never leaves a half-executed remediation; killing the worker mid-dispatch leaves the outbox row reclaimable on restart without duplicating already-committed idempotent executions.

3. **DB-Backed Idempotency Keys:**
   - Action execution endpoints require an `Idempotency-Key` stored in a unique-constrained database table shared by all API instances.
   - Replaying the same key (even across `api-1` and `api-2`) returns the stored original response without re-invoking `RemediationPort`.

4. **Dual-Mode Persistence (Dev SQLite vs. R17 HA PostgreSQL):**
   - **Single-instance dev mode:** `DATABASE_URL=sqlite:///./data/platform.db` (zero external dependencies).
   - **R17 HA mode (`app/infra/docker-compose.ha.yml` + `app/infra/run_ha.ps1`):** `DATABASE_URL=postgresql://chabagan:chabagan@localhost:5432/chabagan` (`postgres:16-alpine`), shared by `api-1` (`:8001`), `api-2` (`:8002`), and `worker-1`, fronted by `nginx:1.27-alpine` (`:8080`) with passive health checks (`max_fails=2 fail_timeout=10s`) and `proxy_next_upstream error timeout http_502 http_503`.

## Consequences

- **Positive:**
  - Stateless API instances allow seamless Nginx failover when either instance is killed.
  - Zero lost or duplicated remediation actions under chaos testing (killing API, worker, or downstream Collector/LLM).
  - Full auditability and deterministic event replay for post-incident review and acceptance testing.
- **Negative / Trade-offs:**
  - Eventual consistency delay (typically <1s poll interval) between action acceptance and worker execution.
  - Requires maintaining SQLAlchemy/SQL compatibility across both SQLite (dev) and PostgreSQL (HA).
