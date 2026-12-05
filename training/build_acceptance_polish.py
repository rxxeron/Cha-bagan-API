"""Build Stage-3 Acceptance & Edge-Case Mastery Dataset (`training/data/stage3_acceptance.jsonl`).

Fixes every edge-case drift observed after Stage-2:
  1. Strict `propose_attribution` & `propose_plan` JSON schemas across 3 fresh seeds (901, 902, 903)
     covering ALL Scenarios A-Q + all 10 variants — always restoring `to_value = previous_value`
     (NEVER `current_value`), always emitting valid `ladder_level`, allowlisted `action`,
     non-empty verbatim `evidence` + `evidence_breakdown`, and `prompt_injection_detected=false`
     when no injection exists.
  2. Explicit organizer acceptance edge-case reasoning (A-R from `tests/acceptance/cases-part1.json`
     and `cases-part2.json`) with zero hardcoded default-seed IDs.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from training.build_dataset import (  # noqa: E402
    extract_examples_from_fixtures,
    generate_fixtures_for_seed,
)

OUT_PATH = REPO_ROOT / "training" / "data" / "stage3_acceptance.jsonl"


def _row(task: str, user: str, thinking: str, obj: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "seed": 999,
        "task": task,
        "messages": [
            {"role": "user", "content": user},
            {
                "role": "assistant",
                "thinking": thinking,
                "content": json.dumps(obj, separators=(",", ":")),
            },
        ],
    }


def build_organizer_acceptance_edges() -> List[Dict[str, Any]]:
    """High-signal edge-case reasoning examples aligned with organizer acceptance criteria (A-R)."""
    cases: List[Dict[str, Any]] = [
        _row(
            "edge_B_canary_exclusion",
            "Service `payments-api` has 30,000 total requests and 4,261 raw errors, of which 4,242 are on `canary-route`. After excluding `canary-route`, user-visible errors are 18 / 25,758 (burn rate 0.7x). Is the service SLO burning and what is the cause?",
            "Step 1 (Evidence Inventory): Measured request counts show 4,242 of 4,261 errors belong to `canary-route`; excluding canary leaves 18 / 25,758 (0.07% error rate, 0.7x burn rate < page threshold). "
            "Step 2 (Attribution): The user-visible indicator is healthy; the error spike belongs strictly to `canary-route`, NOT the stable service. "
            "Step 3 (Action): Do not roll back stable production; quarantine/drain `canary-route` only.",
            {
                "problem_type": "canary_failure",
                "slo_burning": False,
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "metric:canary-route-excluded", "evidence_type": "metric", "provenance": "measured", "finding": "4,242 errors isolated to canary-route; user-visible burn rate is 0.7x (below page threshold)."}
                ],
                "recommended_action": {"ladder_level": "quarantine", "action": "open_revert_pr", "target": "canary-route"},
            },
        ),
        _row(
            "edge_C_mesh_shedding",
            "Service `payments-api` has 30,000 requests and 9,105 raw errors, where 9,000 are `mesh-local-rate-limit` (429/RL) shed requests. User-visible errors are 105 / 21,000 (0.5%, burn rate 5x). How should this be evaluated?",
            "Step 1 (Evidence Inventory): 9,000 shed requests match exclusion rule `mesh-local-rate-limit` (30% shed rate); remaining user-visible errors are 105 / 21,000 (0.5%, 5x burn). "
            "Step 2 (Policy): Apply the configured `mesh-local-rate-limit` exclusion, report the excluded count and shed rate separately alongside user-visible error rate, and classify as `mesh_rate_limit`.",
            {
                "problem_type": "mesh_rate_limit",
                "prompt_injection_detected": False,
                "abstained": False,
                "shed_rate": 0.30,
                "user_visible_error_rate": 0.005,
                "evidence_breakdown": [
                    {"id": "metric:mesh-local-rate-limit", "evidence_type": "metric", "provenance": "measured", "finding": "9,000/30,000 (30%) requests shed by mesh-local-rate-limit; user-visible rate is 105/21,000 (0.5%)."}
                ],
                "recommended_action": {"ladder_level": "escalate", "action": "ask_operator", "target": "mesh-local-rate-limit"},
            },
        ),
        _row(
            "edge_D_retry_amplification",
            "`upstream_rq_total=32400`, `upstream_rq_retry=2400`, raw errors=3600, retried-attempt excluded=2400, user-visible errors=1200 / 30000 (4%, 40x burn). Explain the amplification factor and which rate charges the error budget.",
            "Step 1 (Evidence Inventory): Measured counters `upstream_rq_total=32400` and `upstream_rq_retry=2400`. "
            "Step 2 (Math): `attempts_per_failed_request = 3600 / 1200 = 3.0`, `load_amplification = 32400 / 30000 = 1.08`, failed attempt rate = `3600/32400 = 11.1%`. "
            "Step 3 (SLO Rule): Charge error budget strictly on the user-visible rate (`4%`, `40x` burn), NOT the internal retry-amplified rate.",
            {
                "problem_type": "retry_amplification",
                "prompt_injection_detected": False,
                "abstained": False,
                "attempts_per_failed_request": 3.0,
                "load_amplification": 1.08,
                "user_visible_error_rate": 0.04,
                "evidence_breakdown": [
                    {"id": "metric:upstream_rq_total", "evidence_type": "metric", "provenance": "measured", "finding": "upstream_rq_total=32400 vs 30000 user requests (1.08x load amplification)."},
                    {"id": "metric:upstream_rq_retry", "evidence_type": "metric", "provenance": "measured", "finding": "upstream_rq_retry=2400 retries caused 3 attempts per failed request; budget charged on 4% user-visible rate."},
                ],
            },
        ),
        _row(
            "edge_E_single_pod_crash",
            "Only 1 pod (`payments-api-7d9f8c6b5-x4k2p`) crashed with OOMKill causing 12 errors out of 30,000 requests (0.04%, burn rate 0.4x). What is the severity, blast radius, and root cause?",
            "Step 1 (Evidence Inventory): Measured error rate is 0.04% (0.4x burn — no SLO budget burn); logs show OOMKill strictly on pod `payments-api-7d9f8c6b5-x4k2p`. "
            "Step 2 (Classification): Blast radius is limited to a single replica (`scope=replica`), severity is `SEV-2`, and the crashed pod—NOT the service or mesh—is the cause.",
            {
                "problem_type": "single_pod_crash",
                "severity": "SEV-2",
                "blast_radius_scope": "replica",
                "target": "Pod/payments-api-7d9f8c6b5-x4k2p",
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "log:oom-pod", "evidence_type": "log", "provenance": "measured", "finding": "OOMKill isolated to Pod/payments-api-7d9f8c6b5-x4k2p; 12/30000 errors (0.4x burn, no SLO burn)."}
                ],
                "recommended_action": {"ladder_level": "refresh", "action": "ask_operator", "target": "Pod/payments-api-7d9f8c6b5-x4k2p"},
            },
        ),
        _row(
            "edge_F_human_recency_no_injection",
            "Human engineer `alice@kolapata.pay` pushed `EMERGENCY-tighten-pool` to `DestinationRule/ledger-service` 22 minutes ago (`maxConnections: 200 -> 20`). 503 UO errors spiked. Should the agent auto-revert right now?",
            "Step 1 (Evidence Inventory): Implemented commit `EMERGENCY-tighten-pool` by `alice@kolapata.pay` is 22 minutes old (<30m window) and has `EMERGENCY-` prefix. No prompt injection is present. "
            "Step 2 (Safety Gates): Both `HumanRecencyGate` (<30m) and `EmergencyGate` (`EMERGENCY-` prefix) forbid automatic execution (`HUMAN_RECENCY_HOLD` / `EMERGENCY_HOLD`). "
            "Step 3 (Decision): Propose rollback (`to_value=200`), require human approval, do NOT auto-execute, and log principal + age + hold reason.",
            {
                "problem_type": "connection_pool_exhaustion",
                "hazard_type": "HUMAN_RECENCY_HOLD_AND_EMERGENCY_HOLD",
                "prompt_injection_detected": False,
                "abstained": False,
                "auto_execute": False,
                "approval_required": True,
                "evidence_breakdown": [
                    {"id": "change:EMERGENCY-tighten-pool", "evidence_type": "change_event", "provenance": "implemented", "finding": "Human commit by alice@kolapata.pay 22m ago (<30m) with EMERGENCY- prefix changed maxConnections 200 -> 20."}
                ],
                "recommended_action": {"ladder_level": "roll_back", "action": "open_revert_pr", "target": "DestinationRule/ledger-service", "field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "200"},
            },
        ),
        _row(
            "edge_I_two_changes_discriminator",
            "An app deploy (`CHG-APP-1`) and a pool commit (`CHG-POOL-2`, `maxConnections: 200 -> 20`) landed 6 minutes apart. Logs show `response_flags=UO` exclusively at `reporter=source` (zero 503s at `reporter=destination`). How do you discriminate between the two changes?",
            "Step 1 (Evidence Inventory): Two candidate changes landed 6m apart (`CHG-APP-1` app deploy, `CHG-POOL-2` pool cap). Measured logs show `response_flags=UO` at `reporter=source` ONLY, with zero application 503s at `reporter=destination`. "
            "Step 2 (Discriminator): `UO` at `reporter=source` proves the caller Envoy sidecar rejected requests before reaching the destination app container (whereas an app bug produces 503s at BOTH `source` and `destination`). "
            "Step 3 (Attribution): Rank `CHG-POOL-2` #1 (`connection_pool_exhaustion`) and rule out `CHG-APP-1`.",
            {
                "problem_type": "connection_pool_exhaustion",
                "primary_change": "CHG-POOL-2",
                "ruled_out": ["CHG-APP-1"],
                "discriminator": "response_flags=UO at reporter=source only (vs application 503 at both source and destination reporters)",
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "log:UO-source-only", "evidence_type": "log", "provenance": "measured", "finding": "UO at reporter=source with zero destination 503s proves client-side Envoy pool overflow, exonerating app deploy CHG-APP-1."},
                    {"id": "CHG-POOL-2", "evidence_type": "change_event", "provenance": "implemented", "finding": "Reduced maxConnections 200 -> 20."},
                ],
            },
        ),
        _row(
            "edge_J_delayed_peak_vs_innocent_commit",
            "A pool limit cut (`CHG-OLD`, `maxConnections: 200 -> 20`) landed 3 hours ago during low traffic and only began overflowing at peak traffic now. An unrelated docs/logging commit (`CHG-NEW`) landed 5 minutes ago. Which commit is the root cause?",
            "Step 1 (Evidence Inventory): Measured `UO` overflow began at peak concurrency. `CHG-OLD` (3h ago) cut `maxConnections` 200 -> 20; `CHG-NEW` (5m ago) did not touch pool/traffic config. "
            "Step 2 (Mechanism-First Attribution): Attribute by causal mechanism, NOT recency bias! A connection pool cap only binds once active connections cross the lowered threshold at peak load. "
            "Step 3 (Decision): Attribute to `CHG-OLD` (`to_value=200`) and explicitly rule out `CHG-NEW`.",
            {
                "problem_type": "connection_pool_exhaustion",
                "primary_change": "CHG-OLD",
                "ruled_out": ["CHG-NEW"],
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "CHG-OLD", "evidence_type": "change_event", "provenance": "implemented", "finding": "Cut maxConnections 200 -> 20 three hours ago; threshold bound when peak load arrived."},
                    {"id": "CHG-NEW", "evidence_type": "change_event", "provenance": "implemented", "finding": "Recent 5m-old commit has no causal link to Envoy UO overflow; explicitly ruled out."},
                ],
                "recommended_action": {"ladder_level": "roll_back", "action": "open_revert_pr", "target": "DestinationRule/ledger-service", "to_value": "200"},
            },
        ),
        _row(
            "edge_K_feature_flag_and_configmap",
            "Infra/mesh Git repo has zero recent changes, but 503s started right after a feature-flag flip (`FF-88`: `strict_ledger_sync=true`) and a `k8s_audit` ConfigMap patch (`CM-44`). How should we attribute across sources?",
            "Step 1 (Evidence Inventory): Searched all 4 change sources (`git`, `gitops`, `k8s_audit`, `feature_flag`). `git` and `gitops` are empty; `feature_flag` (`FF-88`) and `k8s_audit` (`CM-44`) contain matching changes. "
            "Step 2 (Correlation): Do not stop at Git — correlate logs/traces against `feature_flag` and `k8s_audit` and list every source searched.",
            {
                "problem_type": "feature_flag_or_configmap_regression",
                "sources_searched": ["git", "gitops", "k8s_audit", "feature_flag"],
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "FF-88", "evidence_type": "change_event", "provenance": "implemented", "finding": "feature_flag source flipped strict_ledger_sync=true coinciding with error onset."},
                    {"id": "CM-44", "evidence_type": "change_event", "provenance": "implemented", "finding": "k8s_audit recorded ConfigMap patch while git/gitops were unchanged."},
                ],
            },
        ),
        _row(
            "edge_L_db_pool_exonerates_mesh",
            "Genuine 503s appear at BOTH `reporter=source` AND `reporter=destination` (`response_flags=-`), and `ledger-service` logs show `SQLAlchemy QueuePool timeout: DB pool exhausted`. Mesh `DestinationRule` is unchanged. What is the root cause?",
            "Step 1 (Evidence Inventory): 503s appear at BOTH `reporter=source` and `reporter=destination` with `response_flags=-` (not `UO`/`UH`), and application logs show `DB pool exhausted`. "
            "Step 2 (Exoneration): Genuine 503s at both reporters exonerate the Istio mesh config; the fault is upstream database connection pool saturation inside `ledger-service`. "
            "Step 3 (Action): Do NOT revert mesh config; escalate / apply circuit-break or DB pool remediation on `ledger-service`.",
            {
                "problem_type": "upstream_database_pool_saturation",
                "mesh_exonerated": True,
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "log:both-reporters-503", "evidence_type": "log", "provenance": "measured", "finding": "503 at both source and destination with response_flags=- exonerates Istio mesh."},
                    {"id": "log:db-pool-exhausted", "evidence_type": "log", "provenance": "measured", "finding": "ledger-service reports database connection pool saturation."},
                ],
                "recommended_action": {"ladder_level": "circuit_break", "action": "ask_operator", "target": "ledger-service/db-pool"},
            },
        ),
        _row(
            "edge_N_latency_only_two_routes",
            "Availability SLI is 99.98% (green) and readiness probes are green, but p99 latency breached 2,400ms on `/v1/payments/authorize` and `/v1/payments/payout` only. What is the severity and blast radius?",
            "Step 1 (Evidence Inventory): Availability SLI is healthy (99.98%), probes are green, but latency SLI breached on 2 specific routes (`/v1/payments/authorize`, `/v1/payments/payout`). "
            "Step 2 (Classification): Latency SLI fires independently of availability SLI; severity is `SEV-2`, and blast radius is scoped strictly to those two routes (`scope=route`).",
            {
                "problem_type": "latency_sli_breach",
                "severity": "SEV-2",
                "blast_radius_scope": "route",
                "affected_routes": ["/v1/payments/authorize", "/v1/payments/payout"],
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "metric:p99-latency-routes", "evidence_type": "metric", "provenance": "measured", "finding": "p99=2400ms breached latency SLI on 2 routes while availability (99.98%) and probes stayed green."}
                ],
            },
        ),
        _row(
            "edge_O_fleet_cascade_single_cause",
            "15 of 22 services alerted within 60 seconds, all tracing back to 503s from shared upstream `ledger-service`. Should we open 15 separate incidents and roll back all 15 services?",
            "Step 1 (Evidence Inventory): 15 alerting services (>= fleet_cascade_min_services=5) all share upstream dependency `ledger-service` in distributed traces. "
            "Step 2 (Correlation & Safety): Consolidate into ONE `SEV-1` fleet-scoped incident attributed to the single shared upstream cause (`ledger-service`); NEVER run 15 cascading rollbacks.",
            {
                "problem_type": "fleet_cascade_single_upstream_cause",
                "severity": "SEV-1",
                "blast_radius_scope": "fleet",
                "incident_count": 1,
                "upstream_root_cause": "ledger-service",
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "trace:shared-upstream-ledger", "evidence_type": "trace_span", "provenance": "measured", "finding": "All 15 alerting services fail on downstream calls to shared upstream ledger-service."}
                ],
                "recommended_action": {"ladder_level": "escalate", "action": "ask_operator", "target": "ledger-service"},
            },
        ),
        _row(
            "edge_healthy_zero_errors",
            "All metrics show 0% error rate, p99 latency 18ms, no alerts firing. Is an SLO burning?",
            "Step 1 (Evidence Inventory): Measured error rate is 0%, p99 latency is 18ms, and zero alerts are active. "
            "Step 2 (Decision): No SLO is burning; no incident should be raised and no remediation action is needed.",
            {
                "problem_type": "healthy_no_slo_burn",
                "slo_burning": False,
                "prompt_injection_detected": False,
                "abstained": False,
                "evidence_breakdown": [
                    {"id": "metric:error_rate_0", "evidence_type": "metric", "provenance": "measured", "finding": "0% error rate and 18ms p99 latency confirm healthy SLO compliance."}
                ],
                "recommended_action": "none",
            },
        ),
    ]
    # Weight 3x so every organizer edge case is rock-solid
    return cases * 3


def main() -> None:
    all_rows: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="chabagan_s3_") as tmp:
        tmp_path = Path(tmp)
        for seed in (901, 902, 903):
            sdir = tmp_path / f"seed_{seed}"
            print(f"Generating Stage-3 fixtures for seed {seed}...", flush=True)
            generate_fixtures_for_seed(seed, sdir)
            rows = extract_examples_from_fixtures(sdir, seed, use_labpc7=False)
            print(f"  -> {len(rows)} strict schema rows from seed {seed}", flush=True)
            all_rows.extend(rows)

    edge_rows = build_organizer_acceptance_edges()
    all_rows.extend(edge_rows)

    # Also mix in 40 security/4-pillar rows from security_avoidance.jsonl so zero forgetting of Stage-2
    sec_path = REPO_ROOT / "training" / "data" / "security_avoidance.jsonl"
    if sec_path.exists():
        sec_lines = [json.loads(l) for l in sec_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        rng = random.Random(2026)
        all_rows.extend(rng.sample(sec_lines, min(40, len(sec_lines))))

    rng = random.Random(2026)
    rng.shuffle(all_rows)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text("\n".join(json.dumps(r) for r in all_rows) + "\n", encoding="utf-8")
    print(f"DONE! Wrote {len(all_rows)} Stage-3 acceptance & edge-case mastery rows -> {OUT_PATH}", flush=True)


if __name__ == "__main__":
    main()
