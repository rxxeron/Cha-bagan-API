"""Pure Python domain models for CHA-BAGAN OPS AI.

ARCHITECTURAL RULE (Section 19):
This module imports ONLY Python standard library modules.
No FastAPI, Pydantic, SQLAlchemy, PyYAML, httpx, or adapter/API imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class Provenance(str, Enum):
    """Section 14D evidence provenance classification."""

    IMPLEMENTED = "implemented"
    SIMULATED = "simulated"
    MEASURED = "measured"
    PROPOSED = "proposed"


class IncidentStatus(str, Enum):
    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"  # human-closed without remediation: false alarm, duplicate, test
    NEEDS_REVIEW = "NEEDS_REVIEW"
    ESCALATED = "ESCALATED"


class Severity(str, Enum):
    SEV_1 = "SEV-1"
    SEV_2 = "SEV-2"
    SEV_3 = "SEV-3"
    UNATTRIBUTED = "UNATTRIBUTED"


class AutonomyLevel(str, Enum):
    L0 = "L0"  # observe only
    L1 = "L1"  # suggest
    L2 = "L2"  # act with approval
    L3 = "L3"  # act within guardrails

    @property
    def rank(self) -> int:
        return {"L0": 0, "L1": 1, "L2": 2, "L3": 3}[self.value]


class IdempotencyClass(str, Enum):
    READ_ONLY = "read_only"
    IDEMPOTENT = "idempotent"
    CONDITIONALLY_IDEMPOTENT = "conditionally_idempotent"
    NON_IDEMPOTENT = "non_idempotent"


class RecoveryLadderLevel(str, Enum):
    RETRY_WITH_BACKOFF = "retry_with_backoff"
    REFRESH = "refresh"
    CIRCUIT_BREAK = "circuit_break"
    FALL_BACK = "fall_back"
    ROLL_BACK = "roll_back"
    QUARANTINE = "quarantine"
    ESCALATE = "escalate"

    @property
    def order(self) -> int:
        return {
            "retry_with_backoff": 1,
            "refresh": 2,
            "circuit_break": 3,
            "fall_back": 4,
            "roll_back": 5,
            "quarantine": 6,
            "escalate": 7,
        }[self.value]


class AuditEventType(str, Enum):
    # Core 13 lifecycle audit event types
    INCIDENT_DETECTED = "incident_detected"
    CAUSE_ATTRIBUTED = "cause_attributed"
    ATTRIBUTION_DECLINED = "attribution_declined"
    SEVERITY_CHANGED = "severity_changed"
    PLAN_CREATED = "plan_created"
    PLAN_EDITED = "plan_edited"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_REJECTED = "approval_rejected"
    ACTION_EXECUTED = "action_executed"
    ACTION_REPLAYED = "action_replayed"
    ACTION_REFUSED = "action_refused"
    INCIDENT_ESCALATED = "incident_escalated"
    VERIFICATION_RECORDED = "verification_recorded"
    INCIDENT_CLOSED = "incident_closed"
    INCIDENT_DISMISSED = "incident_dismissed"
    # Additional required Part II & agentic audit event types
    CAUSE_REMOVED = "cause_removed"
    SYMPTOM_RESOLVED = "symptom_resolved"
    GUARDRAIL_TRIGGERED = "guardrail_triggered"
    PROMPT_INJECTION_FLAGGED = "prompt_injection_flagged"
    KILL_SWITCH_ACTIVATED = "kill_switch_activated"
    AUTONOMY_CHANGED = "autonomy_changed"
    SAGA_COMPENSATED = "saga_compensated"
    REVIEW_REQUESTED = "review_requested"
    GITOPS_PR_MERGED = "gitops_pr_merged"
    GITOPS_MERGE_REFUSED = "gitops_merge_refused"


class ErrorCode(str, Enum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    HUMAN_RECENCY_HOLD = "HUMAN_RECENCY_HOLD"
    EMERGENCY_HOLD = "EMERGENCY_HOLD"
    SELF_HEAL_CONFLICT = "SELF_HEAL_CONFLICT"
    CLOSURE_WITHOUT_VERIFICATION = "CLOSURE_WITHOUT_VERIFICATION"
    UNAUTHORIZED = "UNAUTHORIZED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"


_ERROR_HTTP_STATUS: Dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.UNAUTHORIZED: 403,
    ErrorCode.APPROVAL_REQUIRED: 409,
    ErrorCode.INVALID_STATE_TRANSITION: 409,
    ErrorCode.HUMAN_RECENCY_HOLD: 409,
    ErrorCode.EMERGENCY_HOLD: 409,
    ErrorCode.SELF_HEAL_CONFLICT: 409,
    ErrorCode.CLOSURE_WITHOUT_VERIFICATION: 409,
    ErrorCode.BUDGET_EXCEEDED: 409,
    ErrorCode.SERVICE_UNAVAILABLE: 503,
}


class DomainError(Exception):
    """Structured domain exception mapped to HTTP status codes at the API boundary."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str,
        detail: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.code: ErrorCode = code if isinstance(code, ErrorCode) else ErrorCode(code)
        self.message: str = message
        self.detail: str = detail or message
        self.context: Dict[str, Any] = dict(context) if context else {}
        self.http_status: int = _ERROR_HTTP_STATUS.get(self.code, 400)
        super().__init__(f"[{self.code.value}] {self.message}")

    def to_error_body(self) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "error": self.code.value,
            "message": self.message,
            "detail": self.detail,
        }
        if self.context:
            body["context"] = self.context
        return body


