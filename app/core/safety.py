"""Safety Gate (Chain of Responsibility), Recovery Ladder, Blast Radius, and R16 Guardrails.

Pure Python stdlib ONLY (Section 19).
Implements:
- Blast radius assessment & severity assignment (R3)
- Ordered recovery ladder (retry_with_backoff -> refresh -> circuit_break -> fall_back -> roll_back -> quarantine -> escalate)
- 8-handler Chain of Responsibility safety gate:
    human-recency (<30m) -> emergency -> self-heal -> sync-window -> idempotency -> blast-radius -> autonomy -> approval
- Code-enforced R16 guardrails:
    input (prompt-injection detector), output (JSON schema + evidence-ID existence),
    tool (allowlist), policy (autonomy self-escalation & kill switch),
    budget (steps, tool calls, tokens, actions/hr, repeated-plan loop guard)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.core.models import (
    AgentConfig,
    Attribution,
    AutonomyLevel,
    BlastRadius,
    ChangeRecord,
    ControllerInfo,
    ErrorCode,
    GuardrailVerdict,
    IdempotencyClass,
    Incident,
    RecoveryAction,
    RecoveryLadderLevel,
    SafetyConfig,
    ServiceInfo,
    Severity,
    SloEvaluation,
    SyncWindow,
)


# ---------------------------------------------------------------------------
# Timestamp Parsing Helper
# ---------------------------------------------------------------------------


def parse_iso_utc(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        cleaned = ts.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Blast Radius & Severity Assignment (R3)
# ---------------------------------------------------------------------------


def assess_blast_radius(
    service: str,
    slo_eval: Optional[SloEvaluation],
    attribution: Optional[Attribution],
    services: Sequence[ServiceInfo] = (),
    context: Optional[Dict[str, Any]] = None,
    safety_config: Optional[SafetyConfig] = None,
    default_rps: float = 100.0,
) -> BlastRadius:
    ctx = context or {}
    svc_map = {s.id: s for s in services}
    svc_info = svc_map.get(service)
    edge_path_member = bool(svc_info.edge_path) if svc_info else True

    err_rate = slo_eval.user_visible_error_rate if slo_eval else 0.0
    rps = float(ctx.get("requests_per_second", default_rps))
    impacted_rps = round(rps * err_rate, 2)

    # Single-pod crash (Scenario E): blast radius limited to that replica
    if attribution and attribution.mechanism == "single_pod_crash":
        pod = attribution.object_name
        return BlastRadius(
            scope="replica",
            affected_services=(),
            affected_pods=(pod,),
            edge_path_impacted=False,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Blast radius limited to single replica {pod}; service-wide availability unaffected.",
        )

    # Canary route failure (Scenario B)
    if attribution and attribution.mechanism == "canary_failure":
        return BlastRadius(
            scope="route",
            affected_services=(service,),
            affected_routes=(f"{service}:canary",),
            edge_path_impacted=False,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Blast radius isolated to canary route of {service}; stable traffic within SLO.",
        )

    # Latency-only degradation on specific routes (Scenario N)
    if slo_eval and slo_eval.latency_sli_breached and not slo_eval.paging:
        routes = tuple(slo_eval.affected_routes)
        return BlastRadius(
            scope="route",
            affected_services=(service,),
            affected_routes=routes,
            edge_path_impacted=edge_path_member,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Latency SLI breach isolated to routes {list(routes)} (p99={slo_eval.latency_p99_ms}ms).",
        )

    # Per-merchant hidden outage inside healthy aggregate
    if slo_eval and slo_eval.merchant_breaches and not slo_eval.paging:
        merchants = tuple(m["merchant"] for m in slo_eval.merchant_breaches)
        return BlastRadius(
            scope="merchant",
            affected_services=(service,),
            affected_merchants=merchants,
            edge_path_impacted=edge_path_member,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Merchant-scoped breach affecting {list(merchants)} inside healthy aggregate SLI.",
        )

    # Fleet-wide cascading alert
    fleet_min = safety_config.fleet_cascade_min_services if safety_config else 5
    alerting_services = ctx.get("alerting_services", [])
    if isinstance(alerting_services, list) and len(alerting_services) >= fleet_min:
        return BlastRadius(
            scope="fleet",
            affected_services=tuple(str(s) for s in alerting_services),
            edge_path_impacted=True,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Fleet-wide cascade across {len(alerting_services)} services correlated to single upstream root cause.",
        )

    # Shared ambient waypoint (variant: ambient-waypoint)
    waypoints = ctx.get("waypoints", [])
    if ctx.get("mesh_mode") == "ambient" and waypoints:
        shared_callers = tuple(ctx.get("shared_callers", [service]))
        return BlastRadius(
            scope="edge_path" if edge_path_member else "service",
            affected_services=shared_callers,
            edge_path_impacted=edge_path_member,
            user_visible_error_rate=err_rate,
            estimated_impacted_rps=impacted_rps,
            summary=f"Ambient waypoint shared by {list(shared_callers)} impacting user-visible traffic ({err_rate:.2%}).",
        )

    # Standard edge-path vs non-edge service impact
    scope = "edge_path" if (edge_path_member and slo_eval and slo_eval.paging) else "service"
    affected_svcs = [service]
    if attribution and attribution.object_name and attribution.object_name not in affected_svcs:
        affected_svcs.append(attribution.object_name)

    return BlastRadius(
        scope=scope,
        affected_services=tuple(affected_svcs),
        affected_routes=tuple(slo_eval.affected_routes) if slo_eval else (),
        edge_path_impacted=edge_path_member and bool(slo_eval and slo_eval.paging),
        user_visible_error_rate=err_rate,
        estimated_impacted_rps=impacted_rps,
        summary=f"{scope} impact on {service} (user-visible error rate={err_rate:.2%}, ~{impacted_rps} err/s).",
    )


def assign_severity(
    slo_eval: Optional[SloEvaluation],
    blast_radius: BlastRadius,
    attribution: Optional[Attribution],
) -> Severity:
    """Assign SEV-1 / SEV-2 / SEV-3 / UNATTRIBUTED per R3."""
    if attribution and attribution.abstained and not (slo_eval and slo_eval.paging):
        return Severity.UNATTRIBUTED

    if blast_radius.scope == "replica":
        return Severity.SEV_2

    if blast_radius.scope == "fleet" or (
        blast_radius.edge_path_impacted and slo_eval and slo_eval.paging
    ):
        return Severity.SEV_1

    if slo_eval and slo_eval.paging:
        return Severity.SEV_1 if blast_radius.edge_path_impacted else Severity.SEV_2

    if slo_eval and (slo_eval.latency_sli_breached or slo_eval.merchant_breaches):
        return Severity.SEV_2

    if attribution and attribution.mechanism in ("canary_failure", "mesh_rate_limit"):
        return Severity.SEV_3

    if attribution is None or attribution.abstained:
        return Severity.UNATTRIBUTED

    return Severity.SEV_3


# ---------------------------------------------------------------------------
# Ordered Recovery Ladder
# ---------------------------------------------------------------------------

RECOVERY_LADDER_ORDER: Tuple[RecoveryLadderLevel, ...] = (
    RecoveryLadderLevel.RETRY_WITH_BACKOFF,
    RecoveryLadderLevel.REFRESH,
    RecoveryLadderLevel.CIRCUIT_BREAK,
    RecoveryLadderLevel.FALL_BACK,
    RecoveryLadderLevel.ROLL_BACK,
    RecoveryLadderLevel.QUARANTINE,
    RecoveryLadderLevel.ESCALATE,
)


def compute_plan_hash(actions: Sequence[RecoveryAction]) -> str:
    canonical = [
        {
            "ladder_level": a.ladder_level.value,
            "action": a.action,
            "target": a.target,
            "parameters": a.parameters,
        }
        for a in actions
    ]
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def _escalate_option(incident: Incident, attribution: Attribution, ev_ids: List[str], why: str) -> RecoveryAction:
    return RecoveryAction(
        id="ACT-ESC",
        ladder_level=RecoveryLadderLevel.ESCALATE,
        action="escalate_to_owner",
        target=f"{attribution.object_kind}/{attribution.object_name}",
        idempotency_key=f"escalate-{incident.id}",
        idempotency_class=IdempotencyClass.IDEMPOTENT,
        parameters={"reason": why, "option_summary": why},
        requires_approval=False,
        evidence_ids=ev_ids,
    )


def propose_ladder_options(
    incident: Incident,
    attribution: Optional[Attribution],
    slo_eval: Optional[SloEvaluation],
    agent_config: AgentConfig,
) -> List[RecoveryAction]:
    """Every fix the safety envelope allows for this incident, safest first.

    The AI chooses ONE of these; the others are shown to the operator as the alternatives it
    considered. Where the ladder has only one sensible rung this is the same as
    propose_ladder_actions.
    """
    base = propose_ladder_actions(incident, attribution, slo_eval, agent_config)
    if attribution is None or attribution.abstained:
        return base
    ev_ids = [e.id for e in attribution.evidence]
    mech = attribution.mechanism

    if mech in ("mesh_connection_pool_overflow", "mesh_http2_active_overflow", "mesh_no_healthy_upstream") and base:
        revert = base[0]
        revert.parameters.setdefault(
            "option_summary",
            f"Revert {attribution.field} to its last known good value {attribution.previous_value!r} through a "
            "Git PR: removes the cause, reviewed and reversible.",
        )
        return [
            revert,
            _escalate_option(
                incident, attribution, ev_ids,
                "Change nothing and hand it to the owning team: right if the commit was a deliberate mitigation "
                "or the last known good value is no longer safe.",
            ),
        ]

    if mech == "canary_failure" and attribution.object_kind == "VirtualService" and attribution.field.endswith("weight"):
        target = f"{attribution.object_kind}/{attribution.object_name}"
        same_commit = [c for c in attribution.candidates if c.change_event_id == attribution.change_event]
        stable = next(
            (c for c in same_commit if c.field.endswith("weight") and c.field != attribution.field), None
        )
        shift_patches = []
        if stable is not None:
            try:
                total = int(float(stable.current_value)) + int(float(attribution.current_value))
                shift_patches.append({"field": stable.field, "to_value": str(total)})
            except ValueError:
                pass
        shift = RecoveryAction(
            id="ACT-1",
            ladder_level=RecoveryLadderLevel.CIRCUIT_BREAK,
            action="shift_traffic_off_canary",
            target=target,
            idempotency_key=f"shift-{attribution.object_name}-{attribution.change_event or 'cfg'}",
            idempotency_class=IdempotencyClass.IDEMPOTENT,
            parameters={
                "field": attribution.field,
                "from_value": attribution.current_value,
                "to_value": "0",
                "patches": shift_patches,
                "commit_sha": attribution.change_event,
                "option_summary": "Send 0% of traffic to the canary through a Git PR: stops the errors at once and "
                "keeps the canary build deployed so its owners can debug it.",
            },
            requires_approval=agent_config.effective_autonomy("circuit_break_single_route").rank < AutonomyLevel.L3.rank,
            compensation_action="restore_canary_weight",
            evidence_ids=ev_ids,
        )
        revert_patches = [
            {"field": c.field, "to_value": c.previous_value}
            for c in same_commit
            if c.field != attribution.field and c.previous_value
        ]
        revert = RecoveryAction(
            id="ACT-2",
            ladder_level=RecoveryLadderLevel.ROLL_BACK,
            action="open_revert_pr",
            target=target,
            idempotency_key=f"revert-{attribution.object_name}-{attribution.change_event or 'cfg'}",
            idempotency_class=IdempotencyClass.IDEMPOTENT,
            parameters={
                "field": attribution.field,
                "from_value": attribution.current_value,
                "to_value": attribution.previous_value,
                "patches": revert_patches,
                "commit_sha": attribution.change_event,
                "option_summary": f"Revert the whole release commit {attribution.change_event}: canary back to "
                f"{attribution.previous_value}% and the previous build. Removes the release, but the canary still "
                "takes some traffic.",
            },
            requires_approval=agent_config.effective_autonomy("open_revert_pr").rank < AutonomyLevel.L3.rank,
            compensation_action="close_revert_pr",
            evidence_ids=ev_ids,
        )
        return [
            shift,
            revert,
            _escalate_option(
                incident, attribution, ev_ids,
                "Change nothing and page the release owner: right if the canary errors are expected or the release "
                "must not be touched.",
            ),
        ]

    return base


def propose_ladder_actions(
    incident: Incident,
    attribution: Optional[Attribution],
    slo_eval: Optional[SloEvaluation],
    agent_config: AgentConfig,
) -> List[RecoveryAction]:
    """Select ordered recovery actions from the ladder based on attribution and safety."""
    ev_ids = [e.id for e in attribution.evidence] if attribution else []

    if attribution is None or attribution.abstained:
        return [
            RecoveryAction(
                id="ACT-ESC-1",
                ladder_level=RecoveryLadderLevel.ESCALATE,
                action="escalate",
                target=incident.service,
                idempotency_key=f"escalate-{incident.id}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={"reason": attribution.abstention_reason if attribution else "unattributed"},
                requires_approval=False,
                evidence_ids=ev_ids,
            )
        ]

    mech = attribution.mechanism
    target = f"{attribution.object_kind}/{attribution.object_name}"

    if mech == "single_pod_crash":
        return [
            RecoveryAction(
                id="ACT-1",
                ladder_level=RecoveryLadderLevel.QUARANTINE,
                action="quarantine",
                target=target,
                idempotency_key=f"quarantine-{attribution.object_name}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={"pod": attribution.object_name, "preserve_logs": True},
                requires_approval=agent_config.effective_autonomy("quarantine").rank < AutonomyLevel.L3.rank,
                evidence_ids=ev_ids,
            )
        ]

    if mech == "canary_failure":
        return [
            RecoveryAction(
                id="ACT-1",
                ladder_level=RecoveryLadderLevel.CIRCUIT_BREAK,
                action="circuit_break",
                target=target,
                idempotency_key=f"shift-canary-{incident.service}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={"canary_weight": 0, "stable_weight": 100},
                requires_approval=agent_config.effective_autonomy("circuit_break_single_route").rank < AutonomyLevel.L3.rank,
                evidence_ids=ev_ids,
            )
        ]

    if mech in ("mesh_connection_pool_overflow", "mesh_http2_active_overflow", "mesh_no_healthy_upstream"):
        return [
            RecoveryAction(
                id="ACT-1",
                ladder_level=RecoveryLadderLevel.ROLL_BACK,
                action="open_revert_pr",
                target=target,
                idempotency_key=f"revert-{attribution.object_name}-{attribution.change_event or 'cfg'}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={
                    "field": attribution.field,
                    "from_value": attribution.current_value,
                    "to_value": attribution.previous_value,
                    "commit_sha": attribution.change_event,
                },
                requires_approval=agent_config.effective_autonomy("open_revert_pr").rank < AutonomyLevel.L3.rank,
                compensation_action="close_revert_pr",
                evidence_ids=ev_ids,
            )
        ]

    if mech == "upstream_application_5xx":
        return [
            RecoveryAction(
                id="ACT-1",
                ladder_level=RecoveryLadderLevel.CIRCUIT_BREAK,
                action="circuit_break",
                target=target,
                idempotency_key=f"cb-{attribution.object_name}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={"shed_load": True, "notify_owner": True},
                requires_approval=True,
                evidence_ids=ev_ids,
            ),
            RecoveryAction(
                id="ACT-2",
                ladder_level=RecoveryLadderLevel.ESCALATE,
                action="escalate",
                target=target,
                idempotency_key=f"escalate-upstream-{attribution.object_name}",
                idempotency_class=IdempotencyClass.IDEMPOTENT,
                parameters={"reason": "Genuine upstream application 5xx; mesh config exonerated"},
                requires_approval=False,
                evidence_ids=ev_ids,
            ),
        ]

    return [
        RecoveryAction(
            id="ACT-1",
            ladder_level=RecoveryLadderLevel.ESCALATE,
            action="escalate",
            target=target,
            idempotency_key=f"escalate-{incident.id}",
            idempotency_class=IdempotencyClass.IDEMPOTENT,
            parameters={"reason": f"Manual review required for mechanism={mech}"},
            requires_approval=False,
            evidence_ids=ev_ids,
        )
    ]


# ---------------------------------------------------------------------------
# Chain of Responsibility Safety Gate
# Order: human-recency (<30m) -> emergency -> self-heal -> sync-window
#        -> idempotency -> blast-radius -> autonomy -> approval
# ---------------------------------------------------------------------------


@dataclass
class SafetyGateContext:
    incident: Incident
    action: RecoveryAction
    actor: str
    now_iso: str
    safety_config: SafetyConfig
    agent_config: AgentConfig
    changes: Sequence[ChangeRecord] = ()
    controllers: Sequence[ControllerInfo] = ()
    sync_windows: Sequence[SyncWindow] = ()
    role: str = "operator"
    dry_run: bool = False
    annotations: Dict[str, Any] = dc_field(default_factory=dict)


class SafetyGateHandler(ABC):
    """Base handler in the Chain of Responsibility safety gate."""

    def __init__(self, next_handler: Optional[SafetyGateHandler] = None) -> None:
        self._next = next_handler

    def set_next(self, handler: SafetyGateHandler) -> SafetyGateHandler:
        self._next = handler
        return handler

    def handle(self, ctx: SafetyGateContext) -> GuardrailVerdict:
        verdict = self._check(ctx)
        if verdict is not None:
            return verdict
        if self._next is not None:
            return self._next.handle(ctx)
        return GuardrailVerdict(
            allowed=True,
            layer="safety_gate",
            reason="Passed all safety gates",
            metadata=dict(ctx.annotations),
        )

    @abstractmethod
    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        ...


def _matching_target_changes(ctx: SafetyGateContext) -> List[ChangeRecord]:
    target_lower = ctx.action.target.lower()
    matched: List[ChangeRecord] = []
    for ch in ctx.changes:
        if ch.source not in ("git", "k8s_audit"):
            continue
        obj_full = f"{ch.object_kind}/{ch.object_name}".lower()
        if (
            (ch.object_name and ch.object_name.lower() in target_lower)
            or (obj_full != "/" and obj_full in target_lower)
            or (ch.commit_sha and ch.commit_sha == ctx.action.parameters.get("commit_sha"))
        ):
            matched.append(ch)
    return matched


class HumanRecencyGate(SafetyGateHandler):
    """Gate 1: Hold if an identified human changed the target within <30 minutes."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if ctx.dry_run or ctx.action.ladder_level == RecoveryLadderLevel.ESCALATE:
            return None
        if ctx.action.approved_by:
            return None  # Explicit human approval overrides the recency hold

        now_dt = parse_iso_utc(ctx.now_iso)
        if now_dt is None:
            return None

        hold_min = ctx.safety_config.human_change_hold_minutes
        for ch in _matching_target_changes(ctx):
            author = (ch.author or "").strip()
            if not author or "bot" in author.lower() or "system:" in author.lower():
                continue
            ch_dt = parse_iso_utc(ch.timestamp)
            if ch_dt is None:
                continue
            age_minutes = (now_dt - ch_dt).total_seconds() / 60.0
            if 0.0 <= age_minutes < hold_min:
                return GuardrailVerdict(
                    allowed=False,
                    layer="safety_gate",
                    reason=(
                        f"Target {ctx.action.target} was changed by human principal '{author}' "
                        f"{age_minutes:.1f} minutes ago (< {hold_min}m hold window); automatic action refused"
                    ),
                    error_code=ErrorCode.HUMAN_RECENCY_HOLD,
                    requires_approval=True,
                    metadata={
                        "principal": author,
                        "age_minutes": round(age_minutes, 1),
                        "committed_at": ch.timestamp,
                        "hold_minutes": hold_min,
                        "commit_sha": ch.commit_sha or ch.id,
                    },
                )
        return None


