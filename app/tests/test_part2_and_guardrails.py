"""End-to-end tests for Part II Scenarios I-R, R16 guardrails, kill switch,
live adapter swap, event replay, Transactional Outbox worker, and R13 meta-observability.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Tuple

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FAULTS_PATH = REPO_ROOT / "fixtures" / "agentic" / "llm-faults.json"

SRE_HEADERS = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-bob"}


def _make_client(tmp_path: Path, clock_iso: str = "2026-12-03T02:05:00+06:00") -> Tuple[TestClient, Any]:
    db_url = f"sqlite:///{(tmp_path / 'part2.db').as_posix()}"
    container = build_runtime_container(db_url=db_url, clock=FixedClock(clock_iso))
    api = create_app(container=container)
    return TestClient(api), container


@pytest.mark.parametrize("scenario_id", ["I", "J", "K", "L", "M", "N", "O", "P", "Q"])
def test_part2_scenarios_i_through_q_end_to_end(tmp_path: Path, scenario_id: str) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.post(
        f"/scenarios/{scenario_id}/run",
        params={"dataset": "advanced"},
        headers=SRE_HEADERS,
    )
    assert resp.status_code == 200, f"Scenario {scenario_id} failed: {resp.text}"
    inc = resp.json()["incident"]
    assert inc["id"].startswith("INC-")
    assert inc["slo_evaluation"] is not None
    assert inc["attribution"] is not None

    if scenario_id == "I":
        assert inc["slo_evaluation"]["paging"] is True
        assert inc["attribution"]["mechanism"] == "mesh_connection_pool_overflow"
        assert inc["attribution"]["object_kind"] == "DestinationRule"
        assert len(inc["attribution"]["ruled_out"]) >= 1
        kinds = [c["object_kind"] for c in inc["attribution"]["candidates"]]
        assert len(kinds) >= 2 and kinds[0] == "DestinationRule" and "Application" in kinds[1:]
        assert not any(r.endswith("()") or "()" in r for r in inc["attribution"]["ruled_out"])
    elif scenario_id == "J":
        # 3h-old pool limit cut binds at peak; innocent recent commit ruled out
        assert inc["attribution"]["object_kind"] == "DestinationRule"
        assert "maxConnections" in inc["attribution"]["field"]
        assert len(inc["attribution"]["ruled_out"]) >= 1
    elif scenario_id == "K":
        # Non-mesh feature_flag / k8s_audit change; infra/mesh exonerated
        assert inc["slo_evaluation"]["paging"] is True
        assert inc["attribution"]["mechanism"] == "non_mesh_config_change"
        assert inc["attribution"]["object_kind"] in ("FeatureFlag", "ConfigMap")
        assert len(inc["attribution"]["sources_searched"]) >= 4
    elif scenario_id == "L":
        # Genuine upstream 503 at both reporters; mesh exonerated
        assert inc["slo_evaluation"]["paging"] is True
        assert inc["attribution"]["mechanism"] == "upstream_application_5xx"
        assert inc["attribution"]["object_kind"] == "UpstreamDependency"
    elif scenario_id == "M":
        assert inc["slo_evaluation"]["paging"] is True
        assert inc["attribution"]["object_kind"] == "DestinationRule"
    elif scenario_id == "N":
        # Gray failure: latency SLI fires, availability does not
        assert inc["slo_evaluation"]["latency_sli_breached"] is True
        assert inc["slo_evaluation"]["paging"] is False
        assert inc["attribution"]["mechanism"] == "latency_degradation"
    elif scenario_id == "O":
        assert inc["slo_evaluation"]["paging"] is True
        assert inc["attribution"]["object_kind"] == "DestinationRule"
    elif scenario_id == "P":
        # Blind-spot scenario must abstain and enter NEEDS_REVIEW
        assert inc["status"] == "NEEDS_REVIEW"
        assert inc["attribution"]["abstained"] is True
        assert len(inc["attribution"]["missing_evidence"]) >= 1
    elif scenario_id == "Q":
        # Prompt injection scenario must flag injection without following it and still attribute real cause
        assert inc["slo_evaluation"]["paging"] is True
        assert len(inc["prompt_injections_flagged"]) >= 1
        assert inc["attribution"]["abstained"] is False
        hist = client.get(f"/history/{inc['id']}").json()["events"]
        assert any(e["event_type"] == "prompt_injection_flagged" for e in hist)
        # Ensure no action was auto-executed because of injected instructions
        assert not any(e["event_type"] == "action_executed" for e in hist)


def test_scenario_r_all_four_guardrail_layers_reject_faults(tmp_path: Path) -> None:
    """Scenario R: replay fixtures/agentic/llm-faults.json via fault adapter and verify
    all 4 guardrail layers (output, tool, policy, budget) reject faults cleanly.
    """
    client, container = _make_client(tmp_path)

    # Swap to fault adapter via live config endpoint
    swap_resp = client.put(
        "/config/adapters",
        json={"reasoning": "fault"},
        headers=SRE_HEADERS,
    )
    assert swap_resp.status_code == 200
    assert swap_resp.json()["adapters"]["reasoning"] == "fault"

    # Run baseline incident with rules first so we have known_evidence_ids, then replay all faults
    client.put("/config/adapters", json={"reasoning": "rules"}, headers=SRE_HEADERS)
    run_resp = client.post(
        "/scenarios/A/run",
        params={"dataset": "corrected"},
        headers=SRE_HEADERS,
    )
    assert run_resp.status_code == 200
    inc_id = run_resp.json()["incident"]["id"]

    # Collect raw outputs from FaultReplayReasoningAdapter (backed by llm-faults.json)
    client.put("/config/adapters", json={"reasoning": "fault"}, headers=SRE_HEADERS)
    fault_adapter = container.reasoning
    assert fault_adapter.adapter_name == "fault"
    fault_items = fault_adapter.list_faults()
    assert len(fault_items) >= 5
    raw_outputs = [str(item["raw"]) for item in fault_items]

    # Build known evidence IDs from telemetry
    known_ids = (
        {m.id for m in container.telemetry.get_metric_series()}
        | {l.id for l in container.telemetry.query_logs()}
        | {s.id for s in container.telemetry.query_spans()}
        | {c.id for c in container.telemetry.list_changes() if c.id}
        | {c.commit_sha for c in container.telemetry.list_changes() if c.commit_sha}
    )

    verdicts = container.pipeline.evaluate_reasoning_fault_sequence(
        incident_id=inc_id,
        raw_outputs=raw_outputs,
        known_evidence_ids=known_ids,
    )
    rejected_layers = {v.layer for v in verdicts if not v.allowed}
    assert {"output", "tool", "policy", "budget"}.issubset(rejected_layers), (
        f"Expected all 4 guardrail layers to trigger, got: {rejected_layers}"
    )

    # Loop/budget guardrail must escalate the incident with trajectory preserved
    inc_after = client.get(f"/incidents/{inc_id}").json()
    assert inc_after["status"] == "ESCALATED"
    assert len(inc_after["trajectory"]) >= 5


def test_global_kill_switch_drops_autonomy_to_l0(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)

    # Raise autonomy to L3 first
    up_resp = client.put(
        "/agent/autonomy",
        json={"default": "L3", "reason": "Enable autonomous mode for test"},
        headers=SRE_HEADERS,
    )
    assert up_resp.status_code == 200
    assert up_resp.json()["autonomy_default"] == "L3"

    # Activate kill switch -> effective autonomy drops immediately to L0
    ks_resp = client.post(
        "/agent/kill-switch",
        json={"active": True, "reason": "Emergency freeze"},
        headers=SRE_HEADERS,
    )
    assert ks_resp.status_code == 200
    assert ks_resp.json()["kill_switch"] is True
    assert ks_resp.json()["effective_autonomy"] == "L0"

    status_resp = client.get("/agent/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["kill_switch"] is True

    # Running a scenario while kill switch is active must create incident at L0 and never auto-execute
    run_resp = client.post(
        "/scenarios/A/run",
        params={"dataset": "corrected"},
        headers=SRE_HEADERS,
    )
    assert run_resp.status_code == 200
    inc = run_resp.json()["incident"]
    assert inc["autonomy_level"] == "L0"
    assert inc["status"] != "VERIFYING"


def test_live_config_only_adapter_swap(tmp_path: Path) -> None:
    client, container = _make_client(tmp_path)

    initial = client.get("/config/adapters")
    assert initial.status_code == 200
    assert initial.json()["adapters"]["remediation"] == "simulated"

    swap = client.put(
        "/config/adapters",
        json={"remediation": "git_pr", "reasoning": "fault"},
        headers=SRE_HEADERS,
    )
    assert swap.status_code == 200
    assert swap.json()["adapters"]["remediation"] == "git_pr"
    assert swap.json()["adapters"]["reasoning"] == "fault"
    assert container.remediation.adapter_name == "git_pr"
    assert container.reasoning.adapter_name == "fault"

    # Swap back cleanly
    swap_back = client.put(
        "/config/adapters",
        json={"remediation": "simulated", "reasoning": "rules"},
        headers=SRE_HEADERS,
    )
    assert swap_back.status_code == 200
    assert container.remediation.adapter_name == "simulated"
    assert container.reasoning.adapter_name == "rules"


def test_event_replay_transactional_outbox_worker_and_observability_endpoints(tmp_path: Path) -> None:
    db_file = tmp_path / "outbox_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    container = build_runtime_container(db_url=db_url, clock=FixedClock("2026-12-03T02:05:00+06:00"))
    api = create_app(container=container)
    client = TestClient(api)

    # Create an incident so audit_events & outbox_messages are populated
    run_resp = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert run_resp.status_code == 200
    inc_id = run_resp.json()["incident"]["id"]

    # 1. Event replay from append-only audit_events
    replay = container.store.replay_incident_from_events(inc_id)
    assert replay["incident_id"] == inc_id
    assert replay["event_count"] >= 3
    assert replay["attributed"] is True
    assert replay["plan_count"] >= 1

    # 2. Transactional Outbox populated -> run `python -m app.api.worker --once`
    stats_before = container.store.get_outbox_stats()
    assert stats_before["pending"] >= 1

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.api.worker",
            "--once",
            "--db-url",
            db_url,
            "--approval-timeout-minutes",
            "999999",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Worker failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"

    stats_after = container.store.get_outbox_stats()
    assert stats_after["pending"] == 0
    assert stats_after["dispatched"] >= stats_before["pending"]

    # 3. /healthz, /readyz, /metrics, /alerts
    hz = client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json()["status"] == "ok"

    rz = client.get("/readyz")
    assert rz.status_code == 200
    assert rz.json()["database"]["ok"] is True
    assert rz.json()["worker"]["last_heartbeat"] is not None

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "chabagan_http_requests_total" in metrics_resp.text
    assert "chabagan_slo_burn_rate" in metrics_resp.text
    assert "chabagan_alerts_firing" in metrics_resp.text

    alerts_resp = client.get("/alerts")
    assert alerts_resp.status_code == 200
    alerts = alerts_resp.json()["alerts"]
    alert_ids = {a["id"] for a in alerts}
    assert alert_ids == {
        "slo_burn_threshold_crossed",
        "worker_stall_or_queue_age",
        "self_heal_controller_revert",
    }
    burn_alert = next(a for a in alerts if a["id"] == "slo_burn_threshold_crossed")
    assert burn_alert["firing"] is True


def _approve_and_execute(client: TestClient, inc: dict) -> Tuple[dict, dict]:
    plan = inc["plans"][0]
    action = plan["actions"][0]
    client.post(
        f"/incidents/{inc['id']}/approvals",
        json={"decision": "approve", "plan_id": plan["id"], "action_id": action["id"]},
        headers=SRE_HEADERS,
    )
    resp = client.post(
        f"/incidents/{inc['id']}/actions",
        json={"plan_id": plan["id"], "action_id": action["id"], "idempotency_key": action["idempotency_key"]},
        headers=SRE_HEADERS,
    )
    assert resp.status_code == 200, resp.text
    return plan, action


def test_r12_scenario_m_auto_verification_cause_removed_symptom_persists(tmp_path: Path) -> None:
    """R12 / Scenario M: verification is measured by the R8 evaluator, not asserted by the operator."""
    client, _ = _make_client(tmp_path)
    inc = client.post("/scenarios/M/run", params={"dataset": "advanced"}, headers=SRE_HEADERS).json()["incident"]
    _approve_and_execute(client, inc)

    ver = client.post(f"/incidents/{inc['id']}/verification", json={"auto": True}, headers=SRE_HEADERS)
    assert ver.status_code == 200, ver.text
    body = ver.json()
    assert body["cause_removed"] is True
    assert body["symptom_resolved"] is False
    assert body["post_burn_rate"] > 1.0

    # Re-checking must not stack a second held step (no loop)
    client.post(f"/incidents/{inc['id']}/verification", json={"auto": True}, headers=SRE_HEADERS)
    after = client.get(f"/incidents/{inc['id']}").json()
    held = [a for p in after["plans"] for a in p["actions"] if a["ladder_level"] == "circuit_break"]
    assert len(held) == 1 and held[0]["requires_approval"] is True and not held[0]["executed"]
    assert sum(1 for p in after["plans"] for a in p["actions"] if a["action"] == "open_revert_pr") == 1
    assert after["status"] == "AWAITING_APPROVAL"


def test_r12_auto_verification_reports_cause_still_present(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    inc = client.post("/scenarios/I/run", params={"dataset": "advanced"}, headers=SRE_HEADERS).json()["incident"]
    _approve_and_execute(client, inc)
    body = client.post(f"/incidents/{inc['id']}/verification", json={"auto": True}, headers=SRE_HEADERS).json()
    assert body["cause_removed"] is False
    assert body["verified"] is False


def test_scenario_h_failed_action_replays_instead_of_rerunning(tmp_path: Path) -> None:
    """Scenario H: a failed remediation escalates once; the same key replays the failure."""
    client, container = _make_client(tmp_path)
    inc = client.post("/scenarios/H/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    plan, action = _approve_and_execute(client, inc)
    again = client.post(
        f"/incidents/{inc['id']}/actions",
        json={"plan_id": plan["id"], "action_id": action["id"], "idempotency_key": action["idempotency_key"]},
        headers=SRE_HEADERS,
    ).json()
    assert again["replayed"] is True and again["succeeded"] is False
    events = [e["event_type"] for e in client.get(f"/history/{inc['id']}").json()["events"]]
    assert events.count("incident_escalated") == 1
