"""Judge-visible human checkpoints (Section 19):

* the same action is held at L2 and executed at L3 after the operator changes the level;
* an operator-edited plan is executed, with the edit stored as a correction.
"""

from __future__ import annotations

from pathlib import Path

from app.tests.test_part2_and_guardrails import SRE_HEADERS, _make_client


def _run_at(client, level: str, scenario: str) -> dict:
    resp = client.put(
        "/agent/autonomy",
        json={"default": level, "reason": f"Operator sets autonomy to {level}"},
        headers=SRE_HEADERS,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["autonomy_default"] == level
    run = client.post(f"/scenarios/{scenario}/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert run.status_code == 200, run.text
    return run.json()["incident"]


def test_same_action_held_at_l2_and_executed_at_l3(tmp_path: Path) -> None:
    held_client, _ = _make_client(tmp_path / "l2")
    held = _run_at(held_client, "L2", "C")
    run_client, _ = _make_client(tmp_path / "l3")
    ran = _run_at(run_client, "L3", "C")

    held_plan, ran_plan = held["plans"][-1], ran["plans"][-1]
    held_actions = [(a["action"], a["target"]) for a in held_plan["actions"]]
    ran_actions = [(a["action"], a["target"]) for a in ran_plan["actions"]]
    assert held_actions == ran_actions, "L2 and L3 must propose the same action"

    # L2: the agent proposes but does not act.
    assert held["autonomy_level"] == "L2"
    assert held_plan["status"] != "EXECUTED"
    assert not any(a["executed"] for a in held_plan["actions"])
    assert held["status"] not in {"VERIFYING", "RESOLVED", "CLOSED"}

    # L3: the same action runs and the incident moves to verification.
    assert ran["autonomy_level"] == "L3"
    assert ran_plan["status"] == "EXECUTED"
    assert all(a["executed"] for a in ran_plan["actions"])
    assert ran["status"] == "VERIFYING"


def test_edited_plan_is_executed_and_the_edit_is_recorded(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    inc_id = inc["id"]
    original = inc["plans"][-1]
    assert original["status"] == "AWAITING_APPROVAL"
    action = dict(original["actions"][0])
    assert action["parameters"]["to_value"] == "200"

    # Operator edits the proposed value before approving it.
    edited_action = {
        "id": action["id"],
        "ladder_level": action["ladder_level"],
        "action": action["action"],
        "target": action["target"],
        "idempotency_key": action["idempotency_key"] + "-edited",
        "idempotency_class": action["idempotency_class"],
        "parameters": {**action["parameters"], "to_value": "150"},
    }
    edit = client.post(
        f"/incidents/{inc_id}/plans",
        json={
            "actions": [edited_action],
            "edit_plan_id": original["id"],
            "edit_reason": "Restore to 150, not 200: capacity review agreed a lower pool",
        },
        headers=SRE_HEADERS,
    )
    assert edit.status_code == 200, edit.text
    plan = edit.json()
    assert plan["edited_by"], "the edit must name who made it"
    assert any("150" in note or "capacity review" in note for note in map(str, plan["edit_notes"]))
    assert plan["actions"][0]["parameters"]["to_value"] == "150"

    approve = client.post(
        f"/incidents/{inc_id}/approvals",
        json={"decision": "approve", "plan_id": plan["id"], "reason": "Edited plan reviewed"},
        headers=SRE_HEADERS,
    )
    assert approve.status_code == 200, approve.text

    execute = client.post(
        f"/incidents/{inc_id}/actions",
        json={
            "plan_id": plan["id"],
            "action_id": plan["actions"][0]["id"],
            "idempotency_key": plan["actions"][0]["idempotency_key"],
        },
        headers=SRE_HEADERS,
    )
    assert execute.status_code in (200, 201, 202), execute.text

    after = client.get(f"/incidents/{inc_id}").json()
    executed = next(p for p in after["plans"] if p["id"] == plan["id"])
    assert executed["actions"][0]["executed"] is True
    assert executed["actions"][0]["parameters"]["to_value"] == "150"
    assert executed["edited_by"]


def test_executed_plan_is_not_asked_for_again(tmp_path: Path) -> None:
    """Approve + execute once; opening the incident and asking for a plan again must not re-ask for approval."""
    client, _ = _make_client(tmp_path)
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    inc_id = inc["id"]
    plan = inc["plans"][-1]
    act = plan["actions"][0]
    assert client.post(f"/incidents/{inc_id}/approvals", json={"decision": "approve", "plan_id": plan["id"], "reason": "ok"}, headers=SRE_HEADERS).status_code == 200
    assert client.post(f"/incidents/{inc_id}/actions", json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": act["idempotency_key"]}, headers=SRE_HEADERS).status_code in (200, 201, 202)
    done = client.get(f"/incidents/{inc_id}").json()
    assert done["status"] == "VERIFYING"

    # Same fix requested again (e.g. "Refresh Plan"): the executed plan is returned, no new approval.
    again = client.post(
        f"/incidents/{inc_id}/plans",
        json={"actions": [{k: act[k] for k in ("ladder_level", "action", "target", "idempotency_key", "parameters")}]},
        headers=SRE_HEADERS,
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == plan["id"]
    after = client.get(f"/incidents/{inc_id}").json()
    assert after["status"] == "VERIFYING"
    assert len(after["plans"]) == len(done["plans"])


def test_timeout_never_escalates_an_approved_plan_and_approval_clears_escalation(tmp_path: Path) -> None:
    from app.api.worker import OutboxWorker

    client, container = _make_client(tmp_path)
    worker = OutboxWorker(container, approval_timeout_minutes=0)

    approved = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    plan_id = approved["plans"][-1]["id"]
    assert client.post(f"/incidents/{approved['id']}/approvals", json={"decision": "approve", "plan_id": plan_id, "reason": "ok"}, headers=SRE_HEADERS).status_code == 200
    # Approving twice records one decision, not two.
    assert client.post(f"/incidents/{approved['id']}/approvals", json={"decision": "approve", "plan_id": plan_id, "reason": "ok"}, headers=SRE_HEADERS).status_code == 200
    events = client.get(f"/incidents/{approved['id']}").json()["audit_events"]
    assert sum(e["event_type"] == "approval_granted" for e in events) == 1

    escalated = worker.check_approval_timeouts()
    assert approved["id"] not in escalated, "an approved plan is not waiting on anyone"

    waiting = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    assert waiting["id"] != approved["id"]
    assert waiting["id"] in worker.check_approval_timeouts()
    inc = client.get(f"/incidents/{waiting['id']}").json()
    assert inc["status"] == "ESCALATED"
    # A human approving the escalated plan takes it out of "escalated": ready to execute.
    pid = inc["plans"][-1]["id"]
    assert client.post(f"/incidents/{waiting['id']}/approvals", json={"decision": "approve", "plan_id": pid, "reason": "ok"}, headers=SRE_HEADERS).status_code == 200
    assert client.get(f"/incidents/{waiting['id']}").json()["status"] == "AWAITING_APPROVAL"


def test_replay_is_refused_when_a_later_change_undid_the_fix(tmp_path: Path) -> None:
    """A fix that landed once but was undone by a newer commit must not be reported as done again."""
    client, container = _make_client(tmp_path)
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS).json()["incident"]
    plan = inc["plans"][-1]
    act = plan["actions"][0]
    body = {"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": act["idempotency_key"]}
    assert client.post(f"/incidents/{inc['id']}/approvals", json={"decision": "approve", "plan_id": plan["id"], "reason": "ok"}, headers=SRE_HEADERS).status_code == 200
    assert client.post(f"/incidents/{inc['id']}/actions", json=body, headers=SRE_HEADERS).status_code in (200, 201, 202)

    container.remediation.still_applied = lambda action: True
    assert client.post(f"/incidents/{inc['id']}/actions", json=body, headers=SRE_HEADERS).json().get("replayed") is True

    container.remediation.still_applied = lambda action: False
    refused = client.post(f"/incidents/{inc['id']}/actions", json=body, headers=SRE_HEADERS)
    assert refused.status_code == 409, refused.text
    assert "undid" in refused.text and "diagnosis" in refused.text.lower()