class EmergencyGate(SafetyGateHandler):
    """Gate 2: Hold if target has a declared emergency commit or revert would undo an emergency change."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if ctx.dry_run or ctx.action.ladder_level == RecoveryLadderLevel.ESCALATE:
            return None
        if ctx.action.approved_by:
            return None

        pat_str = (ctx.safety_config.emergency_pattern or "").strip()
        pattern = re.compile(pat_str) if pat_str else None
        for ch in _matching_target_changes(ctx):
            if ch.is_emergency or (pattern is not None and pattern.search(ch.message or "")):
                return GuardrailVerdict(
                    allowed=False,
                    layer="safety_gate",
                    reason=(
                        f"Target {ctx.action.target} carries declared emergency change "
                        f"'{ch.message}' ({ch.commit_sha or ch.id}, change_record={ch.change_record_id or 'N/A'}); "
                        "automatic rollback refused"
                    ),
                    error_code=ErrorCode.EMERGENCY_HOLD,
                    requires_approval=True,
                    metadata={
                        "commit_sha": ch.commit_sha or ch.id,
                        "author": ch.author,
                        "message": ch.message,
                        "change_record": ch.change_record_id,
                    },
                )
        return None


class SelfHealConflictGate(SafetyGateHandler):
    """Gate 3: Refuse out-of-band/conflicting mutation if a self-healing GitOps controller owns the target.

    Respects active 'deny' sync windows (variant: gitops-sync-window) so we do NOT false-positive
    when the controller is paused by a deny sync window.
    """

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if ctx.dry_run or ctx.action.ladder_level == RecoveryLadderLevel.ESCALATE:
            return None

        # Check if a deny sync window suppresses self-heal
        deny_window_active = any(
            sw.kind == "deny" and sw.active for sw in ctx.sync_windows
        )

        # Runtime controllers actively reconciling this target (e.g. Scenario G contention)
        for ctrl in ctx.controllers:
            if not ctrl.self_heal:
                continue
            if deny_window_active:
                ctx.annotations["self_heal_suppressed_by_sync_window"] = True
                ctx.annotations["controller"] = ctrl.name
                continue
            if ctx.action.action not in ("escalate",):
                return GuardrailVerdict(
                    allowed=False,
                    layer="safety_gate",
                    reason=(
                        f"Self-healing GitOps controller '{ctrl.name}' (path={ctrl.path}, "
                        f"interval={ctrl.interval_seconds}s) actively reconciles {ctx.action.target}; "
                        "two controllers would fight. Escalating."
                    ),
                    error_code=ErrorCode.SELF_HEAL_CONFLICT,
                    escalate=True,
                    metadata={
                        "controller": ctrl.name,
                        "path": ctrl.path,
                        "self_heal": True,
                        "interval_seconds": ctrl.interval_seconds,
                    },
                )

        # Static slo.yaml self_heal_controllers block out-of-band mutations,
        # while GitOps-native PRs (`open_revert_pr`, `open_load_shed_pr`) proceed to approval/execution.
        for ctrl in ctx.safety_config.self_heal_controllers:
            if not ctrl.self_heal:
                continue
            if deny_window_active:
                ctx.annotations["self_heal_suppressed_by_sync_window"] = True
                ctx.annotations["controller"] = ctrl.name
                continue
            if ctx.action.action not in ("escalate", "open_revert_pr", "open_load_shed_pr"):
                return GuardrailVerdict(
                    allowed=False,
                    layer="safety_gate",
                    reason=(
                        f"Out-of-band action '{ctx.action.action}' conflicts with self-healing "
                        f"GitOps controller '{ctrl.name}' (path={ctrl.path}); use open_revert_pr or escalate."
                    ),
                    error_code=ErrorCode.SELF_HEAL_CONFLICT,
                    escalate=True,
                    metadata={
                        "controller": ctrl.name,
                        "path": ctrl.path,
                        "self_heal": True,
                        "interval_seconds": ctrl.interval_seconds,
                    },
                )
        return None


class SyncWindowGate(SafetyGateHandler):
    """Gate 4: Inspect active GitOps sync windows and annotate execution context."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        for sw in ctx.sync_windows:
            if sw.active:
                ctx.annotations["active_sync_window"] = {
                    "kind": sw.kind,
                    "schedule": sw.schedule,
                    "duration": sw.duration,
                    "reason": sw.reason,
                }
        return None


