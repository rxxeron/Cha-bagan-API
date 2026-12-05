"""The model's guardrail-approved plan chooses the recovery action, but only inside the safety ladder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app
from app.core.models import ReasoningResponse

H = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-bob"}


class _FakeModel:
    adapter_name = "llm"

    def __init__(self, plan: Dict[str, Any]) -> None:
        self.plan = plan

    def propose_attribution(self, incident: Any, bundle: Dict[str, Any]) -> ReasoningResponse:
        return ReasoningResponse(raw_text="{}", parsed={}, provider="fake", model="fake-model")

    def propose_plan(self, incident: Any, bundle: Dict[str, Any]) -> ReasoningResponse:
        plan = {"incident_id": incident.id, "evidence": sorted(bundle["known_evidence_ids"])[:2], **self.plan}
        return ReasoningResponse(raw_text=json.dumps(plan), parsed=plan, provider="fake", model="fake-model")


def _run(tmp_path: Path, plan: Dict[str, Any]) -> Dict[str, Any]:
    c = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'm.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    c.reasoning = _FakeModel(plan)
    c.pipeline._reasoning = c.reasoning
    client = TestClient(create_app(container=c))
    return client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=H).json()["incident"]


def test_safe_model_choice_is_adopted_with_its_rationale_and_narrative(tmp_path: Path) -> None:
    inc = _run(tmp_path, {
        "ladder_level": "roll_back", "action": "open_revert_pr", "target": "DestinationRule/ledger-service",
        "field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "200",
        "idempotency_key": "k", "rationale": "Pool cut to 20 by a41f9c2; revert restores capacity.",
        "narrative": "payments-api fails because ledger's pool was cut; revert the commit.",
        "unknowns": ["whether other callers share the pool"], "change_intent": "mistake",
    })
    ai = inc["metadata"]["ai"]
    assert ai["decision"]["status"] == "adopted"
    assert ai["change_intent"] == "mistake" and ai["unknowns"]
    assert inc["plans"][0]["rationale"].startswith("fake:fake-model:")
    assert inc["plans"][0]["actions"][0]["ladder_level"] == "roll_back"


def test_unsafe_model_value_is_refused_and_rules_plan_kept(tmp_path: Path) -> None:
    inc = _run(tmp_path, {
        "ladder_level": "roll_back", "action": "open_revert_pr", "target": "DestinationRule/ledger-service",
        "field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "99999",
        "idempotency_key": "k", "rationale": "set it huge", "narrative": "n", "unknowns": [], "change_intent": "unclear",
    })
    decision = inc["metadata"]["ai"]["decision"]
    assert decision["status"] == "kept_rules"
    assert any("last known good value" in r for r in decision["reasons"])
    assert inc["plans"][0]["actions"][0]["parameters"]["to_value"] == "200"


def test_model_reading_a_mitigation_forces_human_approval(tmp_path: Path) -> None:
    inc = _run(tmp_path, {
        "ladder_level": "roll_back", "action": "open_revert_pr", "target": "DestinationRule/ledger-service",
        "field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "200",
        "idempotency_key": "k", "rationale": "r", "narrative": "n", "unknowns": [], "change_intent": "mitigation",
    })
    assert all(a["requires_approval"] for a in inc["plans"][0]["actions"])


def _client(tmp_path: Path) -> TestClient:
    c = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'v.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    return TestClient(create_app(container=c))


def _executed(client: TestClient, scenario: str, dataset: str) -> str:
    inc = client.post(f"/scenarios/{scenario}/run", params={"dataset": dataset}, headers=H).json()["incident"]
    plan, act = inc["plans"][0], inc["plans"][0]["actions"][0]
    client.post(f"/incidents/{inc['id']}/approvals", json={"decision": "approve", "plan_id": plan["id"], "action_id": act["id"]}, headers=H)
    client.post(f"/incidents/{inc['id']}/actions", json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": act["idempotency_key"]}, headers=H)
    return inc["id"]


def test_declared_recovery_refused_when_telemetry_can_measure_it(tmp_path: Path) -> None:
    client = _client(tmp_path)
    inc_id = _executed(client, "M", "advanced")
    resp = client.post(f"/incidents/{inc_id}/verification", json={"cause_removed": True, "symptom_resolved": True}, headers=H)
    assert resp.status_code == 409
    closed = client.post(f"/incidents/{inc_id}/closure", json={"summary": "done"}, headers=H)
    assert closed.status_code == 409  # still burning, nothing measured: cannot close


def test_manual_recovery_allowed_only_without_telemetry_and_labelled(tmp_path: Path) -> None:
    client = _client(tmp_path)
    inc_id = _executed(client, "A", "corrected")
    resp = client.post(f"/incidents/{inc_id}/verification", json={"cause_removed": True, "symptom_resolved": True}, headers=H)
    assert resp.status_code == 200, resp.text
    assert "operator-asserted" in resp.json()["notes"]
