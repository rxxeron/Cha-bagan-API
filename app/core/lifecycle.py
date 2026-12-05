"""Incident Lifecycle State Machine, Validation Order, GitOps Saga, Verification, and Human-Only Closure.

Pure Python stdlib ONLY (Section 19).
Enforces Section 12 validation order:
  1. Field presence & type (VALIDATION_ERROR, 422)
  2. Identifier resolution (NOT_FOUND, 404)
  3. Idempotency replay check (200 replay, no duplicate side effect)
  4. Authorisation & approval / Safety Gate (UNAUTHORIZED 403 / distinct 409 holds)
  5. State preconditions (INVALID_STATE_TRANSITION 409 / CLOSURE_WITHOUT_VERIFICATION 409)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set
import uuid

from app.core.models import (
    AgentConfig,
    Attribution,
    AuditEvent,
    AuditEventType,
    AutonomyLevel,
    ChangeRecord,
    ControllerInfo,
    DomainError,
    ErrorCode,
    IdempotencyClass,
    Incident,
    IncidentStatus,
    Provenance,
    RecoveryAction,
    RecoveryLadderLevel,
    RecoveryPlan,
    RemediationResult,
    SafetyConfig,
    SagaResult,
    SagaStep,
    Severity,
    SyncWindow,
    VerificationResult,
)
from app.core.ports import AuditStorePort, ClockPort, NotificationPort, RemediationPort
from app.core.safety import (
    SafetyGateContext,
    build_safety_gate_chain,
    compute_plan_hash,
    evaluate_safety_gate_chain,
)


# ---------------------------------------------------------------------------
# State Transition Table
# ---------------------------------------------------------------------------

ALLOWED_TRANSITIONS: Dict[IncidentStatus, Set[IncidentStatus]] = {
    IncidentStatus.DETECTED: {
        IncidentStatus.ATTRIBUTING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ATTRIBUTING: {
        IncidentStatus.ATTRIBUTED,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ATTRIBUTED: {
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
        IncidentStatus.VERIFYING,
    },
    IncidentStatus.PLANNING: {
        IncidentStatus.AWAITING_APPROVAL,
        IncidentStatus.EXECUTING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.AWAITING_APPROVAL: {
        IncidentStatus.EXECUTING,
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.EXECUTING: {
        IncidentStatus.VERIFYING,
        IncidentStatus.PLANNING,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.VERIFYING: {
        IncidentStatus.RESOLVED,
        IncidentStatus.PLANNING,
        IncidentStatus.AWAITING_APPROVAL,
        IncidentStatus.NEEDS_REVIEW,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.NEEDS_REVIEW: {
        IncidentStatus.ATTRIBUTING,
        IncidentStatus.ATTRIBUTED,
        IncidentStatus.PLANNING,
        IncidentStatus.VERIFYING,
        IncidentStatus.ESCALATED,
    },
    IncidentStatus.ESCALATED: {
        IncidentStatus.ATTRIBUTED,
        IncidentStatus.PLANNING,
        IncidentStatus.AWAITING_APPROVAL,
        IncidentStatus.VERIFYING,
        IncidentStatus.NEEDS_REVIEW,
    },
    IncidentStatus.RESOLVED: set(),
    IncidentStatus.DISMISSED: set(),
}

TERMINAL_STATUSES = frozenset({IncidentStatus.RESOLVED, IncidentStatus.DISMISSED})
for _state, _targets in ALLOWED_TRANSITIONS.items():
    if _state not in TERMINAL_STATUSES:
        _targets.add(IncidentStatus.DISMISSED)

PERMITTED_OPERATOR_ROLES: Set[str] = {
    "operator",
    "sre",
    "sre-lead",
    "sre-oncall",
    "platform-engineer",
    "service-owner",
    "engineering-manager",
    "admin",
    "oncall",
}
APPROVER_ROLES: Set[str] = {
    "operator",
    "sre",
    "sre-lead",
    "sre-oncall",
    "platform-engineer",
    "service-owner",
    "engineering-manager",
    "admin",
    "oncall",
}


def validate_transition(current: IncidentStatus, target: IncidentStatus) -> None:
    if current == target:
        return
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise DomainError(
            ErrorCode.INVALID_STATE_TRANSITION,
            f"Cannot transition incident from {current.value} to {target.value}",
            detail=(
                f"Current status is {current.value}; allowed next statuses are "
                f"{sorted(s.value for s in allowed) or ['none (terminal)']}. Prior state retained."
            ),
            context={"current_status": current.value, "target_status": target.value},
        )


# ---------------------------------------------------------------------------
# GitOps Saga + Reverse Compensation
# ---------------------------------------------------------------------------


class GitOpsSagaExecutor:
    """Executes multi-step remediation plans as a Saga with reverse compensation on failure."""

    def __init__(self, remediation_port: RemediationPort, clock: ClockPort) -> None:
        self._remediation = remediation_port
        self._clock = clock

    def run_saga(
        self,
        incident: Incident,
        actions: Sequence[RecoveryAction],
        context: Optional[Dict[str, Any]] = None,
    ) -> SagaResult:
        steps: List[SagaStep] = [SagaStep(name=a.action, action=a) for a in actions]
        completed_steps: List[SagaStep] = []
        compensated_names: List[str] = []

        for step in steps:
            result = self._remediation.execute_action(step.action, context=context)
            step.result = result
            if result.succeeded and not result.reverted_by_controller:
                step.completed = True
                step.action.executed = True
                step.action.executed_at = self._clock.now_iso()
                step.action.execution_result = {
                    "succeeded": result.succeeded,
                    "message": result.message,
                    "pr_url": result.pr_url,
                    "commit_sha": result.commit_sha,
                    "dry_run": result.dry_run,
                }
                completed_steps.append(step)
            else:
                reason = (
                    "Controller reverted out-of-band change"
                    if result.reverted_by_controller
                    else (result.message or "Remediation step failed")
                )
                step.error = reason
                # Reverse compensation of all previously completed steps
                for prev in reversed(completed_steps):
                    comp_res = self._remediation.compensate_action(prev.action, context=context)
                    if comp_res.succeeded:
                        prev.compensated = True
                        compensated_names.append(prev.name)
                return SagaResult(
                    succeeded=False,
                    steps=steps,
                    compensated_steps=compensated_names,
                    failure_reason=reason,
                )

        return SagaResult(succeeded=True, steps=steps, compensated_steps=[])


# ---------------------------------------------------------------------------
# Lifecycle Manager
# ---------------------------------------------------------------------------


class IncidentLifecycleManager:
    """Manages state transitions, audit trail, approvals, execution, verification, and closure."""

    def __init__(
        self,
        store: AuditStorePort,
        remediation: RemediationPort,
        notifications: NotificationPort,
        clock: ClockPort,
        safety_config: SafetyConfig,
        agent_config: AgentConfig,
    ) -> None:
        self._store = store
        self._remediation = remediation
        self._notifications = notifications
        self._clock = clock
        self._safety_config = safety_config
        self._agent_config = agent_config
        self._safety_gate = build_safety_gate_chain()
        self._saga = GitOpsSagaExecutor(remediation, clock)

    # -- Helper: Audit Trail -------------------------------------------------

    def record_audit(
        self,
        incident: Incident,
        event_type: AuditEventType,
        actor: str,
        summary: str,
        entity_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> AuditEvent:
        now_iso = self._clock.now_iso()
        event = AuditEvent(
            id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
            entity_id=entity_id or incident.id,
            incident_id=incident.id,
            event_type=event_type,
            timestamp=now_iso,
            actor=actor,
            summary=summary,
            details=dict(details) if details else {},
        )
        incident.audit_events.append(event)
        incident.updated_at = now_iso
        self._store.append_audit_event(event)
        return event

    def _get_incident_or_404(self, incident_id: str) -> Incident:
        if not incident_id or not isinstance(incident_id, str):
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "incident_id is required and must be a non-empty string",
                detail="Provide a valid incident_id.",
            )
        inc = self._store.get_incident(incident_id)
        if inc is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Incident '{incident_id}' not found",
                detail="The incident record was not found; no substitute identifier was used.",
                context={"incident_id": incident_id},
            )
        return inc

    # -- Attribution Confirmation / Decline ----------------------------------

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
        # 1. Field validation
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        # 2. ID resolution
        inc = self._get_incident_or_404(incident_id)
        # 5. State preconditions
        if inc.status in TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Cannot modify attribution on a RESOLVED incident",
                detail="Incident is already closed. Prior state retained.",
                context={"current_status": inc.status.value},
            )

        now_iso = self._clock.now_iso()
        if not confirm:
            validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
            inc.status = IncidentStatus.NEEDS_REVIEW
            self.record_audit(
                inc,
                AuditEventType.ATTRIBUTION_DECLINED,
                actor,
                f"Attribution declined by {actor}; moved to NEEDS_REVIEW",
                details={"reason": reason},
            )
            self._store.save_incident(inc)
            return inc

        if inc.attribution is None:
            if not object_kind or not object_name:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    "object_kind and object_name are required when confirming a new attribution",
                    detail="Provide object_kind and object_name.",
                )
            inc.attribution = Attribution(
                object_kind=object_kind,
                object_name=object_name,
                field=field or "",
                previous_value=previous_value or "",
                current_value=current_value or "",
                change_event=change_event,
                ruled_out=list(ruled_out or []),
                confirmed_by=actor,
                confirmed_at=now_iso,
                provenance=Provenance.IMPLEMENTED.value,
            )
        else:
            if object_kind:
                inc.attribution.object_kind = object_kind
            if object_name:
                inc.attribution.object_name = object_name
            if field is not None:
                inc.attribution.field = field
            if previous_value is not None:
                inc.attribution.previous_value = previous_value
            if current_value is not None:
                inc.attribution.current_value = current_value
            if change_event is not None:
                inc.attribution.change_event = change_event
            if ruled_out is not None:
                inc.attribution.ruled_out = list(ruled_out)
            inc.attribution.abstained = False
            inc.attribution.confirmed_by = actor
            inc.attribution.confirmed_at = now_iso
            inc.attribution.provenance = Provenance.IMPLEMENTED.value

        if inc.status in (IncidentStatus.DETECTED, IncidentStatus.ATTRIBUTING, IncidentStatus.NEEDS_REVIEW, IncidentStatus.ESCALATED):
            if inc.status == IncidentStatus.DETECTED:
                inc.status = IncidentStatus.ATTRIBUTING
            validate_transition(inc.status, IncidentStatus.ATTRIBUTED)
            inc.status = IncidentStatus.ATTRIBUTED

        self.record_audit(
            inc,
            AuditEventType.CAUSE_ATTRIBUTED,
            actor,
            f"Cause confirmed: {inc.attribution.object_kind}/{inc.attribution.object_name} ({inc.attribution.field})",
            details={
                "object_kind": inc.attribution.object_kind,
                "object_name": inc.attribution.object_name,
                "field": inc.attribution.field,
                "change_event": inc.attribution.change_event,
            },
        )
        self._store.save_incident(inc)
        return inc

    # -- Patch Incident (Severity / Review / Autonomy) -----------------------

    def update_incident(
        self,
        incident_id: str,
        actor: str,
        severity: Optional[Severity] = None,
        reason: str = "",
        move_to_review: bool = False,
        autonomy_level: Optional[AutonomyLevel] = None,
    ) -> Incident:
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        inc = self._get_incident_or_404(incident_id)
        if inc.status in TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Cannot modify a RESOLVED incident",
                detail="Prior state retained.",
                context={"current_status": inc.status.value},
            )

        if severity is not None:
            if not reason.strip():
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    "A reason is required when changing incident severity",
                    detail="Provide a non-empty reason field.",
                )
            old_sev = inc.severity
            inc.severity = severity
            self.record_audit(
                inc,
                AuditEventType.SEVERITY_CHANGED,
                actor,
                f"Severity changed from {old_sev.value} to {severity.value}: {reason}",
                details={"from": old_sev.value, "to": severity.value, "reason": reason},
            )

        if autonomy_level is not None:
            old_lvl = inc.autonomy_level
            inc.autonomy_level = autonomy_level
            self.record_audit(
                inc,
                AuditEventType.AUTONOMY_CHANGED,
                actor,
                f"Autonomy level changed from {old_lvl.value} to {autonomy_level.value}",
                details={"from": old_lvl.value, "to": autonomy_level.value, "reason": reason},
            )

        if move_to_review:
            validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
            inc.status = IncidentStatus.NEEDS_REVIEW
            self.record_audit(
                inc,
                AuditEventType.REVIEW_REQUESTED,
                actor,
                f"Incident moved to NEEDS_REVIEW by {actor}: {reason}",
                details={"reason": reason},
            )

        self._store.save_incident(inc)
        return inc

    # -- Create & Edit Remediation Plan --------------------------------------

    def create_plan(
        self,
        incident_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        rationale: str = "",
        changes: Sequence[ChangeRecord] = (),
        controllers: Sequence[ControllerInfo] = (),
        sync_windows: Sequence[SyncWindow] = (),
        reference_now_iso: Optional[str] = None,
    ) -> RecoveryPlan:
        if not actor or not actions:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "actor and non-empty actions list are required to create a plan",
                detail="Provide actor and at least one recovery action.",
            )
        inc = self._get_incident_or_404(incident_id)
        if inc.status in TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Cannot create a plan for a RESOLVED incident",
                detail="Prior state retained.",
                context={"current_status": inc.status.value},
            )

        # Do not ask for approval again for work that is already done: if every requested action's
        # idempotency key already ran successfully, the executed plan is still the current plan.
        requested_keys = {str(raw.get("idempotency_key", "")).strip() for raw in actions}
        if requested_keys and "" not in requested_keys and all(
            inc.executed_idempotency_keys.get(k, {}).get("succeeded") for k in requested_keys
        ):
            for existing in reversed(inc.plans):
                if existing.status == "EXECUTED" and requested_keys <= {a.idempotency_key for a in existing.actions}:
                    if inc.plans[-1] is not existing:
                        inc.plans.remove(existing)
                        inc.plans.append(existing)
                        self._store.save_incident(inc)
                    return existing

        built_actions: List[RecoveryAction] = []
        for idx, raw in enumerate(actions, start=1):
            try:
                lvl = RecoveryLadderLevel(str(raw.get("ladder_level", "roll_back")))
            except ValueError as exc:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"Invalid ladder_level: {raw.get('ladder_level')}",
                    detail=str(exc),
                ) from exc
            act_name = str(raw.get("action", "")).strip()
            target = str(raw.get("target", "")).strip()
            idem_key = str(raw.get("idempotency_key", f"{inc.id}-act-{idx}")).strip()
            if not act_name or not target:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    "Each action requires non-empty 'action' and 'target'",
                    detail="Check action fields.",
                )
            idem_cls_raw = str(raw.get("idempotency_class", "idempotent"))
            try:
                idem_cls = IdempotencyClass(idem_cls_raw)
            except ValueError:
                idem_cls = IdempotencyClass.IDEMPOTENT
            requires_app = bool(
                raw.get(
                    "requires_approval",
                    self._agent_config.effective_autonomy(act_name).rank < AutonomyLevel.L3.rank,
                )
            )
            built_actions.append(
                RecoveryAction(
                    id=str(raw.get("id", f"ACT-{uuid.uuid4().hex[:6].upper()}")),
                    ladder_level=lvl,
                    action=act_name,
                    target=target,
                    idempotency_key=idem_key,
                    idempotency_class=idem_cls,
                    parameters=dict(raw.get("parameters", {})),
                    dry_run=bool(raw.get("dry_run", False)),
                    requires_approval=requires_app,
                    compensation_action=raw.get("compensation_action"),
                    evidence_ids=list(raw.get("evidence_ids", [])),
                )
            )

        # Enforce recovery ladder ordering
        built_actions.sort(key=lambda a: a.ladder_level.order)

        plan = RecoveryPlan(
            id=f"PLAN-{uuid.uuid4().hex[:6].upper()}",
            incident_id=inc.id,
            created_at=self._clock.now_iso(),
            created_by=actor,
            actions=built_actions,
            status="AWAITING_APPROVAL" if any(a.requires_approval for a in built_actions) else "APPROVED",
            rationale=rationale,
            plan_hash=compute_plan_hash(built_actions),
        )
        if built_actions:
            preview_ctx = SafetyGateContext(
                incident=inc,
                action=built_actions[0],
                actor=actor,
                now_iso=reference_now_iso or self._clock.now_iso(),
                safety_config=self._safety_config,
                agent_config=self._agent_config,
                changes=changes,
                controllers=controllers,
                sync_windows=sync_windows,
                role="operator",
                dry_run=False,
            )
            plan.safety_gates = evaluate_safety_gate_chain(preview_ctx)
        inc.plans.append(plan)

        if inc.status in (IncidentStatus.ATTRIBUTED, IncidentStatus.NEEDS_REVIEW, IncidentStatus.ESCALATED, IncidentStatus.VERIFYING):
            validate_transition(inc.status, IncidentStatus.PLANNING)
            inc.status = IncidentStatus.PLANNING
        if plan.status == "AWAITING_APPROVAL" and inc.status == IncidentStatus.PLANNING:
            validate_transition(inc.status, IncidentStatus.AWAITING_APPROVAL)
            inc.status = IncidentStatus.AWAITING_APPROVAL

        self.record_audit(
            inc,
            AuditEventType.PLAN_CREATED,
            actor,
            f"Created recovery plan {plan.id} with {len(built_actions)} action(s)",
            entity_id=plan.id,
            details={"plan_id": plan.id, "actions": [a.action for a in built_actions], "rationale": rationale},
        )
        if plan.status == "AWAITING_APPROVAL":
            self.record_audit(
                inc,
                AuditEventType.APPROVAL_REQUESTED,
                actor,
                f"Approval requested for plan {plan.id}",
                entity_id=plan.id,
            )
            self._notifications.notify(
                "approvals",
                f"Approval requested: {inc.id}",
                f"Plan {plan.id} awaits operator approval.",
                severity=inc.severity,
                metadata={"incident_id": inc.id, "plan_id": plan.id},
            )

        self._store.save_incident(inc)
        return plan

    def edit_plan(
        self,
        incident_id: str,
        plan_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        edit_reason: str = "",
    ) -> RecoveryPlan:
        if not actor or not actions:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor and actions are required", detail="Provide actor and actions.")
        inc = self._get_incident_or_404(incident_id)
        plan = next((p for p in inc.plans if p.id == plan_id), None)
        if plan is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Plan '{plan_id}' not found on incident '{incident_id}'",
                detail="Provide a valid plan_id.",
            )
        if plan.status == "EXECUTED":
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Cannot edit an already EXECUTED plan",
                detail="Create a new plan instead.",
            )

        new_actions: List[RecoveryAction] = []
        for idx, raw in enumerate(actions, start=1):
            lvl = RecoveryLadderLevel(str(raw.get("ladder_level", "roll_back")))
            new_actions.append(
                RecoveryAction(
                    id=str(raw.get("id", f"ACT-{idx}")),
                    ladder_level=lvl,
                    action=str(raw.get("action", "")),
                    target=str(raw.get("target", "")),
                    idempotency_key=str(raw.get("idempotency_key", f"{plan.id}-edit-{idx}")),
                    parameters=dict(raw.get("parameters", {})),
                    requires_approval=bool(raw.get("requires_approval", True)),
                    evidence_ids=list(raw.get("evidence_ids", [])),
                )
            )
        plan.actions = new_actions
        plan.edited_by = actor
        plan.edit_notes.append(edit_reason or f"Edited by {actor}")
        plan.plan_hash = compute_plan_hash(new_actions)

        self.record_audit(
            inc,
            AuditEventType.PLAN_EDITED,
            actor,
            f"Plan {plan.id} edited by {actor}: {edit_reason}",
            entity_id=plan.id,
            details={"edit_reason": edit_reason, "action_count": len(new_actions)},
        )
        self._store.save_incident(inc)
        return plan

    # -- Approvals (Approve / Reject / Escalate) -----------------------------

    def record_approval(
        self,
        incident_id: str,
        actor: str,
        decision: str,
        plan_id: Optional[str] = None,
        action_id: Optional[str] = None,
        reason: str = "",
        role: str = "operator",
    ) -> Incident:
        # 1. Field validation
        decision_norm = (decision or "").strip().lower()
        if decision_norm not in ("approve", "reject", "escalate"):
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                f"Invalid approval decision '{decision}'",
                detail="decision must be one of: approve, reject, escalate.",
            )
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        # 2. ID resolution
        inc = self._get_incident_or_404(incident_id)
        # 4. Authorisation
        if role.lower() not in APPROVER_ROLES:
            raise DomainError(
                ErrorCode.UNAUTHORIZED,
                f"Caller role '{role}' is not permitted to {decision_norm} plans",
                detail=f"Required role: one of {sorted(APPROVER_ROLES)}.",
            )

        plan = (
            next((p for p in inc.plans if p.id == plan_id), None)
            if plan_id
            else inc.active_plan
        )
        if plan is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Plan '{plan_id or 'active'}' not found on incident '{incident_id}'",
                detail="Create a plan before recording approval.",
            )
        if plan.status == "EXECUTED":
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                f"Cannot modify approval on already EXECUTED plan '{plan.id}'",
                detail="Create a new plan instead of re-approving an executed plan.",
            )

        now_iso = self._clock.now_iso()

        if decision_norm == "approve" and plan.status == "APPROVED" and not action_id:
            # Approving twice is a no-op: one decision, one audit record.
            return inc

        if decision_norm == "approve":
            if action_id:
                act = next((a for a in plan.actions if a.id == action_id), None)
                if act is None:
                    raise DomainError(ErrorCode.NOT_FOUND, f"Action '{action_id}' not found", detail="Check action_id.")
                act.approved_by = actor
                act.approved_at = now_iso
                if plan.actions and all(a.approved_by for a in plan.actions):
                    plan.approved_by = actor
                    plan.approved_at = now_iso
                    plan.status = "APPROVED"
            else:
                plan.approved_by = actor
                plan.approved_at = now_iso
                plan.status = "APPROVED"
                for act in plan.actions:
                    act.approved_by = actor
                    act.approved_at = now_iso

            if plan.safety_gates:
                updated_gates: List[Dict[str, Any]] = []
                for g in plan.safety_gates:
                    if g.get("gate") == "approval":
                        updated_gates.append(
                            {
                                **g,
                                "passed": True,
                                "status": "pass",
                                "severity": "pass",
                                "reason": f"Approved by {actor}",
                                "error_code": None,
                            }
                        )
                    else:
                        updated_gates.append(g)
                plan.safety_gates = updated_gates

            if plan.status == "APPROVED" and inc.status in (IncidentStatus.ESCALATED, IncidentStatus.PLANNING):
                # A human approved the plan: the incident is no longer escalated, it is ready to execute.
                validate_transition(inc.status, IncidentStatus.AWAITING_APPROVAL)
                inc.status = IncidentStatus.AWAITING_APPROVAL
            self.record_audit(
                inc,
                AuditEventType.APPROVAL_GRANTED,
                actor,
                f"Approval granted by {actor} for plan {plan.id}" + (f" action {action_id}" if action_id else ""),
                entity_id=action_id or plan.id,
                details={"reason": reason, "role": role},
            )
        elif decision_norm == "reject":
            plan.rejected_by = actor
            plan.rejection_reason = reason
            plan.status = "REJECTED"
            if inc.status == IncidentStatus.AWAITING_APPROVAL:
                validate_transition(inc.status, IncidentStatus.PLANNING)
                inc.status = IncidentStatus.PLANNING
            self.record_audit(
                inc,
                AuditEventType.APPROVAL_REJECTED,
                actor,
                f"Plan {plan.id} rejected by {actor}: {reason}",
                entity_id=plan.id,
                details={"reason": reason},
            )
        else:  # escalate
            plan.status = "ESCALATED"
            validate_transition(inc.status, IncidentStatus.ESCALATED)
            inc.status = IncidentStatus.ESCALATED
            self.record_audit(
                inc,
                AuditEventType.INCIDENT_ESCALATED,
                actor,
                f"Incident escalated by {actor}: {reason}",
                entity_id=inc.id,
                details={"plan_id": plan.id, "reason": reason},
            )
            self._notifications.notify(
                "escalations",
                f"Escalated: {inc.id}",
                reason or f"Escalated by {actor}",
                severity=inc.severity,
            )

        self._store.save_incident(inc)
        return inc

    # -- Execute Action (Exact Validation Order + Safety Gate + Idempotency) -

    def execute_action(
        self,
        incident_id: str,
        plan_id: str,
        action_id: str,
        actor: str,
        idempotency_key: str,
        role: str = "operator",
        dry_run: bool = False,
        changes: Sequence[ChangeRecord] = (),
        controllers: Sequence[ControllerInfo] = (),
        sync_windows: Sequence[SyncWindow] = (),
        extra_context: Optional[Dict[str, Any]] = None,
        reference_now_iso: Optional[str] = None,
    ) -> RemediationResult:
        # STEP 1: Field presence & type
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        if not idempotency_key or not idempotency_key.strip():
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "idempotency_key is required",
                detail="Every action execution requires a non-empty idempotency_key.",
            )

        # STEP 2: Identifier resolution (never substitute!)
        inc = self._get_incident_or_404(incident_id)
        plan = next((p for p in inc.plans if p.id == plan_id), None)
        if plan is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Plan '{plan_id}' not found on incident '{incident_id}'",
                detail="Check plan_id; no substitute identifier was used.",
            )
        action = next((a for a in plan.actions if a.id == action_id), None)
        if action is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Action '{action_id}' not found in plan '{plan_id}'",
                detail="Check action_id; no substitute identifier was used.",
            )

        # STEP 3: Idempotency replay check (HTTP 200, side effect NOT applied twice!)
        if idempotency_key in inc.executed_idempotency_keys and not dry_run:
            prior = inc.executed_idempotency_keys[idempotency_key]
            still_applied = getattr(self._remediation, "still_applied", None)
            if prior.get("succeeded", True) and callable(still_applied) and still_applied(action) is False:
                # The fix did land once, but a later change undid it: replaying "done" would be a lie.
                self.record_audit(
                    inc,
                    AuditEventType.ACTION_REPLAYED,
                    actor,
                    f"Replay refused for {action.id}: its fix ({prior.get('pr_url') or 'earlier change'}) was undone "
                    "by a later change. Re-run diagnosis to target the new commit.",
                    entity_id=action.id,
                    details={"idempotency_key": idempotency_key, "regressed": True},
                )
                self._store.save_incident(inc)
                raise DomainError(
                    ErrorCode.INVALID_STATE_TRANSITION,
                    "This fix was already applied once, but a later change undid it",
                    detail="Re-run diagnosis (2 · Diagnose) so the plan targets the newest commit, then approve the new plan.",
                    context={"idempotency_key": idempotency_key, "prior_pr": prior.get("pr_url")},
                )
            action.replayed_count += 1
            if prior.get("succeeded", True) and not action.executed:
                # Same side effect already happened under an earlier plan: this plan is done too.
                action.executed = True
                action.executed_at = self._clock.now_iso()
                action.execution_result = dict(prior)
                plan.status = "EXECUTED"
                if inc.status in (IncidentStatus.PLANNING, IncidentStatus.AWAITING_APPROVAL, IncidentStatus.ESCALATED, IncidentStatus.EXECUTING):
                    try:
                        validate_transition(inc.status, IncidentStatus.VERIFYING)
                        inc.status = IncidentStatus.VERIFYING
                    except DomainError:
                        pass
            self.record_audit(
                inc,
                AuditEventType.ACTION_REPLAYED,
                actor,
                f"Idempotent replay of action {action.id} (key={idempotency_key}); side effect not re-applied",
                entity_id=action.id,
                details={"idempotency_key": idempotency_key, "replay_count": action.replayed_count},
            )
            self._store.save_incident(inc)
            return RemediationResult(
                action_id=action.id,
                idempotency_key=idempotency_key,
                succeeded=bool(prior.get("succeeded", True)),
                dry_run=False,
                replayed=True,
                message=f"Replayed prior outcome: {prior.get('message', 'ok')}",
                pr_url=prior.get("pr_url"),
                commit_sha=prior.get("commit_sha"),
                details=dict(prior),
            )

        # STEP 4: Authorisation & Safety Gate Chain
        if role.lower() not in PERMITTED_OPERATOR_ROLES and actor != "auto-agent":
            raise DomainError(
                ErrorCode.UNAUTHORIZED,
                f"Caller role '{role}' is not permitted to execute actions",
                detail=f"Required role: one of {sorted(PERMITTED_OPERATOR_ROLES)}.",
            )

        # State check before execution: cannot execute on RESOLVED or REJECTED plan
        if inc.status in TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Cannot execute action on a RESOLVED incident",
                detail="Prior state retained.",
                context={"current_status": inc.status.value},
            )
        if plan.status == "REJECTED":
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                f"Plan '{plan.id}' was REJECTED and cannot be executed",
                detail="Create a new plan. Prior state retained.",
                context={"plan_status": plan.status},
            )

        gate_ctx = SafetyGateContext(
            incident=inc,
            action=action,
            actor=actor,
            now_iso=reference_now_iso or self._clock.now_iso(),
            safety_config=self._safety_config,
            agent_config=self._agent_config,
            changes=changes,
            controllers=controllers,
            sync_windows=sync_windows,
            role=role,
            dry_run=dry_run,
        )
        plan.safety_gates = evaluate_safety_gate_chain(gate_ctx)
        verdict = self._safety_gate.handle(gate_ctx)
        inc.guardrail_verdicts.append(verdict)

        if not verdict.allowed:
            self.record_audit(
                inc,
                AuditEventType.ACTION_REFUSED,
                actor,
                verdict.reason,
                entity_id=action.id,
                details={
                    "error_code": verdict.error_code.value if verdict.error_code else "REFUSED",
                    "metadata": verdict.metadata,
                    "prior_status": inc.status.value,
                },
            )
            if verdict.escalate:
                validate_transition(inc.status, IncidentStatus.ESCALATED)
                inc.status = IncidentStatus.ESCALATED
                self.record_audit(
                    inc,
                    AuditEventType.INCIDENT_ESCALATED,
                    actor,
                    f"Auto-escalated due to {verdict.error_code.value if verdict.error_code else 'safety gate'}: {verdict.reason}",
                    details=verdict.metadata,
                )
            self._store.save_incident(inc)
            raise DomainError(
                verdict.error_code or ErrorCode.APPROVAL_REQUIRED,
                verdict.reason,
                detail=f"{verdict.reason} (prior state retained: {inc.status.value})",
                context=verdict.metadata,
            )

        # STEP 5: State preconditions & execution
        if not dry_run:
            if inc.status in (IncidentStatus.PLANNING, IncidentStatus.AWAITING_APPROVAL):
                validate_transition(inc.status, IncidentStatus.EXECUTING)
                inc.status = IncidentStatus.EXECUTING

        action_to_run = RecoveryAction(
            id=action.id,
            ladder_level=action.ladder_level,
            action=action.action,
            target=action.target,
            idempotency_key=idempotency_key,
            idempotency_class=action.idempotency_class,
            parameters=dict(action.parameters),
            dry_run=dry_run,
            requires_approval=action.requires_approval,
            approved_by=action.approved_by,
            approved_at=action.approved_at,
            compensation_action=action.compensation_action,
            evidence_ids=list(action.evidence_ids),
        )

        exec_ctx: Dict[str, Any] = {
            "incident_id": inc.id,
            "plan_id": plan.id,
            "annotations": gate_ctx.annotations,
        }
        if extra_context:
            exec_ctx.update(extra_context)
        result = self._remediation.execute_action(
            action_to_run,
            context=exec_ctx,
        )

        if not dry_run:
            if result.reverted_by_controller:
                # Controller fought back (Scenario G / gitops-flux-slow) -> compensate & escalate
                self._remediation.compensate_action(action_to_run, context={"incident_id": inc.id})
                self.record_audit(
                    inc,
                    AuditEventType.SAGA_COMPENSATED,
                    actor,
                    f"Compensated action {action.id} after controller revert",
                    entity_id=action.id,
                )
                validate_transition(inc.status, IncidentStatus.ESCALATED)
                inc.status = IncidentStatus.ESCALATED
                self.record_audit(
                    inc,
                    AuditEventType.INCIDENT_ESCALATED,
                    actor,
                    "Escalated after GitOps controller reverted remediation",
                    entity_id=inc.id,
                )
            elif not result.succeeded:
                # Remediation failed (Scenario H) -> no infinite retry, escalate with full evidence bundle.
                # The failed outcome is bound to its idempotency key, so resubmitting the same key
                # replays the failure instead of running the side effect again.
                inc.executed_idempotency_keys[idempotency_key] = {
                    "succeeded": False,
                    "message": result.message,
                    "pr_url": result.pr_url,
                    "commit_sha": result.commit_sha,
                }
                validate_transition(inc.status, IncidentStatus.ESCALATED)
                inc.status = IncidentStatus.ESCALATED
                self.record_audit(
                    inc,
                    AuditEventType.INCIDENT_ESCALATED,
                    actor,
                    f"Remediation action {action.id} failed ({result.message}); escalating with evidence bundle (no infinite retry)",
                    entity_id=inc.id,
                )
                self._notifications.notify(
                    "escalations",
                    f"Remediation failed: {inc.id}",
                    result.message,
                    severity=inc.severity,
                )
            else:
                action.executed = True
                action.executed_at = self._clock.now_iso()
                action.execution_result = {
                    "succeeded": result.succeeded,
                    "message": result.message,
                    "pr_url": result.pr_url,
                    "commit_sha": result.commit_sha,
                }
                inc.executed_idempotency_keys[idempotency_key] = dict(action.execution_result)
                plan.status = "EXECUTED"
                validate_transition(inc.status, IncidentStatus.VERIFYING)
                inc.status = IncidentStatus.VERIFYING
                self.record_audit(
                    inc,
                    AuditEventType.ACTION_EXECUTED,
                    actor,
                    f"Executed action {action.action} on {action.target} (key={idempotency_key})",
                    entity_id=action.id,
                    details=action.execution_result,
                )

            self._store.save_incident(inc)

        return result

    # -- Verification (cause_removed + symptom_resolved) ---------------------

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
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        inc = self._get_incident_or_404(incident_id)
        if inc.status in TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_STATE_TRANSITION,
                "Incident is already RESOLVED",
                detail="Prior state retained.",
            )

        now_iso = self._clock.now_iso()
        verified = bool(cause_removed and symptom_resolved)
        recommended_next = ""

        if cause_removed:
            self.record_audit(
                inc,
                AuditEventType.CAUSE_REMOVED,
                actor,
                f"Root cause verified removed by {actor}",
                details={"post_error_rate": post_error_rate, "notes": notes},
            )
        if symptom_resolved:
            self.record_audit(
                inc,
                AuditEventType.SYMPTOM_RESOLVED,
                actor,
                f"User-visible symptom verified resolved by {actor}",
                details={"post_error_rate": post_error_rate, "post_burn_rate": post_burn_rate},
            )

        # Scenario M: Cause removed, symptom persists (e.g. retry storm sustaining overload)
        if cause_removed and not symptom_resolved:
            recommended_next = (
                "Cause removed, symptom persists: propose held load-shedding / circuit_break step "
                "for operator approval; do not re-run revert loop."
            )
            if inc.status != IncidentStatus.PLANNING:
                validate_transition(inc.status, IncidentStatus.PLANNING)
                inc.status = IncidentStatus.PLANNING
        elif not cause_removed:
            recommended_next = "Cause not removed: return to planning or escalate."
            if inc.status != IncidentStatus.PLANNING:
                validate_transition(inc.status, IncidentStatus.PLANNING)
                inc.status = IncidentStatus.PLANNING
        else:
            if inc.status != IncidentStatus.VERIFYING:
                validate_transition(inc.status, IncidentStatus.VERIFYING)
                inc.status = IncidentStatus.VERIFYING

        ver = VerificationResult(
            verified=verified,
            cause_removed=cause_removed,
            symptom_resolved=symptom_resolved,
            actor=actor,
            recorded_at=now_iso,
            post_error_rate=post_error_rate,
            post_burn_rate=post_burn_rate,
            notes=notes or recommended_next,
            recommended_next_step=recommended_next,
        )
        inc.verifications.append(ver)
        self.record_audit(
            inc,
            AuditEventType.VERIFICATION_RECORDED,
            actor,
            f"Verification recorded: cause_removed={cause_removed}, symptom_resolved={symptom_resolved}",
            details={
                "verified": verified,
                "cause_removed": cause_removed,
                "symptom_resolved": symptom_resolved,
                "recommended_next_step": recommended_next,
            },
        )
        self._store.save_incident(inc)
        return ver

    # -- Human-Only Dismissal (no remediation; history kept) -----------------

    def dismiss_incident(self, incident_id: str, actor: str, reason: str, is_human: bool = True) -> Incident:
        """End an incident without remediation (false alarm, duplicate, test). Human only.

        Nothing is deleted: the incident, its plans, trajectory and audit events stay in the
        store and the event history; it simply leaves the active views.
        """
        if not is_human:
            raise DomainError(ErrorCode.UNAUTHORIZED, "Only a human operator can dismiss an incident.")
        if not reason or not reason.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "A reason is required to dismiss an incident.")
        inc = self._get_incident_or_404(incident_id)
        validate_transition(inc.status, IncidentStatus.DISMISSED)
        prior = inc.status
        inc.status = IncidentStatus.DISMISSED
        inc.closed_by = actor
        inc.closed_at = self._clock.now_iso()
        inc.closure_summary = f"Dismissed: {reason.strip()}"
        self.record_audit(
            inc,
            AuditEventType.INCIDENT_DISMISSED,
            actor,
            f"Incident dismissed by {actor}: {reason.strip()}",
            details={"prior_status": prior.value, "reason": reason.strip()},
        )
        self._store.save_incident(inc)
        return inc

    # -- Human-Only Closure (Refuses Without Verification) -------------------

    def close_incident(
        self,
        incident_id: str,
        actor: str,
        summary: str = "",
        is_human: bool = True,
    ) -> Incident:
        if not actor or not actor.strip():
            raise DomainError(ErrorCode.VALIDATION_ERROR, "actor is required", detail="Provide actor.")
        inc = self._get_incident_or_404(incident_id)

        # Human-only closure enforcement
        if not is_human or actor.lower() in ("auto-agent", "agent", "system", "bot"):
            raise DomainError(
                ErrorCode.UNAUTHORIZED,
                "Only a human operator may close an incident",
                detail="Automated agents cannot close incidents; assign to an on-call human operator.",
                context={"actor": actor},
            )

        # Refuse closure without recorded passing verification (409 CLOSURE_WITHOUT_VERIFICATION)
        if not inc.has_passed_verification:
            raise DomainError(
                ErrorCode.CLOSURE_WITHOUT_VERIFICATION,
                "Cannot close incident without a recorded verification (cause_removed and symptom_resolved)",
                detail="Record a passing verification via POST /incidents/{id}/verification first. Prior state retained.",
                context={"incident_id": inc.id, "current_status": inc.status.value},
            )

        validate_transition(inc.status, IncidentStatus.RESOLVED)
        now_iso = self._clock.now_iso()
        inc.status = IncidentStatus.RESOLVED
        inc.closed_at = now_iso
        inc.closed_by = actor
        inc.closure_summary = summary or "Verified recovery and closed by human operator."
        inc.budget_consumed_at_closure = (
            inc.slo_evaluation.error_budget_consumed_fraction if inc.slo_evaluation else 0.0
        )

        self.record_audit(
            inc,
            AuditEventType.INCIDENT_CLOSED,
            actor,
            f"Incident closed by {actor}; budget_consumed={inc.budget_consumed_at_closure:.6f}",
            details={
                "summary": inc.closure_summary,
                "budget_consumed_fraction": inc.budget_consumed_at_closure,
            },
        )
        self._store.save_incident(inc)
        return inc