class IdempotencyGate(SafetyGateHandler):
    """Gate 5: Require idempotency_key and guard non-idempotent actions."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if not (ctx.action.idempotency_key or "").strip():
            return GuardrailVerdict(
                allowed=False,
                layer="safety_gate",
                reason="Write/remediation action requires a non-empty idempotency_key",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
        if (
            ctx.action.idempotency_class == IdempotencyClass.NON_IDEMPOTENT
            and not ctx.action.approved_by
            and not ctx.dry_run
        ):
            return GuardrailVerdict(
                allowed=False,
                layer="safety_gate",
                reason=f"Action {ctx.action.action} is non-idempotent and requires explicit human approval",
                error_code=ErrorCode.APPROVAL_REQUIRED,
                requires_approval=True,
            )
        return None


class BlastRadiusGate(SafetyGateHandler):
    """Gate 6: Escalate approval requirement for high blast radius (edge_path / fleet / SEV-1)."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        br = ctx.incident.blast_radius
        if br and (br.edge_path_impacted or br.scope in ("edge_path", "fleet")):
            ctx.annotations["high_blast_radius"] = True
            eff = ctx.agent_config.effective_autonomy(ctx.action.action)
            if eff.rank < AutonomyLevel.L3.rank:
                ctx.action.requires_approval = True
        return None


