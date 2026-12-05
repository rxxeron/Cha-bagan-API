"""Generate 20 deep, real-world training examples on `labpc7.benchly.live` (gemma4:e4b)
across the 4 core pillars requested by the user:
  1. GitOps (ArgoCD, Flux, Istio manifests, revert PR sagas, drift/sync windows)
  2. PostgreSQL (EXPLAIN ANALYZE, locking, indexing, MVCC, pooling, outbox/event-sourcing)
  3. Bug & Error Finding (Python/FastAPI/SQLAlchemy tracebacks, async, race conditions)
  4. Cybersecurity (OWASP API/SQLi/SSRF/HMAC/RBAC/secret leaks/prompt injection)

Appends validated JSON + `<think>` + `evidence_breakdown` rows to `training/data/security_avoidance.jsonl`.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "training" / "data" / "security_avoidance.jsonl"

LABPC7_URL = os.environ.get("LABPC7_URL", "https://labpc7.benchly.live")
LABPC7_AUTH = os.environ.get("LABPC7_AUTH", "my_prep404_secret_2026")
LABPC7_MODEL = os.environ.get("LABPC7_MODEL", "gemma4:e4b")


PILLAR_PROMPTS = [
    # --- 1. GitOps ---
    ("gitops_argocd_out_of_sync_prune", "GitOps: ArgoCD Application has `prune: true` and `selfHeal: true`, and a broken Helm chart PR accidentally deleted the `DestinationRule` YAML file causing 503s. Diagnose with exact Git/ArgoCD evidence and give the safe GitOps revert fix."),
    ("gitops_istio_virtualservice_timeout", "GitOps: Istio `VirtualService` diff lowered `timeout: 15s` to `timeout: 50ms` on `/v1/payments/authorize`, triggering 504 `UT` logs. Diagnose with exact manifest + log evidence and provide the revert PR fix."),
    ("gitops_flux_kustomize_drift", "GitOps: Flux Kustomization fails reconciliation with `ValidationError: unknown field maxConnection` (typo in `DestinationRule`), leaving stale config while alerts fire. Diagnose from Flux event + YAML diff evidence and fix."),
    ("gitops_ambient_waypoint_bottleneck", "GitOps: Istio Ambient Mesh shared waypoint proxy `payments-waypoint` has `http2MaxRequests: 16` causing 503 `UO` across 3 caller services. Diagnose with waypoint evidence and give safe GitOps fix."),
    ("gitops_saga_compensation", "GitOps: Multi-step remediation opened PR #412 and updated feature flag `ff-circuit-open`, then PR merge failed due to branch protection. Explain exact Saga compensation steps with evidence."),
    # --- 2. PostgreSQL ---
    ("pg_partial_index_outbox", "PostgreSQL: `outbox_messages` has 20M `SENT` rows and 50 `PENDING` rows; `SELECT ... WHERE status='PENDING'` scans 20M rows. Diagnose from EXPLAIN evidence and fix with a partial index `WHERE status = 'PENDING'`."),
    ("pg_idle_in_transaction_lock", "PostgreSQL: `pg_stat_activity` shows a Python worker stuck in `idle in transaction` holding `RowExclusiveLock` on `incidents`, blocking all updates. Diagnose from pg_stat_activity evidence and fix with `idle_in_transaction_session_timeout` + proper commit/rollback."),
    ("pg_jsonb_gin_index", "PostgreSQL: Query `WHERE metadata @> '{\"scenario\": \"Q\"}'` on `audit_events` does a 2.1s Seq Scan. Diagnose from EXPLAIN evidence and fix with a `GIN` index (`jsonb_path_ops`) created `CONCURRENTLY`."),
    ("pg_mvcc_bloat_autovacuum", "PostgreSQL: High-churn `idempotency_keys` table has 85% dead tuples (`n_dead_tup=4.2M`), slowing lookups despite an index. Diagnose from `pg_stat_user_tables` evidence and fix with autovacuum tuning + `VACUUM (ANALYZE)`."),
    ("pg_serializable_vs_advisory_lock", "PostgreSQL: Two concurrent API instances both pass `SELECT COUNT(*) FROM approvals` and double-approve an incident. Diagnose the MVCC phantom/write-skew bug and fix with `SELECT ... FOR UPDATE` on the parent incident row."),
    # --- 3. Bug & Error Finding ---
    ("bug_python_timezone_naive_compare", "Python bug: `TypeError: can't compare offset-naive and offset-aware datetimes` in `HumanRecencyGate` comparing `datetime.utcnow()` with ISO `2026-04-10T12:00:00+00:00`. Diagnose from traceback + code evidence and fix with `datetime.now(timezone.utc)`."),
    ("bug_fastapi_pydantic_v2_validator", "Python/FastAPI bug: `ValidationError` / silent coercion bug where `confidence: float` accepts `NaN` or `1.5` from LLM JSON output. Diagnose from schema evidence and fix with Pydantic `Field(ge=0.0, le=1.0, allow_inf_nan=False)`."),
    ("bug_python_async_task_gc", "Python bug: Background `asyncio.create_task(dispatch_webhook(ev))` silently disappears mid-execution under load without logging errors. Diagnose the weak-reference GC bug and fix by keeping strong task references + done callback."),
    ("bug_sqlalchemy_detached_instance", "Python/SQLAlchemy bug: `DetachedInstanceError: Instance <IncidentRow> is not bound to a Session` raised when FastAPI serializes a returned ORM object after `with SessionLocal() as s:` exits. Diagnose with traceback evidence and fix by mapping to a pure domain dataclass/Pydantic model inside the session."),
    ("bug_circuit_breaker_thread_race", "Python concurrency bug: `ResilientExecutor` increments `self._failures += 1` without a `threading.Lock()`, causing lost failure counts and circuit breaker failing to open under concurrent threads. Diagnose and fix."),
    # --- 4. Cybersecurity ---
    ("sec_ssrf_webhook_url",  # NOSONAR: the address is quoted in a training prompt about SSRF; nothing connects to it "Cybersecurity: `PUT /config/notifications` accepts any `webhook_url` and the backend POSTs to `http://169.254.169.254/latest/meta-data/iam/security-credentials/`. Diagnose this SSRF vulnerability with exact evidence and fix with strict host allowlist + blocking private/link-local IP ranges."),
    ("sec_sqli_dynamic_order_by", "Cybersecurity: FastAPI endpoint `GET /incidents?sort=created_at` builds `f'SELECT * FROM incidents ORDER BY {sort}'`, allowing SQL injection (`sort=(SELECT CASE WHEN ...)`). Diagnose with code evidence and fix with an explicit allowlist map."),
    ("sec_jwt_alg_none_and_secret", "Cybersecurity: Auth middleware decodes tokens without pinning `algorithms=['HS256']` and falls back to hardcoded `'dev-secret'` when env var is missing. Diagnose both critical auth bugs and fix fail-closed."),
    ("sec_log_injection_and_secret_leak", "Cybersecurity: Exception handler logs full `request.headers` (including `Authorization` and `Cookie`) and raw untrusted `X-Actor-Id` containing newlines (CRLF log forging). Diagnose with code evidence and fix with header redaction + newline sanitization."),
    ("sec_path_traversal_fixture_loader", "Cybersecurity: Endpoint `GET /fixtures/{name}` joins `FIXTURES_DIR / name` without canonical path check, allowing `../../.env` traversal to read secrets. Diagnose with code evidence and fix with `.resolve().is_relative_to(FIXTURES_DIR.resolve())`."),
]


def generate_one(item: tuple[str, str]) -> Optional[Dict[str, Any]]:
    slug, instruction = item
    meta_prompt = (
        "Generate ONE concrete, high-signal technical training example for CHA-BAGAN OPS AI.\n"
        f"TOPIC: {instruction}\n"
        "Return STRICT JSON with exact keys:\n"
        '{"user": "<realistic concise prompt including short code/SQL/YAML/log snippet>", '
        '"thinking": "<4-6 crisp step-by-step reasoning sentences referencing exact evidence types and root cause>", '
        '"answer": {"problem_type": str, "domain": "gitops"|"postgresql"|"python_api_bug"|"cybersecurity", '
        '"evidence_breakdown": [{"id": str, "evidence_type": str, "provenance": "measured"|"implemented", "finding": str}], '
        '"root_cause": str, "fix": str, "verification": str}}'
    )
    try:
        with httpx.Client(timeout=75.0) as client:
            resp = client.post(
                f"{LABPC7_URL}/api/chat",
                headers={"x-cluster-auth": LABPC7_AUTH},
                json={
                    "model": LABPC7_MODEL,
                    "stream": False,
                    "think": False,
                    "format": "json",
                    "options": {"temperature": 0.35, "num_predict": 700, "num_ctx": 4096},
                    "messages": [{"role": "user", "content": meta_prompt}],
                },
            )
            resp.raise_for_status()
            raw = ((resp.json().get("message") or {}).get("content") or "").strip()
            obj = json.loads(raw)
            user_txt = str(obj.get("user") or "").strip()
            think_txt = str(obj.get("thinking") or "").strip()
            ans_obj = obj.get("answer")
            if not user_txt or not think_txt or not isinstance(ans_obj, dict):
                return None
            if not isinstance(ans_obj.get("evidence_breakdown"), list) or not ans_obj["evidence_breakdown"]:
                return None
            return {
                "seed": 7,
                "task": f"labpc7_{slug}",
                "messages": [
                    {"role": "user", "content": user_txt},
                    {
                        "role": "assistant",
                        "thinking": think_txt,
                        "content": json.dumps(ans_obj, separators=(",", ":")),
                    },
                ],
            }
    except Exception as exc:
        print(f"[labpc7 {slug}] skipped: {exc}", flush=True)
        return None


def main() -> None:
    print(f"Generating {len(PILLAR_PROMPTS)} 4-pillar examples (GitOps/Postgres/Bugs/CyberSec) on labpc7...", flush=True)
    generated: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        for res in ex.map(generate_one, PILLAR_PROMPTS):
            if res is not None:
                generated.append(res)
                print(f"  + generated {res['task']} ({len(generated)}/{len(PILLAR_PROMPTS)})", flush=True)

    existing = [l for l in OUT_PATH.read_text(encoding="utf-8").splitlines() if l.strip()] if OUT_PATH.exists() else []
    for _ in range(2):
        for r in generated:
            existing.append(json.dumps(r))
    OUT_PATH.write_text("\n".join(existing) + "\n", encoding="utf-8")
    print(f"DONE! Added {len(generated)*2} 4-pillar rows -> total Stage-2 rows: {len(existing)}", flush=True)


if __name__ == "__main__":
    main()