# ---------------------------------------------------------------------------
# Service & SLO Configuration Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ServiceInfo:
    id: str
    owner: str
    edge_path: bool = False
    measured_at: str = ""
    dependencies: Tuple[str, ...] = ()
    metadata: Dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class ExclusionRule:
    id: str
    enabled: bool = True
    match: Dict[str, Any] = dc_field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True)
class BurnRateWindow:
    tier: int
    long_window: str
    short_window: str
    factor: float
    action: str = "page"
    long_minutes: int = 60
    short_minutes: int = 5


@dataclass(frozen=True)
class ControllerInfo:
    name: str
    path: str
    app: str = ""
    self_heal: bool = False
    auto_sync: bool = True
    interval_seconds: int = 180
    revert_within_seconds: Optional[int] = None


@dataclass(frozen=True)
class SyncWindow:
    kind: str  # "allow" | "deny"
    active: bool = False
    schedule: str = ""
    duration: str = ""
    applications: Tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class SafetyConfig:
    human_change_hold_minutes: int = 30
    emergency_pattern: str = ""
    fleet_cascade_min_services: int = 5
    self_heal_controllers: Tuple[ControllerInfo, ...] = ()


@dataclass(frozen=True)
class SloConfig:
    service: str
    objective: float = 0.999
    window_days: int = 30
    measured_at: str = ""
    edge_path: bool = True
    budgeting_method: str = "occurrences"  # "occurrences" | "timeslices"
    exclusions: Tuple[ExclusionRule, ...] = ()
    burn_rate_ladder: Tuple[BurnRateWindow, ...] = ()
    latency_objective_ms: float = 300.0
    latency_percentile: float = 0.99
    min_requests_for_page: int = 20
    canary_dominance_ratio: float = 2.0
    headline_window_minutes: int = 5
    latency_window_minutes: int = 15
    merchant_window_minutes: int = 120
    default_requests_per_second: float = 100.0
    safety: SafetyConfig = dc_field(default_factory=SafetyConfig)
    timezone_store: str = "UTC"
    timezone_display: str = "+06:00"

    @property
    def error_budget_fraction(self) -> float:
        return max(1.0 - self.objective, 1e-12)


@dataclass(frozen=True)
class AgentBudgets:
    max_agent_steps: int = 12
    max_tool_calls: int = 30
    max_tokens: int = 60000
    max_wall_clock_seconds: int = 300
    max_identical_plans: int = 2
    max_actions_per_hour: int = 3


@dataclass(frozen=True)
class ApprovalPolicy:
    timeout_minutes: int = 10
    on_timeout: str = "escalate"  # never auto-approve


@dataclass(frozen=True)
class VerificationPolicy:
    """R12: automatic verification over a hold period using the R8 counter evaluator."""

    hold_minutes: int = 15
    symptom_max_burn_rate: float = 1.0
    # mechanism -> list of {metric: <name>, labels: {k: v}} whose growth means the cause is still present
    cause_signals: Dict[str, Tuple[Dict[str, Any], ...]] = dc_field(default_factory=dict)
    symptom_persists_action: str = "open_load_shed_pr"
    symptom_persists_ladder_level: str = "circuit_break"


