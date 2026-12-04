"""Hexagonal Architecture Ports (Driving & Driven) for CHA-BAGAN OPS AI.

ARCHITECTURAL RULE (Section 19):
Pure Python stdlib ONLY. Adapters in `app/adapters/` implement these ports,
and the API / UI layers call the driving `IncidentCommandPort`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional, Protocol, Sequence, runtime_checkable

from app.core.models import (
    AuditEvent,
    AutonomyLevel,
    ChangeRecord,
    CounterSeries,
    Incident,
    LogLine,
    MetricSeries,
    ReasoningResponse,
    RecoveryAction,
    RecoveryPlan,
    RemediationResult,
    RequestObservation,
    ServiceInfo,
    Severity,
    SloConfig,
    TraceSpan,
    VerificationResult,
)


# ---------------------------------------------------------------------------
# Driven Ports (9) — implemented by `app/adapters/`
# ---------------------------------------------------------------------------


@runtime_checkable
class MetricsQueryPort(Protocol):
    """Port 1: Query request observations, metric series, and cumulative counters."""

    def get_request_observations(
        self,
        service: str,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
    ) -> List[RequestObservation]:
        ...

    def get_metric_series(
        self,
        service: Optional[str] = None,
        name: Optional[str] = None,
    ) -> List[MetricSeries]:
        ...

    def get_counter_series(
        self,
        name: Optional[str] = None,
    ) -> List[CounterSeries]:
        ...

    def get_services(self) -> List[ServiceInfo]:
        ...

    def get_context(self) -> Dict[str, Any]:
        ...


@runtime_checkable
class LogQueryPort(Protocol):
    """Port 2: Query structured/unstructured proxy & application logs."""

    def query_logs(
        self,
        service: Optional[str] = None,
        trace_id: Optional[str] = None,
        level: Optional[str] = None,
    ) -> List[LogLine]:
        ...


@runtime_checkable
class TraceQueryPort(Protocol):
    """Port 3: Query distributed trace spans."""

    def query_spans(
        self,
        trace_id: Optional[str] = None,
        service: Optional[str] = None,
    ) -> List[TraceSpan]:
        ...


@runtime_checkable
class ChangeEventPort(Protocol):
    """Port 4: Query configuration revisions and change events from all 4 sources."""

    def list_changes(
        self,
        sources: Optional[Sequence[str]] = None,
        path: Optional[str] = None,
        object_name: Optional[str] = None,
    ) -> List[ChangeRecord]:
        ...

    def get_revision(self, revision_id: str) -> Optional[ChangeRecord]:
        ...


@runtime_checkable
class RemediationPort(Protocol):
    """Port 5: Execute or simulate remediation actions and compensations."""

    def execute_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        ...

    def compensate_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        ...


@runtime_checkable
class ReasoningPort(Protocol):
    """Port 6: AI / rules / fault reasoning adapter for attribution and planning."""

    @property
    def adapter_name(self) -> str:
        ...

    def propose_attribution(
        self,
        incident: Incident,
        evidence_bundle: Dict[str, Any],
    ) -> ReasoningResponse:
        ...

    def propose_plan(
        self,
        incident: Incident,
        evidence_bundle: Dict[str, Any],
    ) -> ReasoningResponse:
        ...


@runtime_checkable
class NotificationPort(Protocol):
    """Port 7: Emit pages, escalations, and approval requests."""

    def notify(
        self,
        channel: str,
        title: str,
        message: str,
        severity: Optional[Severity] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        ...


@runtime_checkable
class AuditStorePort(Protocol):
    """Port 8: Persist incidents, audit history, SLO error-budget state, and idempotency records."""

    def save_incident(self, incident: Incident) -> None:
        ...

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        ...

    def list_incidents(
        self,
        severity: Optional[Severity] = None,
        status: Optional[str] = None,
        service: Optional[str] = None,
    ) -> List[Incident]:
        ...

    def append_audit_event(self, event: AuditEvent) -> None:
        ...

    def get_history(self, entity_id: str) -> List[AuditEvent]:
        ...

    def save_error_budget_state(self, service: str, state: Dict[str, Any]) -> None:
        ...

    def get_error_budget_state(self, service: str) -> Optional[Dict[str, Any]]:
        ...

    def count_actions_since(self, since_iso: str) -> int:
        ...


@runtime_checkable
class ClockPort(Protocol):
    """Port 9: Deterministic or wall-clock time source (UTC ISO-8601)."""

    def now(self) -> datetime:
        ...

    def now_iso(self) -> str:
        ...


# ---------------------------------------------------------------------------
# Driving Port — called by `app/api/` and CLI/UI
# ---------------------------------------------------------------------------


class IncidentCommandPort(ABC):
    """Driving port exposing all domain operations on incidents."""

    @abstractmethod
    def detect_and_process(
        self,
        service: str,
        slo_config: SloConfig,
        scenario: Optional[str] = None,
        actor: str = "auto-agent",
    ) -> Incident:
        ...

    @abstractmethod
    def confirm_or_decline_attribution(
        self,
        incident_id: str,
        actor: str,
        confirm: bool = True,
        object_kind: Optional[str] = None,
        object_name: Optional[str] = None,
        field: Optional[str] = None,
        previous_value: Optional[str] = None,
        current_value: Optional[str] = None,
        change_event: Optional[str] = None,
        ruled_out: Optional[List[str]] = None,
        reason: str = "",
    ) -> Incident:
        ...

    @abstractmethod
    def update_incident(
        self,
        incident_id: str,
        actor: str,
        severity: Optional[Severity] = None,
        reason: str = "",
        move_to_review: bool = False,
        autonomy_level: Optional[AutonomyLevel] = None,
    ) -> Incident:
        ...

    @abstractmethod
    def create_plan(
        self,
        incident_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        rationale: str = "",
    ) -> RecoveryPlan:
        ...

    @abstractmethod
    def edit_plan(
        self,
        incident_id: str,
        plan_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        edit_reason: str = "",
    ) -> RecoveryPlan:
        ...

    @abstractmethod
    def record_approval(
        self,
        incident_id: str,
        actor: str,
        decision: str,  # "approve" | "reject" | "escalate"
        plan_id: Optional[str] = None,
        action_id: Optional[str] = None,
        reason: str = "",
        role: str = "operator",
    ) -> Incident:
        ...

    @abstractmethod
    def execute_action(
        self,
        incident_id: str,
        plan_id: str,
        action_id: str,
        actor: str,
        idempotency_key: str,
        role: str = "operator",
        dry_run: bool = False,
    ) -> RemediationResult:
        ...

    @abstractmethod
    def record_verification(
        self,
        incident_id: str,
        actor: str,
        cause_removed: bool,
        symptom_resolved: bool,
        post_error_rate: Optional[float] = None,
        post_burn_rate: Optional[float] = None,
        notes: str = "",
    ) -> VerificationResult:
        ...

    @abstractmethod
    def close_incident(
        self,
        incident_id: str,
        actor: str,
        summary: str = "",
        is_human: bool = True,
    ) -> Incident:
        ...
