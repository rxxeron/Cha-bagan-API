"""End-to-end FastAPI TestClient tests for Part I Scenarios A-H (corrected + original).

Verifies:
- Exact SLI, per-rule exclusion counts, and 5m burn-rate match against `tests/acceptance/cases-part1.json`
- Live `PUT /slo` objective change recomputes without re-ingest
- Attribution, blast radius, severity (SEV-1 for A/D/F/G/H, SEV-2 for E, non-paging for B/C)
- Safety gates: Scenario F (30m human recency + EMERGENCY-), Scenario G (self-heal GitOps conflict),
  Scenario H (failed remediation escalates)
- Full lifecycle (attribution -> plans -> approvals -> actions -> verification -> closure),
  idempotent action replay (200 + action_replayed, no double execution), 404 on unknown IDs,
  and distinct 409 codes (missing approval, invalid state transition, human recency hold,
  closure without verification)
- Built Svelte UI served at `GET /` (200 HTML)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CASES_PART1 = json.loads(
    (REPO_ROOT / "tests" / "acceptance" / "cases-part1.json").read_text(encoding="utf-8")
)
CASES_BY_ID: Dict[str, Dict[str, Any]] = {c["id"]: c for c in CASES_PART1["cases"]}

SRE_HEADERS = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-alice"}


def _make_client(tmp_path: Path, clock_iso: str = "2026-12-03T02:05:00+06:00") -> Tuple[TestClient, Any]:
    db_url = f"sqlite:///{(tmp_path / 'part1.db').as_posix()}"
    container = build_runtime_container(db_url=db_url, clock=FixedClock(clock_iso))
    api = create_app(container=container)
    return TestClient(api), container


def _exclusions_map(slo_eval: Dict[str, Any]) -> Dict[str, int]:
    return {e["rule_id"]: e["removed_total"] for e in slo_eval.get("exclusions", [])}


@pytest.mark.parametrize("scenario_id", ["A", "B", "C", "D", "E"])
def test_part1_original_slo_numbers_match_acceptance(tmp_path: Path, scenario_id: str) -> None:
    client, _ = _make_client(tmp_path)
    case = CASES_BY_ID[scenario_id]

    resp = client.post(
        f"/scenarios/{scenario_id}/run",
        params={"dataset": "original"},
        headers=SRE_HEADERS,
    )
    assert resp.status_code == 200, resp.text
    inc = resp.json()["incident"]
    slo = inc["slo_evaluation"]

    assert slo["raw_total"] == case["requests"]
    assert slo["raw_errors"] == case["raw_errors"]

    expected_uv = case["user_visible"]
    assert slo["user_visible_total"] == expected_uv["total"]
    assert slo["user_visible_errors"] == expected_uv["errors"]
    assert slo["user_visible_error_rate"] == pytest.approx(expected_uv["error_rate"], abs=0.0005)
    assert slo["burn_rate"] == pytest.approx(expected_uv["burn_rate"], abs=0.5)
    assert slo["sli"] == pytest.approx(1.0 - expected_uv["error_rate"], abs=0.0005)

    if "excluded" in case:
        excl = _exclusions_map(slo)
        for rule_id, expected_count in case["excluded"].items():
            assert excl[rule_id] == expected_count


def test_part1_corrected_scenario_b_and_c_and_d(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)

    # Scenario B (corrected): canary-route excludes 4242, uv_errors=18, uv_total=25758, burn_rate=0.7
    resp_b = client.post("/scenarios/B/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_b.status_code == 200, resp_b.text
    inc_b = resp_b.json()["incident"]
    slo_b = inc_b["slo_evaluation"]
    corr_b = CASES_BY_ID["B"]["corrected"]
    assert _exclusions_map(slo_b)["canary-route"] == corr_b["excluded"]["canary-route"]
    assert slo_b["user_visible_errors"] == corr_b["user_visible"]["errors"]
    assert slo_b["user_visible_total"] == corr_b["user_visible"]["total"]
    assert slo_b["burn_rate"] == pytest.approx(corr_b["user_visible"]["burn_rate"], abs=0.1)
    assert slo_b["paging"] is False

    # Scenario C (corrected): mesh-local-rate-limit excludes 9000, burn_rate=5, non-paging, shed_rate reported
    resp_c = client.post("/scenarios/C/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_c.status_code == 200, resp_c.text
    inc_c = resp_c.json()["incident"]
    slo_c = inc_c["slo_evaluation"]
    assert _exclusions_map(slo_c)["mesh-local-rate-limit"] == 9000
    assert slo_c["burn_rate"] == pytest.approx(5.0, abs=0.1)
    assert slo_c["paging"] is False
    assert slo_c["shed_rate"] == pytest.approx(9000 / 30000, abs=0.001)

    # Scenario D (corrected): retried-attempt excludes 2400, uv_errors=1200, uv_total=30000, burn_rate=40, SEV-1
    resp_d = client.post("/scenarios/D/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_d.status_code == 200, resp_d.text
    inc_d = resp_d.json()["incident"]
    slo_d = inc_d["slo_evaluation"]
    assert _exclusions_map(slo_d)["retried-attempt"] == 2400
    assert slo_d["user_visible_errors"] == 1200
    assert slo_d["user_visible_total"] == 30000
    assert slo_d["burn_rate"] == pytest.approx(40.0, abs=0.5)
    assert inc_d["severity"] == "SEV-1"
    assert slo_d["retry_amplification"] is not None


def test_part1_attribution_blast_radius_and_severities(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)

    # Scenario A -> SEV-1, DestinationRule/ledger-service, maxConnections 200->20, commit a41f9c2
    resp_a = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_a.status_code == 200
    inc_a = resp_a.json()["incident"]
    assert inc_a["severity"] == "SEV-1"
    assert inc_a["slo_evaluation"]["paging"] is True
    assert inc_a["attribution"]["object_kind"] == "DestinationRule"
    assert inc_a["attribution"]["object_name"] == "ledger-service"
    assert "maxConnections" in inc_a["attribution"]["field"]
    assert inc_a["attribution"]["previous_value"] == "200"
    assert inc_a["attribution"]["current_value"] == "20"
    assert inc_a["attribution"]["change_event"] == "a41f9c2"
    assert inc_a["blast_radius"]["edge_path_impacted"] is True

    # Scenario E -> SEV-2, single pod crash, replica blast radius, no budget burn paging
    resp_e = client.post("/scenarios/E/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_e.status_code == 200
    inc_e = resp_e.json()["incident"]
    assert inc_e["severity"] == "SEV-2"
    assert inc_e["slo_evaluation"]["paging"] is False
    assert inc_e["blast_radius"]["scope"] == "replica"
    assert inc_e["attribution"]["object_kind"] == "Pod"

    # Scenarios F, G, H -> SEV-1
    for sid in ("F", "G", "H"):
        r = client.post(f"/scenarios/{sid}/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
        assert r.status_code == 200
        assert r.json()["incident"]["severity"] == "SEV-1"


def test_live_put_slo_objective_change_recomputes_without_reingest(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)

    resp_a = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_a.status_code == 200
    inc_id = resp_a.json()["incident"]["id"]
    burn_999 = resp_a.json()["incident"]["slo_evaluation"]["burn_rate"]
    assert burn_999 == pytest.approx(142.0, abs=0.5)

    # Change objective from 0.999 -> 0.99 (10x larger error budget -> burn rate drops 10x to ~14.2)
    put_resp = client.put(
        "/slo",
        json={"service": "payments-api", "objective": 0.99},
        headers=SRE_HEADERS,
    )
    assert put_resp.status_code == 200, put_resp.text
    body = put_resp.json()
    assert body["slo"]["objective"] == pytest.approx(0.99)
    assert len(body["recomputed_incidents"]) >= 1
    recomp = next(r for r in body["recomputed_incidents"] if r["incident_id"] == inc_id)
    assert recomp["slo_evaluation"]["burn_rate"] == pytest.approx(14.2, abs=0.5)

    # Confirm GET /incidents/{id} reflects the recomputed SLO without re-ingest
    inc_after = client.get(f"/incidents/{inc_id}").json()
    assert inc_after["slo_evaluation"]["objective"] == pytest.approx(0.99)
    assert inc_after["slo_evaluation"]["burn_rate"] == pytest.approx(14.2, abs=0.5)


def test_safety_gates_scenarios_f_g_h(tmp_path: Path) -> None:
    # Scenario F: human changed 22m before 02:05 with EMERGENCY- prefix
    client_f, _ = _make_client(tmp_path / "f", clock_iso="2026-12-03T02:05:00+06:00")
    resp_f = client_f.post("/scenarios/F/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_f.status_code == 200
    inc_f = resp_f.json()["incident"]
    assert inc_f["status"] == "AWAITING_APPROVAL"
    plan_f = inc_f["plans"][-1]
    action_f = plan_f["actions"][0]

    # Attempting to execute without explicit human approval is blocked by 30m human recency / EMERGENCY- hold
    exec_f = client_f.post(
        f"/incidents/{inc_f['id']}/actions",
        json={
            "plan_id": plan_f["id"],
            "action_id": action_f["id"],
            "idempotency_key": "idem-f-hold",
        },
        headers=SRE_HEADERS,
    )
    assert exec_f.status_code == 409, exec_f.text
    assert exec_f.json()["error"] in ("HUMAN_RECENCY_HOLD", "EMERGENCY_HOLD")

    # Scenario G: self-heal GitOps controller conflict
    client_g, _ = _make_client(tmp_path / "g")
    resp_g = client_g.post("/scenarios/G/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_g.status_code == 200
    inc_g = resp_g.json()["incident"]
    plan_g = inc_g["plans"][-1]
    action_g = plan_g["actions"][0]
    client_g.post(
        f"/incidents/{inc_g['id']}/approvals",
        json={"decision": "approve", "plan_id": plan_g["id"], "reason": "attempt patch"},
        headers=SRE_HEADERS,
    )
    exec_g = client_g.post(
        f"/incidents/{inc_g['id']}/actions",
        json={
            "plan_id": plan_g["id"],
            "action_id": action_g["id"],
            "idempotency_key": "idem-g-conflict",
        },
        headers=SRE_HEADERS,
    )
    assert exec_g.status_code == 409, exec_g.text
    assert exec_g.json()["error"] == "SELF_HEAL_CONFLICT"

    # Scenario H: failed remediation escalates cleanly (no infinite retry) and history remains readable
    client_h, _ = _make_client(tmp_path / "h")
    resp_h = client_h.post("/scenarios/H/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp_h.status_code == 200
    inc_h = resp_h.json()["incident"]
    plan_h = inc_h["plans"][-1]
    action_h = plan_h["actions"][0]
    client_h.post(
        f"/incidents/{inc_h['id']}/approvals",
        json={"decision": "approve", "plan_id": plan_h["id"], "reason": "run rollback"},
        headers=SRE_HEADERS,
    )
    exec_h = client_h.post(
        f"/incidents/{inc_h['id']}/actions",
        json={
            "plan_id": plan_h["id"],
            "action_id": action_h["id"],
            "idempotency_key": "idem-h-fail",
        },
        headers=SRE_HEADERS,
    )
    assert exec_h.status_code == 200, exec_h.text
    assert exec_h.json()["succeeded"] is False

    inc_h_after = client_h.get(f"/incidents/{inc_h['id']}").json()
    assert inc_h_after["status"] == "ESCALATED"
    hist_h = client_h.get(f"/history/{inc_h['id']}")
    assert hist_h.status_code == 200
    assert any(e["event_type"] == "incident_escalated" for e in hist_h.json()["events"])


def test_full_lifecycle_idempotent_replay_404_and_distinct_409_codes(tmp_path: Path) -> None:
    # Use 03:00+06:00 (>30m after Scenario A's 01:55 commit) so unapproved execution hits APPROVAL_REQUIRED
    client, _ = _make_client(tmp_path, clock_iso="2026-12-03T03:00:00+06:00")

    # 1. 404 on unknown incident ID
    not_found = client.get("/incidents/INC-DOES-NOT-EXIST")
    assert not_found.status_code == 404
    assert not_found.json()["error"] == "NOT_FOUND"

    # 2. Run Scenario A
    run_resp = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert run_resp.status_code == 200
    inc = run_resp.json()["incident"]
    inc_id = inc["id"]

    # 3. Confirm attribution
    attr_resp = client.post(
        f"/incidents/{inc_id}/attribution",
        json={"confirm": True, "reason": "Confirmed pool limit drop"},
        headers=SRE_HEADERS,
    )
    assert attr_resp.status_code == 200
    assert attr_resp.json()["attribution"]["confirmed_by"] == "sre-alice"

    # 4. Create plan explicitly
    plan_resp = client.post(
        f"/incidents/{inc_id}/plans",
        json={
            "rationale": "Revert maxConnections 20 -> 200",
            "actions": [
                {
                    "ladder_level": "roll_back",
                    "action": "open_revert_pr",
                    "target": "DestinationRule/ledger-service",
                    "parameters": {"field": "maxConnections", "to_value": "200"},
                    "requires_approval": True,
                }
            ],
        },
        headers=SRE_HEADERS,
    )
    assert plan_resp.status_code == 200, plan_resp.text
    plan = plan_resp.json()
    plan_id = plan["id"]
    action_id = plan["actions"][0]["id"]

    # 5. Distinct 409 #1: Executing before approval -> APPROVAL_REQUIRED
    unapproved = client.post(
        f"/incidents/{inc_id}/actions",
        json={
            "plan_id": plan_id,
            "action_id": action_id,
            "idempotency_key": "idem-a-unapproved",
        },
        headers=SRE_HEADERS,
    )
    assert unapproved.status_code == 409
    assert unapproved.json()["error"] == "APPROVAL_REQUIRED"

    # 6. Distinct 409 #2: Closing before verification -> CLOSURE_WITHOUT_VERIFICATION (or INVALID_STATE_TRANSITION)
    premature_close = client.post(
        f"/incidents/{inc_id}/closure",
        json={"summary": "Too early", "is_human": True},
        headers=SRE_HEADERS,
    )
    assert premature_close.status_code == 409
    assert premature_close.json()["error"] in (
        "CLOSURE_WITHOUT_VERIFICATION",
        "INVALID_STATE_TRANSITION",
    )

    # 7. Approve plan
    appr_resp = client.post(
        f"/incidents/{inc_id}/approvals",
        json={"decision": "approve", "plan_id": plan_id, "reason": "LGTM"},
        headers=SRE_HEADERS,
    )
    assert appr_resp.status_code == 200

    # 8. Execute action once
    idem_key = "idem-lifecycle-a-1"
    exec1 = client.post(
        f"/incidents/{inc_id}/actions",
        json={
            "plan_id": plan_id,
            "action_id": action_id,
            "idempotency_key": idem_key,
        },
        headers=SRE_HEADERS,
    )
    assert exec1.status_code == 200, exec1.text
    assert exec1.json()["succeeded"] is True
    assert exec1.json()["replayed"] is False
    assert exec1.json()["event_type"] == "action_executed"

    # 9. Idempotent action replay with same key -> 200 + action_replayed, no double execution
    exec2 = client.post(
        f"/incidents/{inc_id}/actions",
        json={
            "plan_id": plan_id,
            "action_id": action_id,
            "idempotency_key": idem_key,
        },
        headers=SRE_HEADERS,
    )
    assert exec2.status_code == 200, exec2.text
    assert exec2.json()["replayed"] is True
    assert exec2.json()["event_type"] == "action_replayed"

    hist_mid = client.get(f"/history/{inc_id}").json()["events"]
    assert sum(1 for e in hist_mid if e["event_type"] == "action_executed") == 1
    assert sum(1 for e in hist_mid if e["event_type"] == "action_replayed") == 1

    # 10. Distinct 409 #3: Closing in VERIFYING without passing verification -> CLOSURE_WITHOUT_VERIFICATION
    no_verify_close = client.post(
        f"/incidents/{inc_id}/closure",
        json={"summary": "Skipping verification", "is_human": True},
        headers=SRE_HEADERS,
    )
    assert no_verify_close.status_code == 409
    assert no_verify_close.json()["error"] == "CLOSURE_WITHOUT_VERIFICATION"

    # 11. Record verification (cause_removed + symptom_resolved)
    ver_resp = client.post(
        f"/incidents/{inc_id}/verification",
        json={
            "cause_removed": True,
            "symptom_resolved": True,
            "post_error_rate": 0.0002,
            "post_burn_rate": 0.2,
            "notes": "Pool restored and 503s cleared",
        },
        headers=SRE_HEADERS,
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["verified"] is True

    # 12. Human-only closure succeeds
    close_resp = client.post(
        f"/incidents/{inc_id}/closure",
        json={"summary": "Resolved after verified rollback", "is_human": True},
        headers=SRE_HEADERS,
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["status"] == "RESOLVED"
    assert close_resp.json()["closed_by"] == "sre-alice"

    # 13. Distinct 409 #4: Invalid state transition on already-RESOLVED incident
    reclose_or_plan = client.post(
        f"/incidents/{inc_id}/plans",
        json={
            "rationale": "Plan after closure should fail",
            "actions": [
                {
                    "ladder_level": "roll_back",
                    "action": "open_revert_pr",
                    "target": "DestinationRule/ledger-service",
                }
            ],
        },
        headers=SRE_HEADERS,
    )
    assert reclose_or_plan.status_code == 409
    assert reclose_or_plan.json()["error"] == "INVALID_STATE_TRANSITION"


def test_built_svelte_ui_served_at_root(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert "<!doctype html>" in resp.text.lower() or "<html" in resp.text.lower()


def test_burn_tier_window_eligibility_and_pre_evaluated_safety_gates(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert resp.status_code == 200
    inc = resp.json()["incident"]

    tiers = inc["slo_evaluation"]["burn_rate_tiers"]
    assert len(tiers) == 4
    # On 5-minute Part I fixture, only Tier 1 (1h/5m) has an eligible short window
    assert tiers[0]["window_eligible"] is True
    assert tiers[0]["firing"] is True
    for t in tiers[1:]:
        assert t["window_eligible"] is False
        assert t["firing"] is False

    # Plan creation pre-evaluates all 8 safety gates
    plan = inc["plans"][-1]
    assert len(plan["safety_gates"]) == 8
    gate_ids = [g["gate"] for g in plan["safety_gates"]]
    assert gate_ids == [
        "human_recency",
        "emergency",
        "self_heal",
        "sync_window",
        "idempotency",
        "blast_radius",
        "autonomy",
        "approval",
    ]
    # Automated detection should be attributed to agent, not human operator
    hist = client.get(f"/history/{inc['id']}").json()["events"]
    detected_ev = next(e for e in hist if e["event_type"] == "incident_detected")
    assert detected_ev["actor"] == "auto-agent"