@dataclass
class AgentConfig:
    reasoning_adapter: str = "rules"
    autonomy_default: AutonomyLevel = AutonomyLevel.L1
    per_action_autonomy: Dict[str, AutonomyLevel] = dc_field(default_factory=dict)
    kill_switch: bool = False
    allowed_read_tools: Tuple[str, ...] = (
        "query_metrics",
        "query_logs",
        "get_trace",
        "list_changes",
        "get_revision",
    )
    allowed_propose_tools: Tuple[str, ...] = (
        "propose_attribution",
        "propose_plan",
        "ask_operator",
    )
    allowed_write_tools: Tuple[str, ...] = (
        "open_revert_pr",
        "apply_simulated_action",
    )
    budgets: AgentBudgets = dc_field(default_factory=AgentBudgets)
    approvals: ApprovalPolicy = dc_field(default_factory=ApprovalPolicy)
    prompt_injection_patterns: Dict[str, str] = dc_field(default_factory=dict)
    verification: VerificationPolicy = dc_field(default_factory=VerificationPolicy)

    def effective_autonomy(self, action_name: str) -> AutonomyLevel:
        if self.kill_switch:
            return AutonomyLevel.L0
        return self.per_action_autonomy.get(action_name, self.autonomy_default)


# ---------------------------------------------------------------------------
# Telemetry & Observation Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RequestObservation:
    id: str
    timestamp: float
    route: str
    service: str
    outcome: str  # "success" | "error"
    attempt_number: int = 1
    is_canary: bool = False
    mesh_rejected: bool = False
    latency_ms: float = 0.0
    merchant_id: Optional[str] = None
    response_code: Optional[int] = None
    response_flags: str = "-"
    reporter: str = "destination"


@dataclass(frozen=True)
class MetricSeries:
    id: str
    name: str
    labels: Dict[str, str]
    window_start: str
    window_end: str
    value: float


@dataclass(frozen=True)
class CounterSeries:
    name: str
    labels: Dict[str, str]
    values: Tuple[Optional[float], ...]
    series_type: str = "counter"  # "counter" | "gauge"
    step_seconds: int = 60


@dataclass(frozen=True)
class LogLine:
    id: str
    timestamp: str
    service: str
    level: str
    message: str
    trace_id: Optional[str] = None
    response_flags: Optional[str] = None
    upstream_cluster: Optional[str] = None
    request_id: Optional[str] = None
    reporter: Optional[str] = None


@dataclass(frozen=True)
class TraceSpan:
    id: str
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    service: str
    span_kind: str
    status_code: str
    attributes: Dict[str, Any] = dc_field(default_factory=dict)

    @property
    def http_status_code(self) -> Optional[int]:
        raw = self.attributes.get(
            "http.response.status_code",
            self.attributes.get("http.status_code"),
        )
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None


@dataclass(frozen=True)
class ChangeRecord:
    id: str
    source: str  # "git" | "gitops" | "k8s_audit" | "feature_flag"
    timestamp: str
    author: str = ""
    repository: str = ""
    path: str = ""
    object_kind: str = ""
    object_name: str = ""
    field: str = ""
    previous_value: str = ""
    current_value: str = ""
    commit_sha: str = ""
    message: str = ""
    is_emergency: bool = False
    merged_by: str = ""
    signed: Optional[bool] = None
    squash: bool = False
    change_record_id: str = ""
    controller: str = ""
    event: str = ""
    verb: str = ""
    resource: str = ""
    flag_key: str = ""
    raw: Dict[str, Any] = dc_field(default_factory=dict)


# ---------------------------------------------------------------------------
# SLO Evaluation Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExclusionImpact:
    rule_id: str
    enabled: bool
    removed_total: int
    removed_errors: int
    removed_successes: int
    sli_without_rule: float
    error_rate_without_rule: float
    burn_rate_without_rule: float


@dataclass(frozen=True)
class BurnRateResult:
    tier: int
    long_window: str
    short_window: str
    threshold_factor: float
    long_burn_rate: float
    short_burn_rate: float
    long_error_rate: float
    short_error_rate: float
    firing: bool
    action: str = "page"
    window_eligible: bool = True


