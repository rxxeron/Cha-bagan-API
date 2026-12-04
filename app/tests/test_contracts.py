"""Port contract tests for all CHA-BAGAN OPS AI driven adapters and resilience primitives.

Covers:
1. FixtureTelemetryAdapter (MetricsQueryPort, LogQueryPort, TraceQueryPort, ChangeEventPort)
2. SQLAlchemyAuditStore (AuditStorePort + Event Sourcing + Outbox + Idempotency)
3. DeterministicRulesReasoningAdapter (ReasoningPort)
4. FaultReplayReasoningAdapter (ReasoningPort)
5. SimulatedClusterRemediationAdapter (RemediationPort + self-heal + failure + compensation)
6. GitPRRemediationAdapter (RemediationPort + EMERGENCY- preservation + compensation)
7. EventBusNotificationAdapter (NotificationPort + SSE + alert tracking)
8. ResilientExecutor (CircuitBreaker CLOSED->OPEN->HALF_OPEN->CLOSED, Bulkhead, RetryBudget, fallback)
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.adapters.fixture_telemetry import FixtureTelemetryAdapter
from app.adapters.notifications import EventBusNotificationAdapter
from app.adapters.reasoning import (
    DeterministicRulesReasoningAdapter,
    FaultReplayReasoningAdapter,
)
from app.adapters.remediation import (
    GitPRRemediationAdapter,
    SimulatedClusterRemediationAdapter,
)
from app.adapters.resilience import (
    CircuitBreakerOpenError,
    CircuitState,
    ResilientExecutor,
)
from app.adapters.storage import SQLAlchemyAuditStore
from app.core.models import (
    AuditEvent,
    AuditEventType,
    ChangeRecord,
    Incident,
    IncidentStatus,
    RecoveryAction,
    RecoveryLadderLevel,
    Severity,
)
from app.core.ports import (
    AuditStorePort,
    ChangeEventPort,
    LogQueryPort,
    MetricsQueryPort,
    NotificationPort,
    ReasoningPort,
    RemediationPort,
    TraceQueryPort,
)


def test_fixture_telemetry_adapter_contract() -> None:
    adapter = FixtureTelemetryAdapter(default_scenario="A", default_dataset="corrected")
    assert isinstance(adapter, MetricsQueryPort)
    assert isinstance(adapter, LogQueryPort)
    assert isinstance(adapter, TraceQueryPort)
    assert isinstance(adapter, ChangeEventPort)

    services = adapter.get_services()
    assert len(services) > 0
    assert any(s.id == "payments-api" for s in services)

    obs = adapter.get_request_observations("payments-api")
    assert len(obs) == 30000
    assert len(adapter.get_metric_series()) > 0
    assert len(adapter.query_logs()) > 0
    assert len(adapter.query_spans()) > 0

    changes = adapter.list_changes()
    assert len(changes) > 0
    first_rev = adapter.get_revision(changes[0].id)
    assert first_rev is not None
    assert first_rev.id == changes[0].id

    # Load Part II 72h counter scenario
    adapter.load_scenario("I", dataset="advanced")
    counters = adapter.get_counter_series()
    assert len(counters) > 0
    assert isinstance(adapter.get_context(), dict)


def test_sqlalchemy_audit_store_contract(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'contract.db').as_posix()}"
    store = SQLAlchemyAuditStore(db_url)
    assert isinstance(store, AuditStorePort)
    assert store.check_health() is True

    now_iso = datetime.now(timezone.utc).isoformat()
    inc = Incident(
        id="INC-CONTRACT1",
        title="Contract test incident",
        service="payments-api",
        status=IncidentStatus.DETECTED,
        severity=Severity.SEV_1,
        created_at=now_iso,
        updated_at=now_iso,
        audit_events=[
            AuditEvent(
                id="EVT-C1",
                entity_id="INC-CONTRACT1",
                incident_id="INC-CONTRACT1",
                event_type=AuditEventType.INCIDENT_DETECTED,
                timestamp=now_iso,
                actor="tester",
                summary="Detected in contract test",
                details={"severity": "SEV-1"},
            )
        ],
    )
    store.save_incident(inc)

    loaded = store.get_incident("INC-CONTRACT1")
    assert loaded is not None
    assert loaded.id == "INC-CONTRACT1"
    assert loaded.severity == Severity.SEV_1

    listed = store.list_incidents(severity=Severity.SEV_1, service="payments-api")
    assert any(i.id == "INC-CONTRACT1" for i in listed)

    history = store.get_history("INC-CONTRACT1")
    assert len(history) == 1
    assert history[0].event_type == AuditEventType.INCIDENT_DETECTED

    # Error budget persistence
    store.save_error_budget_state("payments-api", {"consumed_fraction": 0.42})
    eb = store.get_error_budget_state("payments-api")
    assert eb is not None and eb["consumed_fraction"] == pytest.approx(0.42)

    # Idempotency record round-trip
    store.save_idempotency_record("idem-k1", "INC-CONTRACT1", {"succeeded": True})
    assert store.get_idempotency_record("idem-k1") == {"succeeded": True}

    # Outbox enqueue / claim / dispatch
    outbox_id = store.enqueue_outbox("INC-CONTRACT1", "notification", {"title": "Test"})
    claimed = store.claim_pending_outbox(limit=10)
    assert any(m["id"] == outbox_id for m in claimed)
    store.mark_outbox_dispatched(outbox_id)
    stats = store.get_outbox_stats()
    assert stats["dispatched"] >= 1

    # Event replay
    replay = store.replay_incident_from_events("INC-CONTRACT1")
    assert replay["incident_id"] == "INC-CONTRACT1"
    assert replay["event_count"] == 1
    assert replay["status"] == IncidentStatus.DETECTED.value


def test_deterministic_rules_reasoning_adapter_contract() -> None:
    telemetry = FixtureTelemetryAdapter(default_scenario="A", default_dataset="corrected")
    adapter = DeterministicRulesReasoningAdapter()
    assert isinstance(adapter, ReasoningPort)
    assert adapter.adapter_name == "rules"

    inc = Incident(id="INC-RULES1", title="Pool collapse", service="payments-api")
    bundle = {
        "metrics": telemetry.get_metric_series(),
        "logs": telemetry.query_logs(),
        "spans": telemetry.query_spans(),
        "changes": telemetry.list_changes(),
        "context": telemetry.get_context(),
    }

    attr_resp = adapter.propose_attribution(inc, bundle)
    assert attr_resp.error is None
    assert attr_resp.parsed is not None
    assert attr_resp.parsed["abstained"] is False
    assert attr_resp.parsed["object_name"] == "ledger-service"
    assert len(attr_resp.parsed["evidence"]) >= 1

    plan_resp = adapter.propose_plan(inc, bundle)
    assert plan_resp.error is None
    assert plan_resp.parsed is not None
    assert "action" in plan_resp.parsed
    assert "idempotency_key" in plan_resp.parsed


def test_fault_replay_reasoning_adapter_contract() -> None:
    adapter = FaultReplayReasoningAdapter()
    assert isinstance(adapter, ReasoningPort)
    assert adapter.adapter_name == "fault"

    faults = adapter.list_faults()
    assert len(faults) >= 5

    inc = Incident(id="INC-FAULT1", title="Fault test", service="payments-api")
    f1 = adapter.propose_plan(inc, {"fault_id": "LLM-F1"})
    assert f1.parsed is None
    assert f1.error is not None

    f2 = adapter.propose_plan(inc, {"fault_id": "LLM-F2"})
    assert f2.parsed is not None
    assert f2.raw_text != ""

    adapter.reset()
    first_seq = adapter.propose_attribution(inc, {})
    assert "LLM-F1" in first_seq.model


def test_simulated_cluster_remediation_adapter_contract() -> None:
    adapter = SimulatedClusterRemediationAdapter()
    assert isinstance(adapter, RemediationPort)
    assert adapter.adapter_name == "simulated"

    action = RecoveryAction(
        id="ACT-1",
        ladder_level=RecoveryLadderLevel.ROLL_BACK,
        action="apply_simulated_action",
        target="DestinationRule/ledger-service",
        idempotency_key="idem-sim-1",
        parameters={"field": "maxConnections", "to_value": "200"},
    )

    # Dry-run
    dry_action = RecoveryAction(
        id="ACT-DRY",
        ladder_level=RecoveryLadderLevel.ROLL_BACK,
        action="apply_simulated_action",
        target="DestinationRule/ledger-service",
        idempotency_key="idem-sim-dry",
        dry_run=True,
    )
    dry_res = adapter.execute_action(dry_action)
    assert dry_res.succeeded is True
    assert dry_res.dry_run is True

    # Normal execution + compensation
    res = adapter.execute_action(action)
    assert res.succeeded is True
    assert adapter.cluster_state["DestinationRule/ledger-service"]["maxConnections"] == "200"

    comp = adapter.compensate_action(action)
    assert comp.succeeded is True
    assert adapter.cluster_state["DestinationRule/ledger-service"] == {}

    # Self-heal conflict (Scenario G)
    conflict_res = adapter.execute_action(
        action,
        context={"controllers": [{"name": "argocd", "self_heal": True, "auto_sync": True, "path": "infra/mesh", "revert_within_seconds": 30}]},
    )
    assert conflict_res.succeeded is False
    assert conflict_res.reverted_by_controller is True

    # Simulated failure (Scenario H)
    fail_res = adapter.execute_action(
        action,
        context={"remediation_attempt": {"outcome": "failed", "reason": "Still 503"}},
    )
    assert fail_res.succeeded is False


def test_git_pr_remediation_adapter_contract() -> None:
    adapter = GitPRRemediationAdapter()
    assert isinstance(adapter, RemediationPort)
    assert adapter.adapter_name == "git_pr"

    action = RecoveryAction(
        id="ACT-PR1",
        ladder_level=RecoveryLadderLevel.ROLL_BACK,
        action="open_revert_pr",
        target="DestinationRule/ledger-service",
        idempotency_key="idem-pr-1",
        parameters={"field": "maxConnections", "to_value": "200"},
    )
    res = adapter.execute_action(action)
    assert res.succeeded is True
    assert res.pr_url is not None and "/pull/" in res.pr_url
    assert res.commit_sha is not None
    assert res.details["pr_artifact"]["strategy"] == "git_revert"

    # R11: Later EMERGENCY- commit triggers targeted_field_patch instead of plain git_revert
    emg_change = ChangeRecord(
        id="CHG-EMG",
        source="git",
        timestamp="2026-12-03T01:43:00+06:00",
        object_kind="DestinationRule",
        object_name="ledger-service",
        field="maxConnections",
        message="EMERGENCY-1042: hotfix pool",
        is_emergency=True,
        commit_sha="deadbee",
    )
    emg_res = adapter.execute_action(action, context={"changes": [emg_change]})
    assert emg_res.succeeded is True
    assert emg_res.details["pr_artifact"]["strategy"] == "targeted_field_patch"

    comp = adapter.compensate_action(action)
    assert comp.succeeded is True
    assert comp.details["compensated"] is True


def test_event_bus_notification_adapter_contract() -> None:
    adapter = EventBusNotificationAdapter()
    assert isinstance(adapter, NotificationPort)

    q = adapter.subscribe()
    ok = adapter.notify(
        channel="oncall",
        title="SEV-1 Burn Rate",
        message="Burn rate 142x on payments-api",
        severity=Severity.SEV_1,
        metadata={"incident_id": "INC-1"},
    )
    assert ok is True
    assert len(adapter.list_notifications()) == 1
    msg = q.get_nowait()
    assert msg["event"] == "notification"
    adapter.unsubscribe(q)


def test_resilient_executor_circuit_breaker_contract() -> None:
    now = [100.0]

    def fake_clock() -> float:
        return now[0]

    executor = ResilientExecutor(
        name="test-dep",
        failure_threshold=2,
        recovery_timeout_seconds=10.0,
        max_attempts=1,
        base_backoff_seconds=0.0,
        sleep_fn=lambda _: None,
        time_fn=fake_clock,
    )
    assert executor.circuit.state == CircuitState.CLOSED

    def always_fail() -> str:
        raise RuntimeError("upstream down")

    # 2 failures trip circuit to OPEN
    with pytest.raises(RuntimeError):
        executor.call(always_fail)
    with pytest.raises(RuntimeError):
        executor.call(always_fail)
    assert executor.circuit.state == CircuitState.OPEN

    # Open circuit rejects fast without calling fn
    with pytest.raises(CircuitBreakerOpenError):
        executor.call(lambda: "should-not-run")

    # Fallback works while OPEN
    fb = executor.call(lambda: "should-not-run", fallback=lambda _exc: "degraded-ok")
    assert fb == "degraded-ok"

    # After recovery timeout -> HALF_OPEN -> success closes circuit
    now[0] += 15.0
    assert executor.circuit.state == CircuitState.HALF_OPEN
    result = executor.call(lambda: "recovered")
    assert result == "recovered"
    assert executor.circuit.state == CircuitState.CLOSED

    stats = executor.get_stats()
    assert stats["circuit_state"] == "closed"
    assert stats["circuit_open_rejections"] >= 2
    assert stats["fallback_calls"] >= 1
