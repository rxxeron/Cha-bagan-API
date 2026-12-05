"""The AI chooses among real fixes, and a live canary release is fixed without a rollback.

Covers: list-item YAML patches, multi-field GitOps PRs, live canary diagnosis tied to the
Git commit that promoted it, and the ladder options the AI picks from.
"""

from __future__ import annotations

import pytest

from app.adapters.github_gitops import patch_yaml_field
from app.core.attribution import AttributionEngine
from app.core.models import (
    AgentConfig,
    ChangeRecord,
    CounterSeries,
    Incident,
    RecoveryLadderLevel,
    SloEvaluation,
)
from app.core.safety import propose_ladder_actions, propose_ladder_options
from app.tests.test_gitops_adapter import FakeGitHub, _action, _adapter

MESH = """---
apiVersion: networking.istio.io/v1beta1
kind: VirtualService
metadata:
  name: routing
  labels:
    canary-build: v2-rc1
spec:
  http:
    - route:
        - destination:
            host: stable.ns.svc
            port: { number: 1 }
          weight: 60
        - destination:
            host: canary.ns.svc
            port: { number: 2 }
          weight: 40
"""


def test_patch_reaches_list_items_and_labels() -> None:
    out, old = patch_yaml_field(MESH, "VirtualService", "routing", "http[0].route[1].weight", "0")
    assert old == "40" and "weight: 0" in out and "weight: 60" in out
    out, old = patch_yaml_field(out, "VirtualService", "routing", "http[0].route[0].weight", "100")
    assert old == "60" and "weight: 100" in out
    out, old = patch_yaml_field(out, "VirtualService", "routing", "metadata.labels.canary-build", "v1")
    assert old == "v2-rc1" and "canary-build: v1" in out


def _svc_counter(dest: str, code: str, start: float, end: float, flags: str = "-", reporter: str = "destination") -> CounterSeries:
    return CounterSeries(
        name="istio_requests_total",
        labels={"destination_service": dest, "response_code": code, "response_flags": flags, "reporter": reporter},
        values=(start, end),
    )


def _slo(service: str) -> SloEvaluation:
    return SloEvaluation(
        service=service, objective=0.999, window_days=30, budgeting_method="occurrences",
        raw_total=1000, raw_errors=300, raw_error_rate=0.3, user_visible_total=1000, user_visible_errors=300,
        user_visible_error_rate=0.3, sli=0.7, burn_rate=300.0, error_budget_total_fraction=1.0,
        error_budget_consumed_fraction=0.5, error_budget_remaining_fraction=0.5, paging=True,
    )


def _promotion(sha: str = "abc1234") -> list:
    common = dict(source="git", timestamp="2026-12-05T03:00:00Z", object_kind="VirtualService", object_name="routing", commit_sha=sha)
    return [
        ChangeRecord(id=f"{sha}:w1", field="http[0].route[1].weight", previous_value="5", current_value="40", **common),
        ChangeRecord(id=f"{sha}:w0", field="http[0].route[0].weight", previous_value="95", current_value="60", **common),
        ChangeRecord(id=f"{sha}:b", field="metadata.labels.canary-build", previous_value="v1", current_value="v2-rc1", **common),
    ]


def test_live_canary_errors_are_tied_to_the_commit_that_promoted_it() -> None:
    counters = [
        _svc_counter("svc-canary", "503", 0, 300),
        _svc_counter("svc", "503", 0, 310),
        _svc_counter("svc-stable", "200", 0, 900),
    ]
    attr = AttributionEngine().attribute(
        service="svc", metrics=[], counters=counters, logs=[], spans=[], changes=_promotion(), slo_eval=_slo("svc"),
    )
    assert attr.mechanism == "canary_failure"
    assert (attr.object_kind, attr.object_name, attr.field) == ("VirtualService", "routing", "http[0].route[1].weight")
    assert attr.change_event == "abc1234" and attr.current_value == "40"
    assert {c.field for c in attr.candidates} == {c.field for c in _promotion()}

    options = propose_ladder_options(Incident(id="INC-T", title="t", service="svc"), attr, None, AgentConfig())
    levels = [o.ladder_level for o in options]
    assert levels == [RecoveryLadderLevel.CIRCUIT_BREAK, RecoveryLadderLevel.ROLL_BACK, RecoveryLadderLevel.ESCALATE]
    shift, revert = options[0], options[1]
    assert shift.parameters["to_value"] == "0"
    assert shift.parameters["patches"] == [{"field": "http[0].route[0].weight", "to_value": "100"}]
    assert revert.parameters["to_value"] == "5"
    assert {p["field"]: p["to_value"] for p in revert.parameters["patches"]} == {
        "http[0].route[0].weight": "95",
        "metadata.labels.canary-build": "v1",
    }
    assert all(o.parameters.get("option_summary") for o in options)


def test_pool_overflow_still_diagnosed_as_pool_not_canary() -> None:
    counters = [
        _svc_counter("svc-db", "503", 0, 400, flags="UO", reporter="source"),
        _svc_counter("svc", "503", 0, 400),
        _svc_counter("svc-canary", "200", 0, 50),
    ]
    attr = AttributionEngine().attribute(
        service="svc", metrics=[], counters=counters, logs=[], spans=[], changes=[], slo_eval=_slo("svc"),
    )
    assert attr.mechanism != "canary_failure"


def test_config_faults_offer_revert_or_escalate_and_plan_keeps_one() -> None:
    from app.core.models import Attribution

    attr = Attribution(
        object_kind="DestinationRule", object_name="db", field="trafficPolicy.connectionPool.tcp.maxConnections",
        previous_value="200", current_value="2", change_event="abc1234", mechanism="mesh_connection_pool_overflow",
    )
    inc = Incident(id="INC-P", title="t", service="svc")
    options = propose_ladder_options(inc, attr, None, AgentConfig())
    assert [o.ladder_level for o in options] == [RecoveryLadderLevel.ROLL_BACK, RecoveryLadderLevel.ESCALATE]
    # The single-plan path is unchanged.
    assert [a.ladder_level for a in propose_ladder_actions(inc, attr, None, AgentConfig())] == [RecoveryLadderLevel.ROLL_BACK]


def test_one_pr_changes_every_field_of_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    fake = FakeGitHub()
    adapter = _adapter(fake)
    action = _action()
    action.parameters["patches"] = [{"field": "trafficPolicy.connectionPool.http.http1MaxPendingRequests", "to_value": "1024"}]
    result = adapter.execute_action(action, context={"incident_id": "INC-M"})
    assert result.succeeded, result.message
    committed = next(iter(fake.committed.values()))
    assert "maxConnections: 200" in committed and "http1MaxPendingRequests: 1024" in committed
    write = next(e for e in adapter.progress_for("INC-M") if e["step"] == "write")
    assert "+1 more field" in write["detail"]