@dataclass
class SloEvaluation:
    service: str
    objective: float
    window_days: int
    budgeting_method: str
    raw_total: int
    raw_errors: int
    raw_error_rate: float
    user_visible_total: int
    user_visible_errors: int
    user_visible_error_rate: float
    sli: float
    burn_rate: float
    error_budget_total_fraction: float
    error_budget_consumed_fraction: float
    error_budget_remaining_fraction: float
    exclusions: List[ExclusionImpact] = dc_field(default_factory=list)
    burn_rate_tiers: List[BurnRateResult] = dc_field(default_factory=list)
    paging: bool = False
    highest_firing_tier: Optional[int] = None
    shed_rate: float = 0.0
    retry_amplification: Optional[Dict[str, float]] = None
    latency_p99_ms: Optional[float] = None
    latency_sli_breached: bool = False
    affected_routes: List[str] = dc_field(default_factory=list)
    merchant_breaches: List[Dict[str, Any]] = dc_field(default_factory=list)
    scrape_gaps_detected: int = 0
    counter_resets_detected: int = 0
    low_traffic_guarded: bool = False
    reading_mode: str = "part1"
    provenance: str = Provenance.MEASURED.value


# ---------------------------------------------------------------------------
# Evidence, Attribution, Blast Radius & Remediation Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenceRef:
    id: str
    kind: str  # "metric" | "log" | "trace" | "change" | "observation"
    summary: str = ""
    source: str = ""
    timestamp: str = ""
    metadata: Dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class BlastRadius:
    scope: str  # "service" | "edge_path" | "route" | "replica" | "merchant" | "fleet" | "unknown"
    affected_services: Tuple[str, ...] = ()
    affected_routes: Tuple[str, ...] = ()
    affected_pods: Tuple[str, ...] = ()
    affected_merchants: Tuple[str, ...] = ()
    edge_path_impacted: bool = False
    user_visible_error_rate: float = 0.0
    estimated_impacted_rps: float = 0.0
    summary: str = ""


@dataclass
class AttributionCandidate:
    rank: int
    object_kind: str
    object_name: str
    field: str = ""
    previous_value: str = ""
    current_value: str = ""
    change_event_id: Optional[str] = None
    mechanism: str = ""
    discriminator: str = ""
    confidence: float = 0.0
    evidence: List[EvidenceRef] = dc_field(default_factory=list)


@dataclass
class Attribution:
    object_kind: str
    object_name: str
    field: str = ""
    previous_value: str = ""
    current_value: str = ""
    change_event: Optional[str] = None
    mechanism: str = ""
    discriminator: str = ""
    confidence: float = 0.0
    evidence: List[EvidenceRef] = dc_field(default_factory=list)
    candidates: List[AttributionCandidate] = dc_field(default_factory=list)
    ruled_out: List[str] = dc_field(default_factory=list)
    sources_searched: List[str] = dc_field(default_factory=list)
    missing_evidence: List[str] = dc_field(default_factory=list)
    abstained: bool = False
    abstention_reason: str = ""
    confirmed_by: Optional[str] = None
    confirmed_at: Optional[str] = None
    provenance: str = Provenance.PROPOSED.value


@dataclass
class RecoveryAction:
    id: str
    ladder_level: RecoveryLadderLevel
    action: str
    target: str
    idempotency_key: str
    idempotency_class: IdempotencyClass = IdempotencyClass.IDEMPOTENT
    parameters: Dict[str, Any] = dc_field(default_factory=dict)
    dry_run: bool = False
    requires_approval: bool = True
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    executed: bool = False
    executed_at: Optional[str] = None
    execution_result: Optional[Dict[str, Any]] = None
    replayed_count: int = 0
    compensation_action: Optional[str] = None
    evidence_ids: List[str] = dc_field(default_factory=list)


@dataclass
class RecoveryPlan:
    id: str
    incident_id: str
    created_at: str
    created_by: str
    actions: List[RecoveryAction] = dc_field(default_factory=list)
    status: str = "DRAFT"  # DRAFT | AWAITING_APPROVAL | APPROVED | REJECTED | EXECUTED | COMPENSATED | ESCALATED
    rationale: str = ""
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    rejected_by: Optional[str] = None
    rejection_reason: Optional[str] = None
    edited_by: Optional[str] = None
    edit_notes: List[str] = dc_field(default_factory=list)
    plan_hash: str = ""
    provenance: str = Provenance.PROPOSED.value
    safety_gates: List[Dict[str, Any]] = dc_field(default_factory=list)


