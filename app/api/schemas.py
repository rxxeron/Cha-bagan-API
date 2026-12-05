"""Pydantic v2 request/response schemas and serialization helpers for CHA-BAGAN OPS AI.

Matches `docs/API.md` and `examples/api/*.json` (including exact error body shape
`{"error": "...", "message": "...", "detail": "..."}`).
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


BST_OFFSET = timezone(timedelta(hours=6))


# ---------------------------------------------------------------------------
# Serialization & Timezone Helpers
# ---------------------------------------------------------------------------


def format_bst(iso_timestamp: Optional[str]) -> Optional[str]:
    """Convert an ISO-8601 UTC timestamp string to +06:00 (Bangladesh Standard Time)."""
    if not iso_timestamp:
        return None
    try:
        cleaned = iso_timestamp.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BST_OFFSET).isoformat()
    except ValueError:
        return iso_timestamp


def serialize_domain(obj: Any) -> Any:
    """Recursively convert pure-Python domain dataclasses/Enums into JSON-safe primitives."""
    if obj is None:
        return None
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        data: Dict[str, Any] = {}
        for f in fields(obj):
            data[f.name] = serialize_domain(getattr(obj, f.name))
        return data
    if isinstance(obj, dict):
        return {str(k): serialize_domain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [serialize_domain(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# Standard Error Schema (examples/api/error-body.json)
# ---------------------------------------------------------------------------


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    error: str
    message: str
    detail: str
    context: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# SLO Configuration Update (PUT /slo)
# ---------------------------------------------------------------------------


class ExclusionRuleInput(BaseModel):
    id: str = Field(..., min_length=1)
    enabled: bool = True
    match: Dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class BurnRateWindowInput(BaseModel):
    tier: int = Field(..., ge=1)
    long_window: str = Field(..., min_length=1)
    short_window: str = Field(..., min_length=1)
    factor: float = Field(..., gt=0.0)
    action: str = "page"
    long_minutes: Optional[int] = None
    short_minutes: Optional[int] = None


class SloUpdateRequest(BaseModel):
    service: Optional[str] = None
    objective: Optional[float] = Field(default=None, gt=0.0, lt=1.0)
    window_days: Optional[int] = Field(default=None, ge=1, le=365)
    budgeting_method: Optional[Literal["occurrences", "timeslices"]] = None
    latency_objective_ms: Optional[float] = Field(default=None, gt=0.0)
    latency_percentile: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    min_requests_for_page: Optional[int] = Field(default=None, ge=0)
    exclusions: Optional[List[ExclusionRuleInput]] = None
    burn_rate_ladder: Optional[List[BurnRateWindowInput]] = None


# ---------------------------------------------------------------------------
# Incident Workflow Schemas (docs/API.md)
# ---------------------------------------------------------------------------


class AttributionRequest(BaseModel):
    """POST /incidents/{id}/attribution (see examples/api/attribution-success.json)."""

    confirm: bool = True
    object_kind: Optional[str] = None
    object_name: Optional[str] = None
    field: Optional[str] = None
    previous_value: Optional[str] = None
    current_value: Optional[str] = None
    change_event: Optional[str] = None
    actor: Optional[str] = None
    ruled_out: Optional[List[str]] = None
    reason: str = ""


class IncidentPatchRequest(BaseModel):
    """PATCH /incidents/{id}."""

    severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "UNATTRIBUTED"]] = None
    reason: str = ""
    move_to_review: bool = False
    autonomy_level: Optional[Literal["L0", "L1", "L2", "L3"]] = None
    actor: Optional[str] = None


class PlanActionInput(BaseModel):
    """Single action item within POST /incidents/{id}/plans."""

    id: Optional[str] = None
    ladder_level: str = "roll_back"
    action: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    idempotency_key: Optional[str] = None
    idempotency_class: Literal[
        "read_only",
        "idempotent",
        "conditionally_idempotent",
        "non_idempotent",
    ] = "idempotent"
    parameters: Dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    requires_approval: bool = True
    compensation_action: Optional[str] = None
    evidence_ids: List[str] = Field(default_factory=list)


class CreatePlanRequest(BaseModel):
    """POST /incidents/{id}/plans (create new plan or edit existing plan)."""

    actions: List[PlanActionInput] = Field(..., min_length=1)
    rationale: str = ""
    actor: Optional[str] = None
    edit_plan_id: Optional[str] = None
    edit_reason: str = ""


class ApprovalRequest(BaseModel):
    """POST /incidents/{id}/approvals."""

    decision: Literal["approve", "reject", "escalate"]
    plan_id: Optional[str] = None
    action_id: Optional[str] = None
    actor: Optional[str] = None
    reason: str = ""
    role: Optional[str] = None


class ExecuteActionRequest(BaseModel):
    """POST /incidents/{id}/actions (see examples/api/action-refused.json)."""

    plan_id: str = Field(..., min_length=1)
    action_id: str = Field(..., min_length=1)
    action: Optional[str] = None
    target: Optional[str] = None
    actor: Optional[str] = None
    idempotency_key: str = Field(..., min_length=1)
    dry_run: bool = False
    role: Optional[str] = None

    @field_validator("idempotency_key")
    @classmethod
    def _non_blank_key(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("idempotency_key must not be blank")
        return v.strip()


class VerificationRequest(BaseModel):
    """POST /incidents/{id}/verification."""

    cause_removed: Optional[bool] = None
    symptom_resolved: Optional[bool] = None
    auto: bool = False  # True: measure both from telemetry (R12) instead of operator judgement
    actor: Optional[str] = None
    post_error_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    post_burn_rate: Optional[float] = Field(default=None, ge=0.0)
    notes: str = ""


class DismissRequest(BaseModel):
    """POST /incidents/{id}/dismiss (human-only, reason required)."""

    reason: str = Field(..., min_length=3, max_length=500)
    actor: Optional[str] = None


class GitOpsMergeRequest(BaseModel):
    """POST /incidents/{id}/gitops/merge (human-only, secret-code gated)."""

    action_id: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1, max_length=256)
    reason: str = ""
    actor: Optional[str] = None


class ClosureRequest(BaseModel):
    """POST /incidents/{id}/closure."""

    actor: Optional[str] = None
    summary: str = ""
    is_human: bool = True


# ---------------------------------------------------------------------------
# Platform, Scenario, Adapter & Agent Control Schemas
# ---------------------------------------------------------------------------


class ScenarioRunRequest(BaseModel):
    """Optional JSON body for POST /scenarios/{scenario_id}/run."""

    dataset: Optional[Literal["corrected", "original", "advanced", "variant"]] = None
    service: Optional[str] = None
    actor: Optional[str] = None
    reasoning_adapter: Optional[Literal["rules", "llm", "fault"]] = None
    fault_id: Optional[str] = None


class AdapterConfigUpdateRequest(BaseModel):
    """PUT /config/adapters — live config-only adapter & LLM model swap."""

    telemetry: Optional[Literal["fixture", "stack", "live", "mesh"]] = None
    reasoning: Optional[Literal["rules", "llm", "fault"]] = None
    remediation: Optional[Literal["simulated", "git_pr", "gitops"]] = None
    store: Optional[Literal["sqlite", "postgres", "memory"]] = None
    notifications: Optional[Literal["log", "webhook", "event_bus"]] = None
    reading_mode: Optional[Literal["part1", "original", "corrected"]] = None
    llm_model: Optional[str] = None
    llm_provider: Optional[str] = None
    llm: Optional[Dict[str, Any]] = None


class AdminResetRequest(BaseModel):
    """Optional JSON body for POST /admin/reset."""

    seed: Optional[bool] = None
    scenarios: Optional[List[str]] = None


class AutonomyUpdateRequest(BaseModel):
    """PUT /agent/autonomy."""

    default: Optional[Literal["L0", "L1", "L2", "L3"]] = None
    per_action: Optional[Dict[str, Literal["L0", "L1", "L2", "L3"]]] = None
    actor: Optional[str] = None
    reason: str = ""


class KillSwitchRequest(BaseModel):
    """POST /agent/kill-switch."""

    active: bool
    actor: Optional[str] = None
    reason: str = ""


class LoginRequest(BaseModel):
    """POST /auth/login."""

    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class HealthResponse(BaseModel):
    status: str
    service: str = "cha-bagan-ops-ai"
    timestamp: str
    timestamp_bst: Optional[str] = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded", "not_ready"]
    database: Dict[str, Any]
    telemetry: Dict[str, Any]
    worker: Dict[str, Any]
    timestamp: str