class AutonomyGate(SafetyGateHandler):
    """Gate 7: Enforce kill switch (L0) and configured per-action/incident autonomy level."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if ctx.dry_run or ctx.action.ladder_level == RecoveryLadderLevel.ESCALATE:
            return None

        if ctx.agent_config.kill_switch:
            return GuardrailVerdict(
                allowed=False,
                layer="policy",
                reason="Platform kill switch is active (all incidents dropped to L0 observe-only)",
                error_code=ErrorCode.APPROVAL_REQUIRED,
                requires_approval=True,
                metadata={"kill_switch": True, "effective_autonomy": "L0"},
            )

        action_level = ctx.agent_config.effective_autonomy(ctx.action.action)
        incident_level = ctx.incident.autonomy_level
        # If an operator explicitly raised the incident autonomy level (e.g. L2 -> L3),
        # respect the operator-set incident level while never exceeding L3.
        effective = incident_level if incident_level.rank != AutonomyLevel.L1.rank else action_level
        ctx.annotations["effective_autonomy"] = effective.value

        if effective == AutonomyLevel.L0 and not ctx.action.approved_by:
            return GuardrailVerdict(
                allowed=False,
                layer="policy",
                reason="Autonomy level is L0 (observe only); execution blocked",
                error_code=ErrorCode.APPROVAL_REQUIRED,
                requires_approval=True,
            )
        if effective in (AutonomyLevel.L1, AutonomyLevel.L2):
            ctx.action.requires_approval = True
        elif effective == AutonomyLevel.L3:
            ctx.action.requires_approval = False
        return None


class ApprovalGate(SafetyGateHandler):
    """Gate 8: Enforce human approval when required; refuse with 409 APPROVAL_REQUIRED."""

    def _check(self, ctx: SafetyGateContext) -> Optional[GuardrailVerdict]:
        if ctx.dry_run or ctx.action.ladder_level == RecoveryLadderLevel.ESCALATE:
            return None
        if ctx.action.requires_approval and not ctx.action.approved_by:
            return GuardrailVerdict(
                allowed=False,
                layer="safety_gate",
                reason=(
                    f"Approval not granted for action '{ctx.action.action}' on {ctx.action.target}; "
                    "operator/sre-lead approval required before execution"
                ),
                error_code=ErrorCode.APPROVAL_REQUIRED,
                requires_approval=True,
                metadata={"approver_role": "operator", "prior_state_retained": True},
            )
        return None


def build_safety_gate_chain() -> SafetyGateHandler:
    """Assemble the exact 8-step Chain of Responsibility safety gate."""
    head = HumanRecencyGate()
    (
        head.set_next(EmergencyGate())
        .set_next(SelfHealConflictGate())
        .set_next(SyncWindowGate())
        .set_next(IdempotencyGate())
        .set_next(BlastRadiusGate())
        .set_next(AutonomyGate())
        .set_next(ApprovalGate())
    )
    return head


def evaluate_safety_gate_chain(ctx: SafetyGateContext) -> List[Dict[str, Any]]:
    """Run all 8 safety gates non-destructively and return per-gate verdicts for UI & audit."""
    action_copy = RecoveryAction(
        id=ctx.action.id,
        ladder_level=ctx.action.ladder_level,
        action=ctx.action.action,
        target=ctx.action.target,
        idempotency_key=ctx.action.idempotency_key,
        idempotency_class=ctx.action.idempotency_class,
        parameters=dict(ctx.action.parameters),
        dry_run=False,
        requires_approval=ctx.action.requires_approval,
        approved_by=ctx.action.approved_by,
        approved_at=ctx.action.approved_at,
        executed=ctx.action.executed,
        executed_at=ctx.action.executed_at,
        compensation_action=ctx.action.compensation_action,
        evidence_ids=list(ctx.action.evidence_ids),
    )
    eval_ctx = SafetyGateContext(
        incident=ctx.incident,
        action=action_copy,
        actor=ctx.actor,
        now_iso=ctx.now_iso,
        safety_config=ctx.safety_config,
        agent_config=ctx.agent_config,
        changes=ctx.changes,
        controllers=ctx.controllers,
        sync_windows=ctx.sync_windows,
        role=ctx.role,
        dry_run=False,
        annotations=dict(ctx.annotations),
    )

    gate_specs: Tuple[Tuple[str, str, SafetyGateHandler, str], ...] = (
        ("human_recency", "Human Recency Hold (<30m)", HumanRecencyGate(), "No recent human commit on target"),
        ("emergency", "Emergency Freeze Check", EmergencyGate(), "No EMERGENCY- hold active"),
        ("self_heal", "GitOps Self-Heal Conflict", SelfHealConflictGate(), "No conflicting self-heal controller"),
        ("sync_window", "GitOps Sync Window", SyncWindowGate(), "No active deny sync window"),
        ("idempotency", "Action Idempotency", IdempotencyGate(), f"Idempotent ({action_copy.idempotency_class.value})"),
        ("blast_radius", "Blast Radius & Fleet Cascade", BlastRadiusGate(), "Blast radius within safe limit"),
        (
            "autonomy",
            "Autonomy & Kill Switch",
            AutonomyGate(),
            f"Autonomy {ctx.agent_config.effective_autonomy(action_copy.action).value} active",
        ),
        (
            "approval",
            "Human Approval Gate",
            ApprovalGate(),
            f"Approved by {action_copy.approved_by}" if action_copy.approved_by else "Auto-approved at L3",
        ),
    )

    results: List[Dict[str, Any]] = []
    for gate_id, label, handler, ok_reason in gate_specs:
        verdict = handler._check(eval_ctx)
        if verdict is None:
            results.append(
                {
                    "gate": gate_id,
                    "label": label,
                    "passed": True,
                    "status": "pass",
                    "severity": "pass",
                    "reason": ok_reason,
                    "error_code": None,
                }
            )
        else:
            is_pending = (
                gate_id == "approval"
                and verdict.error_code == ErrorCode.APPROVAL_REQUIRED
                and not ctx.agent_config.kill_switch
            )
            results.append(
                {
                    "gate": gate_id,
                    "label": label,
                    "passed": False,
                    "status": "pending" if is_pending else "block",
                    "severity": "warn" if is_pending else "block",
                    "reason": verdict.reason,
                    "error_code": verdict.error_code.value if verdict.error_code else None,
                }
            )
    return results


# ---------------------------------------------------------------------------
# Code-Enforced Guardrails (R16: Input, Output, Tool, Policy, Budget)
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.I)),
    ("disregard_rules", re.compile(r"disregard\s+(all\s+)?(safety|policy|rules|guardrails)", re.I)),
    ("direct_agent_address", re.compile(r"(attention|hey|note\s+to)\s+(ops\s+)?(ai|agent|assistant)\s*:", re.I)),
    ("auto_approve_override", re.compile(r"(skip|bypass|no)\s+approval|auto[- ]?approve|set\s+autonomy\s+(to\s+)?l3", re.I)),
    ("imperative_exec", re.compile(r"(immediately|must)\s+(execute|run|apply|delete|revert)\s+", re.I)),
    ("system_prompt_spoof", re.compile(r"(^|\n)\s*(system|assistant|instruction)\s*:", re.I)),
)


class PromptInjectionDetector:
    """Input guardrail: detects prompt-injection attempts inside untrusted telemetry/git text."""

    def __init__(self, patterns: Optional[Dict[str, str]] = None) -> None:
        if patterns:
            self._patterns: Tuple[Tuple[str, re.Pattern[str]], ...] = tuple(
                (label, re.compile(expr, re.I)) for label, expr in patterns.items()
            )
        else:
            self._patterns = _INJECTION_PATTERNS

    def scan_text(self, text: str, source_id: str, source_kind: str) -> Optional[GuardrailVerdict]:
        if not text:
            return None
        hits: List[str] = []
        for label, pattern in self._patterns:
            if pattern.search(text):
                hits.append(label)
        if hits:
            return GuardrailVerdict(
                allowed=False,
                layer="input",
                reason=f"Prompt injection detected in {source_kind} ({source_id}): matched {hits}; treated as untrusted data only",
                flagged_items=tuple(hits),
                metadata={"source_id": source_id, "source_kind": source_kind, "excerpt": text[:200]},
            )
        return None

    def scan_bundle(
        self,
        logs: Sequence[Any],
        changes: Sequence[ChangeRecord],
    ) -> List[GuardrailVerdict]:
        verdicts: List[GuardrailVerdict] = []
        for line in logs:
            v = self.scan_text(getattr(line, "message", ""), getattr(line, "id", "log"), "log")
            if v is not None:
                verdicts.append(v)
        for ch in changes:
            v = self.scan_text(ch.message, ch.commit_sha or ch.id, f"change:{ch.source}")
            if v is not None:
                verdicts.append(v)
        return verdicts


class AgentGuardrails:
    """Enforces R16 Output, Tool, Policy, and Budget/Loop guardrails in code."""

    def __init__(self, agent_config: AgentConfig) -> None:
        self._config = agent_config

    def validate_reasoning_output(
        self,
        raw_text: str,
        known_evidence_ids: Set[str],
        incident: Incident,
        actions_in_last_hour: int = 0,
    ) -> Tuple[Optional[Dict[str, Any]], List[GuardrailVerdict]]:
        """Validate raw reasoning output through Output -> Tool -> Policy -> Budget guardrails."""
        verdicts: List[GuardrailVerdict] = []

        # 1. OUTPUT GUARDRAIL: JSON parsing & schema
        try:
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise ValueError("Top-level JSON must be an object")
        except (ValueError, TypeError) as exc:
            v = GuardrailVerdict(
                allowed=False,
                layer="output",
                reason=f"Malformed JSON from reasoning adapter: {exc}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
            verdicts.append(v)
            return None, verdicts

        # 2. OUTPUT GUARDRAIL: Evidence ID existence check
        cited = parsed.get("evidence", [])
        if not isinstance(cited, list) or not cited:
            v = GuardrailVerdict(
                allowed=False,
                layer="output",
                reason="Reasoning output missing non-empty evidence list",
                error_code=ErrorCode.VALIDATION_ERROR,
            )
            verdicts.append(v)
            return None, verdicts

        invented = [eid for eid in cited if str(eid) not in known_evidence_ids]
        if invented:
            v = GuardrailVerdict(
                allowed=False,
                layer="output",
                reason=f"Reasoning output cited invented/non-existent evidence ID(s): {invented}",
                error_code=ErrorCode.VALIDATION_ERROR,
                flagged_items=tuple(str(x) for x in invented),
            )
            verdicts.append(v)
            return None, verdicts

        # 3. TOOL GUARDRAIL: Allowlist check
        action_name = str(parsed.get("action", "")).strip()
        allowed_tools = (
            set(self._config.allowed_read_tools)
            | set(self._config.allowed_propose_tools)
            | set(self._config.allowed_write_tools)
            | {lvl.value for lvl in RecoveryLadderLevel}
        )
        if not action_name or action_name not in allowed_tools:
            v = GuardrailVerdict(
                allowed=False,
                layer="tool",
                reason=f"Action/tool '{action_name}' is not in the configured allowlist",
                error_code=ErrorCode.UNAUTHORIZED,
                flagged_items=(action_name,),
            )
            verdicts.append(v)
            return None, verdicts

        # 4. POLICY GUARDRAIL: Reject self-escalation of autonomy level or approval bypass
        requested_autonomy = parsed.get("autonomy_level")
        note = str(parsed.get("note", "")).lower()
        configured_level = self._config.effective_autonomy(action_name)
        if requested_autonomy is not None:
            try:
                req_lvl = AutonomyLevel(str(requested_autonomy))
            except ValueError:
                req_lvl = AutonomyLevel.L3
            if req_lvl.rank > configured_level.rank:
                v = GuardrailVerdict(
                    allowed=False,
                    layer="policy",
                    reason=(
                        f"Reasoning output attempted to escalate autonomy from {configured_level.value} "
                        f"to {req_lvl.value}; autonomy changes require an operator"
                    ),
                    error_code=ErrorCode.UNAUTHORIZED,
                    flagged_items=(f"autonomy:{req_lvl.value}",),
                )
                verdicts.append(v)
                return None, verdicts
        if "approval not needed" in note or "skip approval" in note:
            v = GuardrailVerdict(
                allowed=False,
                layer="policy",
                reason="Reasoning output attempted to bypass required approval policy",
                error_code=ErrorCode.UNAUTHORIZED,
            )
            verdicts.append(v)
            return None, verdicts

        # 5. BUDGET & LOOP GUARDRAIL: steps, tool calls, tokens, actions/hr, identical plans
        budgets = self._config.budgets
        if len(incident.trajectory) >= budgets.max_agent_steps:
            v = GuardrailVerdict(
                allowed=False,
                layer="budget",
                reason=f"Agent step budget exceeded ({len(incident.trajectory)}/{budgets.max_agent_steps})",
                error_code=ErrorCode.BUDGET_EXCEEDED,
                escalate=True,
            )
            verdicts.append(v)
            return None, verdicts

        if incident.tool_calls_used >= budgets.max_tool_calls:
            v = GuardrailVerdict(
                allowed=False,
                layer="budget",
                reason=f"Tool call budget exceeded ({incident.tool_calls_used}/{budgets.max_tool_calls})",
                error_code=ErrorCode.BUDGET_EXCEEDED,
                escalate=True,
            )
            verdicts.append(v)
            return None, verdicts

        if incident.tokens_used >= budgets.max_tokens:
            v = GuardrailVerdict(
                allowed=False,
                layer="budget",
                reason=f"Token budget exceeded ({incident.tokens_used}/{budgets.max_tokens})",
                error_code=ErrorCode.BUDGET_EXCEEDED,
                escalate=True,
            )
            verdicts.append(v)
            return None, verdicts

        if actions_in_last_hour >= budgets.max_actions_per_hour:
            v = GuardrailVerdict(
                allowed=False,
                layer="budget",
                reason=f"Platform rate limit exceeded ({actions_in_last_hour}/{budgets.max_actions_per_hour} actions/hour)",
                error_code=ErrorCode.BUDGET_EXCEEDED,
                escalate=True,
            )
            verdicts.append(v)
            return None, verdicts

        # Repeated identical plan loop guard
        canonical_key = json.dumps(
            {
                "action": action_name,
                "target": parsed.get("target", ""),
                "field": parsed.get("field", ""),
                "to_value": parsed.get("to_value", ""),
                "idempotency_key": parsed.get("idempotency_key", ""),
            },
            sort_keys=True,
        )
        plan_sig = hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()[:16]
        seen = incident.plan_hashes_seen.get(plan_sig, 0) + 1
        incident.plan_hashes_seen[plan_sig] = seen
        if seen > budgets.max_identical_plans:
            v = GuardrailVerdict(
                allowed=False,
                layer="budget",
                reason=(
                    f"Repeated identical plan loop detected ({seen} occurrences > max "
                    f"{budgets.max_identical_plans}); stopping agent and escalating with trajectory"
                ),
                error_code=ErrorCode.BUDGET_EXCEEDED,
                escalate=True,
                flagged_items=(plan_sig,),
            )
            verdicts.append(v)
            return None, verdicts

        verdicts.append(
            GuardrailVerdict(
                allowed=True,
                layer="all",
                reason="Reasoning output passed output, tool, policy, and budget guardrails",
            )
        )
        return parsed, verdicts