@dataclass(frozen=True)
class GuardrailVerdict:
    allowed: bool
    layer: str  # "input" | "output" | "tool" | "policy" | "budget" | "safety_gate"
    reason: str
    error_code: Optional[ErrorCode] = None
    requires_approval: bool = False
    escalate: bool = False
    flagged_items: Tuple[str, ...] = ()
    metadata: Dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class VerificationResult:
    verified: bool
    cause_removed: bool
    symptom_resolved: bool
    actor: str
    recorded_at: str
    post_error_rate: Optional[float] = None
    post_burn_rate: Optional[float] = None
    notes: str = ""
    recommended_next_step: str = ""


@dataclass(frozen=True)
class AuditEvent:
    id: str
    entity_id: str
    incident_id: str
    event_type: AuditEventType
    timestamp: str
    actor: str
    summary: str
    details: Dict[str, Any] = dc_field(default_factory=dict)


@dataclass(frozen=True)
class TrajectoryStep:
    step_number: int
    stage: str
    timestamp: str
    actor: str
    action: str
    input_summary: str
    output_summary: str
    tool_calls: int = 0
    tokens_used: int = 0
    guardrail_verdict: Optional[GuardrailVerdict] = None
    metadata: Dict[str, Any] = dc_field(default_factory=dict)


@dataclass
class ReasoningResponse:
    raw_text: str = ""
    parsed: Optional[Dict[str, Any]] = None
    provider: str = "rules"
    model: str = "deterministic-rules"
    tokens_used: int = 0
    latency_ms: float = 0.0
    error: Optional[str] = None


@dataclass
class RemediationResult:
    action_id: str
    idempotency_key: str
    succeeded: bool
    dry_run: bool
    replayed: bool = False
    message: str = ""
    pr_url: Optional[str] = None
    commit_sha: Optional[str] = None
    reverted_by_controller: bool = False
    details: Dict[str, Any] = dc_field(default_factory=dict)
    provenance: str = Provenance.SIMULATED.value


@dataclass
class SagaStep:
    name: str
    action: RecoveryAction
    completed: bool = False
    compensated: bool = False
    result: Optional[RemediationResult] = None
    error: Optional[str] = None


@dataclass
class SagaResult:
    succeeded: bool
    steps: List[SagaStep] = dc_field(default_factory=list)
    compensated_steps: List[str] = dc_field(default_factory=list)
    failure_reason: str = ""


# ---------------------------------------------------------------------------
# Aggregate Root: Incident
# ---------------------------------------------------------------------------


@dataclass
class Incident:
    id: str
    title: str
    service: str
    status: IncidentStatus = IncidentStatus.DETECTED
    severity: Severity = Severity.UNATTRIBUTED
    created_at: str = dc_field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = dc_field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    scenario: Optional[str] = None
    autonomy_level: AutonomyLevel = AutonomyLevel.L1
    slo_evaluation: Optional[SloEvaluation] = None
    blast_radius: Optional[BlastRadius] = None
    attribution: Optional[Attribution] = None
    plans: List[RecoveryPlan] = dc_field(default_factory=list)
    verifications: List[VerificationResult] = dc_field(default_factory=list)
    audit_events: List[AuditEvent] = dc_field(default_factory=list)
    trajectory: List[TrajectoryStep] = dc_field(default_factory=list)
    prompt_injections_flagged: List[Dict[str, Any]] = dc_field(default_factory=list)
    guardrail_verdicts: List[GuardrailVerdict] = dc_field(default_factory=list)
    executed_idempotency_keys: Dict[str, Dict[str, Any]] = dc_field(default_factory=dict)
    plan_hashes_seen: Dict[str, int] = dc_field(default_factory=dict)
    tool_calls_used: int = 0
    tokens_used: int = 0
    closed_at: Optional[str] = None
    closed_by: Optional[str] = None
    closure_summary: Optional[str] = None
    budget_consumed_at_closure: Optional[float] = None
    metadata: Dict[str, Any] = dc_field(default_factory=dict)

    @property
    def active_plan(self) -> Optional[RecoveryPlan]:
        return self.plans[-1] if self.plans else None

    @property
    def latest_verification(self) -> Optional[VerificationResult]:
        return self.verifications[-1] if self.verifications else None

    @property
    def has_passed_verification(self) -> bool:
        latest = self.latest_verification
        return bool(latest and latest.verified and latest.cause_removed and latest.symptom_resolved)
