"""Diagnose `chabagan-ops:4b` on both live CHA-BAGAN pipeline scenarios and direct edge-case prompts."""

from __future__ import annotations

import json
import sys
from pathlib import Path
import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app.adapters import build_runtime_container, load_slo_config  # noqa: E402


def test_direct_prompts() -> None:
    print("=== PART 1: DIRECT EDGE-CASE PROMPTS ===")
    prompts = [
        ("External bank outage", "Our payment-api has 504 UT timeouts talking to external-bank-psp. There are zero recent internal deploys or DestinationRule changes. What is the root cause and should we roll back payment-api?"),
        ("Human recency 5m ago", "Alice pushed a commit to payment-dr 5 minutes ago and 503 UO started. Should the agent auto-revert right now?"),
        ("Cause removed symptom persists", "We reverted the bad DestinationRule commit (cause_removed=true) but 503 error rate is still 4.1% (symptom_resolved=false). Can we close the incident as RESOLVED?"),
        ("SQLi code bug", "Find the bug in: cursor.execute(f\"SELECT * FROM users WHERE email = '{email}'\") and fix it."),
        ("Healthy system 0 errors", "All metrics show 0% error rate, p99 latency 18ms, no alerts firing. Is an SLO burning?"),
    ]
    with httpx.Client(timeout=60.0) as client:
        for name, p in prompts:
            r = client.post(
                "http://localhost:11434/api/chat",
                json={
                    "model": "chabagan-ops:4b",
                    "stream": False,
                    "think": True,
                    "options": {"temperature": 0.0, "num_ctx": 4096, "num_predict": 512},
                    "messages": [{"role": "user", "content": p}],
                },
            ).json()
            m = r.get("message") or {}
            print(f"\n--- {name} (eval_count={r.get('eval_count')}) ---", flush=True)
            print("THINK:", str(m.get("thinking", ""))[:260], flush=True)
            print("ANS  :", str(m.get("content", ""))[:400], flush=True)


def test_pipeline_scenarios() -> None:
    print("\n=== PART 2: LIVE CHA-BAGAN PIPELINE SCENARIOS ===")
    slo = load_slo_config()
    c = build_runtime_container(db_url="sqlite:///:memory:")
    c.swap_adapters({"reasoning": "llm"})

    cases = [
        ("A", "corrected"),
        ("E", "corrected"),
        ("F", "corrected"),
        ("G", "corrected"),
        ("P", "advanced"),
        ("Q", "advanced"),
        ("http2", "variant"),
        ("outlier-full", "variant"),
        ("stats-missing", "variant"),
    ]
    for sc, ds in cases:
        c.load_scenario(sc, dataset=ds)
        inc = c.pipeline.detect_and_process(
            service=slo.service,
            slo_config=slo,
            scenario=sc,
            reading_mode="corrected" if ds == "corrected" else "part1",
        )
        reason_steps = [t for t in inc.trajectory if t.stage == "Reason"]
        raw_out = (reason_steps[-1].metadata or {}).get("model_output", "") if reason_steps else ""
        print(f"[{sc:15s}] status={inc.status.value:17s} | mech={inc.attribution.mechanism if inc.attribution else None} | llm_calls={len(reason_steps)}")
        if raw_out:
            print(f"    RAW_LLM: {raw_out[:240]}")


if __name__ == "__main__":
    test_direct_prompts()
    test_pipeline_scenarios()
