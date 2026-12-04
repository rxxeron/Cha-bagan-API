# ADR-005: Config-Driven Multi-Window Multi-Burn-Rate (MWMB) SLO Arithmetic & Exclusions

- **Status:** Accepted
- **Date:** 2026-12-04
- **Context:** CHA-BAGAN OPS AI (R1, R3, R8, Section 17 Errata, Scenarios A–D, M, N)

## Context

Raw dashboard error rates frequently mislead SREs during service-mesh incidents:
- Active **canary routes** (Scenario B), **mesh local rate-limiter rejections (`429`/`RL`)** (Scenario C), and **retried attempts of an already-failed request** (Scenario D / M) inflate raw 5xx/error counts even when user-visible edge availability is healthy or far less degraded.
- **Gray failures** (Scenario N) leave availability SLI above objective while p99 latency SLI breaches.
- Real 72-hour Prometheus counter series contain **counter resets** (pod restarts) and **null scrape gaps**, which break naive `end - start` calculations.
- Furthermore, **Section 17 (Corrected Errata)** clarifies the exact arithmetic for `fixtures/corrected/` vs `fixtures/original/`, and judges test **live SLO configuration updates** (`PUT /slo`) expecting immediate recomputation on stored observations without re-ingesting fixtures or changing code.

## Decision

We implement a pure-Python, config-driven SLO engine (`app/core/slo.py`) driven by `app/config/slo.yaml` and live `PUT /slo` updates:

1. **Strategy + Specification Exclusion Pipeline:**
   - Exclusions are modeled as composable, toggleable specifications:
     - `canary-route`: excludes requests routed to an active canary subset (while still reporting canary health separately).
     - `mesh-local-rate-limit`: excludes Envoy local rate-limit rejections (`status == 429` or `response_flags == RL` / `x-envoy-ratelimited`, while reporting shed rate separately).
     - `retried-attempt`: excludes retry attempts of an already-failed parent request so each user-visible failure is counted once (while computing retry amplification factor `upstream_rq_retry / upstream_rq_total`).
   - For every evaluation, the engine reports **both** the raw error rate and the edge user-visible SLI, plus a **per-rule exclusion impact table** showing exact count removed and the recomputed SLI if each rule were disabled. Error budget is charged strictly against the user-visible error rate (R3).

2. **Fixed 4-Tier MWMB Burn-Rate Ladder & 30-Day Error Budget:**
   - Error budget is computed over a configurable rolling window (default 30 days, objective `99.9%` → `0.1%` error budget).
   - Evaluates all 4 Google SRE MWMB tiers simultaneously (both long and short windows must exceed threshold to fire):
     - **Tier 1 (Page — Critical):** `14.4×` burn rate (`1h` & `5m` windows, ~2-day budget exhaustion)
     - **Tier 2 (Page — High):** `6×` burn rate (`6h` & `30m` windows, ~5-day exhaustion)
     - **Tier 3 (Ticket — Medium):** `3×` burn rate (`1d` & `2h` windows, ~10-day exhaustion)
     - **Tier 4 (Ticket — Low):** `1×` burn rate (`3d` & `6h` windows, ~30-day exhaustion)

3. **Counter Resets, Scrape Gaps, Latency SLI, and Low-Traffic Guard:**
   - Cumulative counters handle pod restarts (`v[i] < v[i-1]` treated as reset, summing positive deltas) and explicitly flag `null` scrape gaps rather than interpolating away blind spots.
   - Supports both **availability SLI** and **p99 latency SLI** (catching Scenario N gray failures), **per-merchant SLI**, **Occurrences vs. Timeslices** modes, and a **low-traffic guard** to prevent paging on statistically tiny denominators.
   - Exports generated rules in **OpenSLO** and **Prometheus alerting rule** formats.

4. **Section 17 Corrected Errata Compatibility:**
   - Exact edge SLI and burn-rate calculations align with `tests/acceptance/cases-part1.json` for both the `corrected` and `original` datasets, selectable at scenario-run time (`?dataset=corrected|original|advanced`).
   - Recomputing after `PUT /slo` runs directly over persisted observations and metric series without re-ingestion.

## Consequences

- **Positive:**
  - Eliminates false-positive pages on canary failures, rate-limit shedding, and retry storms while still surfacing canary health, shed rate, and retry amplification as diagnostic signals.
  - Changing SLO objectives or toggling exclusions via `PUT /slo` immediately updates burn rates and budget gauges in the UI and API.
- **Negative / Trade-offs:**
  - Storing raw observations alongside pre-aggregated series uses slightly more storage in SQLite/PostgreSQL so that `PUT /slo` can recompute accurately without re-ingest.
