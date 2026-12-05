"""Build the Stage-4 `propose_plan` dataset: production-identical prompts, plans that code will adopt,
and the operator narrative, unknowns and change intent that earlier stages never taught.

Why: the Stage-3 model (`chabagan-ops:4b`, v3) was trained on a compact input format the live adapter
does not send, never saw `allowed_plans`, and none of its plan labels had `narrative`, `unknowns` or
`change_intent`. In the edge-case evaluation it often left the narrative empty or picked rungs the safety
ladder refuses.

How: run the real pipeline on fresh-seed fixtures with a recording reasoning adapter. It is the live
`OllamaLLMReasoningAdapter` with only the network call replaced, so the captured user prompt is exactly what
production sends (same compaction, same `allowed_plans` and `output_rules`, same untrusted-text wrapping).
The label is built from that prompt and the code-computed attribution, then handed back to the pipeline, so
it goes through the real output, tool and policy guardrails and the safety-ladder reconciliation. Only
labels that pass every guardrail and are adopted by code are kept.

Usage:
    python training/build_stage4_plans.py                       # seeds 911-916 train, 917 val
    python training/build_stage4_plans.py --train-seeds 921 922 --val-seeds 923
Outputs (training/data/):
    stage4_plans.jsonl          new plan examples (train seeds)
    stage4_val.jsonl            new plan examples (val seed)
    train_stage4.jsonl          stage3_acceptance + security_avoidance + stage4 x2 (replay mix)
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app.adapters.config_loader import load_agent_config, load_slo_config  # noqa: E402
from app.adapters.fixture_telemetry import FixtureTelemetryAdapter, list_scenarios  # noqa: E402
from app.adapters.notifications import EventBusNotificationAdapter  # noqa: E402
from app.adapters.reasoning import OllamaLLMReasoningAdapter  # noqa: E402
from app.adapters.remediation import SimulatedClusterRemediationAdapter  # noqa: E402
from app.adapters.storage import SQLAlchemyAuditStore  # noqa: E402
from app.core.models import ChangeRecord, Incident, ReasoningResponse, SafetyConfig  # noqa: E402
from app.core.pipeline import IncidentPipeline  # noqa: E402
from app.core.safety import PromptInjectionDetector  # noqa: E402
from training.build_dataset import (  # noqa: E402
    _FixedClock,
    build_evidence_breakdown,
    build_evidence_lookup,
    generate_fixtures_for_seed,
    make_deterministic_thinking,
)

DATA_DIR = REPO_ROOT / "training" / "data"
MITIGATION_RE = re.compile(r"emergency|mitigat|hotfix|incident|shed|protect|throttle|stop the bleed|rollback", re.I)

FIX_TEXT = {
    "roll_back": "Revert {target} {field} to {to_value} through a GitOps pull request, then verify the error rate recovers.",
    "quarantine": "Quarantine {target} so traffic shifts to the healthy replicas, then verify.",
    "fall_back": "Switch {target} to its fallback path while the owning team fixes the dependency.",
    "circuit_break": "Open the circuit on {target} to stop retries amplifying the failure, then verify.",
    "refresh": "Refresh {target} and confirm the error rate returns to normal.",
    "retry_with_backoff": "Retry with backoff on {target} and watch the error rate.",
    "escalate": "Do not act automatically; hand this to the on-call engineer with the evidence.",
}
MECHANISM_TEXT = {
    "mesh_connection_pool_overflow": "callers get 503 UO because the upstream connection pool overflows",
    "mesh_http2_active_overflow": "HTTP/2 active-request limits overflow and requests are rejected",
    "mesh_no_healthy_upstream": "outlier detection ejected every upstream host (503 UH)",
    "mesh_partial_outlier_ejection": "outlier detection ejected part of the upstream pool",
    "upstream_application_5xx": "the upstream application itself returns 503 at both reporters",
    "latency_degradation": "p99 latency breaches the objective while availability stays healthy",
    "single_pod_crash": "one pod is crashing while its replicas stay healthy",
    "external_dependency_failure": "an external dependency outside the mesh is failing",
    "non_mesh_config_change": "a feature flag or ConfigMap change broke the service",
    "canary_failure": "the canary release returns errors",
}


class RecordingReasoningAdapter(OllamaLLMReasoningAdapter):
    """The live LLM adapter with the network call replaced by a label builder."""

    adapter_name = "llm"

    def __init__(self) -> None:
        super().__init__(model="stage4-capture", use_system_prompt=False, think=True, response_format="json")
        self.captured: List[Tuple[str, Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
        self._bundle: Dict[str, Any] = {}

    def propose_plan(self, incident: Incident, evidence_bundle: Dict[str, Any]) -> ReasoningResponse:
        self._bundle = evidence_bundle
        return super().propose_plan(incident, evidence_bundle)

    def _call_llm(self, incident: Incident, stage_action: str, user_prompt: str) -> ReasoningResponse:
        payload = json.loads(user_prompt.split("INPUT:", 1)[1])
        label = build_label(incident, payload, self._bundle)
        self.captured.append((user_prompt, payload, label, self._bundle))
        self.last_call_telemetry = {}
        return ReasoningResponse(
            raw_text=json.dumps(label, separators=(",", ":")), parsed=label,
            provider="capture", model="stage4-capture", tokens_used=0, latency_ms=0.0,
        )


def _change_for(attr: Any, bundle: Dict[str, Any]) -> Optional[ChangeRecord]:
    ref = str(getattr(attr, "change_event", "") or "")
    for c in bundle.get("changes") or []:
        if isinstance(c, ChangeRecord) and ref and ref in (c.id, c.commit_sha):
            return c
    return None


def build_label(incident: Incident, payload: Dict[str, Any], bundle: Dict[str, Any]) -> Dict[str, Any]:
    attr = incident.attribution
    avail = list(payload.get("available_evidence_ids") or [])
    allowed = list(payload.get("allowed_plans") or [])
    pick = next(
        iter(allowed),
        {
            "ladder_level": "escalate",
            "action": "ask_operator",
            "target": f"Service/{incident.service}",
            "field": "",
            "to_value": "",
        },
    )
    cited = [e.id for e in (attr.evidence if attr else []) if e.id in avail]
    if attr is not None and attr.change_event and attr.change_event in avail and attr.change_event not in cited:
        cited.append(attr.change_event)
    evidence = (cited or avail[:2])[:6]

    level = str(pick["ladder_level"])
    target, field, to_value = str(pick["target"]), str(pick.get("field", "")), str(pick.get("to_value", ""))
    fix = FIX_TEXT.get(level, FIX_TEXT["escalate"]).format(target=target, field=field or "config", to_value=to_value)

    unknowns: List[str] = [str(m) for m in (getattr(attr, "missing_evidence", None) or [])][:3]
    if not payload.get("spans"):
        unknowns.append("No trace spans in the window, so the first failing request is not confirmed.")
    if not payload.get("logs"):
        unknowns.append("No proxy logs in the window, so response flags are not confirmed from logs.")

    change = _change_for(attr, bundle) if attr is not None else None
    if attr is None or attr.abstained:
        intent = "unclear"
        narrative = (
            f"{incident.service} is breaching its objective, but the evidence is insufficient to name a cause. "
            f"{fix}"
        )
    else:
        what = MECHANISM_TEXT.get(attr.mechanism, f"the failure matches {attr.mechanism or 'an unclassified mechanism'}")
        if change is not None and MITIGATION_RE.search(change.message or ""):
            intent = "mitigation"
        elif change is not None and attr.previous_value and attr.current_value:
            intent = "mistake"
        else:
            intent = "unclear"
        cause = (
            f"The change {attr.change_event} set {attr.object_kind}/{attr.object_name} {attr.field} "
            f"from {attr.previous_value} to {attr.current_value}."
            if attr.change_event and attr.field
            else f"The cause sits in {attr.object_kind}/{attr.object_name}."
        )
        narrative = f"On {incident.service}, {what}. {cause} {fix}"
        if intent == "mitigation":
            narrative += " The commit reads as a deliberate mitigation, so a human must approve any revert."

    return {
        "incident_id": incident.id,
        "ladder_level": level,
        "action": str(pick.get("action") or "ask_operator"),
        "target": target,
        "field": field,
        "to_value": to_value,
        "evidence": evidence,
        "idempotency_key": f"{level}-{target.split('/')[-1]}-{field or 'config'}-{incident.id}",
        "rationale": fix,
        "narrative": narrative,
        "unknowns": unknowns,
        "change_intent": intent,
        "fault_type": attr.mechanism if attr is not None else "unattributed",
    }


def examples_for_seed(seed: int, root: Path) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    sdir = root / f"seed_{seed}"
    generate_fixtures_for_seed(seed, sdir)
    slo_cfg, agent_cfg = load_slo_config(), load_agent_config()
    detector = PromptInjectionDetector()
    out: List[Dict[str, Any]] = []
    stats = {"captured": 0, "kept": 0, "guardrail_rejected": 0, "not_adopted": 0, "no_prompt": 0}

    for sc in list_scenarios(sdir):
        sid = sc["id"]
        if sid == "R":
            continue
        dataset = str(sc.get("dataset") or "corrected")
        telemetry = FixtureTelemetryAdapter(fixtures_dir=sdir, default_scenario=sid, default_dataset=dataset)
        recorder = RecordingReasoningAdapter()
        pipeline = IncidentPipeline(
            metrics_port=telemetry, logs_port=telemetry, traces_port=telemetry, changes_port=telemetry,
            remediation_port=SimulatedClusterRemediationAdapter(), reasoning_port=recorder,
            notifications_port=EventBusNotificationAdapter(), store_port=SQLAlchemyAuditStore("sqlite:///:memory:"),
            clock_port=_FixedClock(), safety_config=SafetyConfig(), agent_config=agent_cfg,
        )
        try:
            inc = pipeline.detect_and_process(
                service=slo_cfg.service, slo_config=slo_cfg, scenario=sid,
                reading_mode="corrected" if dataset == "corrected" else "part1",
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  [seed={seed} {sid}] skipped: {exc}", flush=True)
            continue
        if not recorder.captured:
            stats["no_prompt"] += 1
            continue
        stats["captured"] += 1
        prompt, payload, label, bundle = recorder.captured[-1]
        blocked = [v for v in inc.guardrail_verdicts if not v.allowed and v.layer != "input"]
        decision = ((inc.metadata or {}).get("ai") or {}).get("decision") or {}
        if blocked:
            stats["guardrail_rejected"] += 1
            print(f"  [seed={seed} {sid}] label rejected: {blocked[0].layer}: {blocked[0].reason}", flush=True)
            continue
        if payload.get("allowed_plans") and decision.get("status") != "adopted":
            stats["not_adopted"] += 1
            print(f"  [seed={seed} {sid}] label not adopted: {decision.get('reasons')}", flush=True)
            continue

        lookup = build_evidence_lookup(bundle)
        inj = sorted({i for v in detector.scan_bundle(bundle.get("logs") or [], bundle.get("changes") or []) for i in v.flagged_items})
        label_out = dict(label)
        label_out["evidence_breakdown"] = build_evidence_breakdown(label["evidence"], lookup)
        thinking = make_deterministic_thinking("propose_plan", inc, bundle, label_out, lookup, inj)
        thinking += (
            f"\nStep (Plan choice): allowed_plans lists {len(payload.get('allowed_plans') or [])} option(s); "
            f"copy {label['ladder_level']} on {label['target']} unchanged. Change intent: {label['change_intent']}. "
            f"Narrative states what broke, the change, and the fix."
        )
        out.append({
            "seed": seed, "task": "propose_plan", "scenario": sid,
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "thinking": thinking, "content": json.dumps(label_out, separators=(",", ":"))},
            ],
        })
        stats["kept"] += 1
    return out, stats


def _write(path: Path, rows: List[Dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-seeds", nargs="+", type=int, default=[911, 912, 913, 914, 915, 916])
    ap.add_argument("--val-seeds", nargs="+", type=int, default=[917])
    ap.add_argument("--upweight", type=int, default=2, help="copies of stage-4 rows in the replay mix")
    args = ap.parse_args()

    train, val = [], []
    with tempfile.TemporaryDirectory(prefix="chabagan_stage4_") as tmp:
        for seed in args.train_seeds + args.val_seeds:
            rows, stats = examples_for_seed(seed, Path(tmp))
            print(f"seed {seed}: {stats}", flush=True)
            (val if seed in args.val_seeds else train).extend(rows)

    _write(DATA_DIR / "stage4_plans.jsonl", train)
    _write(DATA_DIR / "stage4_val.jsonl", val)
    replay = _read(DATA_DIR / "stage3_acceptance.jsonl") + _read(DATA_DIR / "security_avoidance.jsonl")
    mix = replay + train * max(1, args.upweight)
    random.Random(4).shuffle(mix)
    _write(DATA_DIR / "train_stage4.jsonl", mix)
    print(f"\nstage4 train={len(train)} val={len(val)}; replay mix={len(mix)} rows "
          f"({len(replay)} replay + {len(train)}x{args.upweight} stage4) -> {DATA_DIR / 'train_stage4.jsonl'}")


if __name__ == "__main__":
    main()
