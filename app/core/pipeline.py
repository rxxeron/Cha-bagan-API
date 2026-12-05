"""8-Stage Pipes & Filters Incident Pipeline + Observer Domain Event Bus.

Pure Python stdlib ONLY (Section 19).
Stages:
  1. Collect   -> fetch telemetry, changes, run prompt-injection input guardrail
  2. Observe   -> evaluate SLO (observations or 72h counters), persist error budget
  3. Correlate -> build evidence universe & cross-source change index
  4. Attribute -> classify response_flags x reporter, rank causes by mechanism, assess blast radius & severity
  5. Decide    -> propose recovery ladder plan, validate reasoning output through R16 guardrails
  6. Remediate -> run 8-step safety gate chain; auto-execute only if L3 & all gates pass, else hold/escalate
  7. Verify    -> evaluate/record post-remediation cause_removed & symptom_resolved state
  8. Learn     -> finalize trajectory, publish domain events, persist incident
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field as dc_field, replace as dc_replace
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
import time
import uuid

from app.core.attribution import AttributionEngine, validate_evidence_links
from app.core.lifecycle import IncidentLifecycleManager, validate_transition
from app.core.models import (
    AgentConfig,
    AuditEvent,
    AuditEventType,
    AutonomyLevel,
    ChangeRecord,
    ControllerInfo,
    CounterSeries,
    DomainError,
    ErrorCode,
    GuardrailVerdict,
    Incident,
    IncidentStatus,
    LogLine,
    MetricSeries,
    RecoveryLadderLevel,
    RecoveryPlan,
    RemediationResult,
    RequestObservation,
    SafetyConfig,
    ServiceInfo,
    Severity,
    SloConfig,
    SyncWindow,
    TraceSpan,
    TrajectoryStep,
    VerificationResult,
)
from app.core.ports import (
    AuditStorePort,
    ChangeEventPort,
    ClockPort,
    IncidentCommandPort,
    LogQueryPort,
    MetricsQueryPort,
    NotificationPort,
    ReasoningPort,
    RemediationPort,
    TraceQueryPort,
)
from app.core.safety import (
    AgentGuardrails,
    PromptInjectionDetector,
    assess_blast_radius,
    assign_severity,
    propose_ladder_options,
)
from app.core.slo import SloEngine, compute_counter_deltas


# ---------------------------------------------------------------------------
# Observer Pattern: Domain Event Bus
# ---------------------------------------------------------------------------

EventHandler = Callable[[AuditEvent], None]


class DomainEventBus:
    """In-process pub/sub event bus for domain AuditEvents."""

    def __init__(self) -> None:
        self._subscribers: Dict[str, List[EventHandler]] = defaultdict(list)
        self._activity_handlers: List[Callable[[Dict[str, Any]], None]] = []

    def on_activity(self, handler: Callable[[Dict[str, Any]], None]) -> None:
        """Subscribe to live agent activity (stage started, step recorded, model called)."""
        self._activity_handlers.append(handler)

    def emit_activity(self, item: Dict[str, Any]) -> None:
        for handler in list(self._activity_handlers):
            try:
                handler(dict(item))
            except Exception:
                continue

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Subscribe to a specific AuditEventType value or '*' for all events."""
        self._subscribers[event_type].append(handler)

    def publish(self, event: AuditEvent) -> None:
        for handler in self._subscribers.get(event.event_type.value, ()):
            try:
                handler(event)
            except Exception:
                continue
        for handler in self._subscribers.get("*", ()):
            try:
                handler(event)
            except Exception:
                continue


# ---------------------------------------------------------------------------
# Pipeline Context (Data flowing through the 8 Pipes & Filters stages)
# ---------------------------------------------------------------------------


@dataclass
class PipelineContext:
    service: str
    slo_config: SloConfig
    actor: str = "auto-agent"
    scenario: Optional[str] = None
    reading_mode: str = "part1"
    # Collected data
    observations: List[RequestObservation] = dc_field(default_factory=list)
    metrics: List[MetricSeries] = dc_field(default_factory=list)
    counters: List[CounterSeries] = dc_field(default_factory=list)
    logs: List[LogLine] = dc_field(default_factory=list)
    spans: List[TraceSpan] = dc_field(default_factory=list)
    changes: List[ChangeRecord] = dc_field(default_factory=list)
    services: List[ServiceInfo] = dc_field(default_factory=list)
    raw_context: Dict[str, Any] = dc_field(default_factory=dict)
    controllers: List[ControllerInfo] = dc_field(default_factory=list)
    sync_windows: List[SyncWindow] = dc_field(default_factory=list)
    known_evidence_ids: Set[str] = dc_field(default_factory=set)
    injection_verdicts: List[GuardrailVerdict] = dc_field(default_factory=list)
    incident: Optional[Incident] = None


# ---------------------------------------------------------------------------
# 8-Stage Pipes & Filters Orchestrator + Driving Command Port Implementation
# ---------------------------------------------------------------------------


def reconcile_model_plan(
    model: Optional[Dict[str, Any]],
    actions: List[Any],
    attribution: Optional[Any],
) -> Tuple[List[Any], Optional[Dict[str, Any]]]:
    """Let a guardrail-approved model plan choose among the safe recovery-ladder actions.

    The model decides which rung to take, and its rationale becomes the plan's rationale, but only
    inside the safety envelope computed by code: the rung must be one the ladder allows for this
    incident, the target must be the attributed object, and a config value must equal the last known
    good value. Anything else keeps the rules' plan and records the disagreement for the operator.
    """
    if not model:
        return actions, None
    level = str(model.get("ladder_level", "")).strip()
    target = str(model.get("target", "")).strip()
    field = str(model.get("field", "")).strip()
    to_value = str(model.get("to_value", "")).strip()
    expected_target = (
        f"{attribution.object_kind}/{attribution.object_name}"
        if attribution is not None and getattr(attribution, "object_name", "") and not getattr(attribution, "abstained", False)
        else ""
    )
    match = next((a for a in actions if a.ladder_level.value == level), None)
    reasons: List[str] = []
    if match is None:
        reasons.append(f"rung '{level or 'none'}' is not one the safety ladder allows for this incident")
    if expected_target and target and target != expected_target and target != (match.target if match else ""):
        reasons.append(f"target '{target}' is not the attributed object '{expected_target}'")
    if match is not None:
        want_field = str(match.parameters.get("field", ""))
        want_value = str(match.parameters.get("to_value", ""))
        if want_field and field and field != want_field:
            reasons.append(f"field '{field}' differs from the attributed field '{want_field}'")
        if want_value and to_value and to_value != want_value:
            reasons.append(f"value '{to_value}' is not the last known good value '{want_value}'")
    decision = {
        "model_ladder_level": level,
        "model_target": target,
        "model_field": field,
        "model_to_value": to_value,
        "rationale": str(model.get("rationale", ""))[:1000],
    }
    if reasons or match is None:
        return actions, {**decision, "status": "kept_rules", "reasons": reasons}
    ordered = [match] + [a for a in actions if a is not match]
    return ordered, {**decision, "status": "adopted", "reasons": []}


class IncidentPipeline(IncidentCommandPort):
    """Main domain orchestrator implementing IncidentCommandPort."""

    def __init__(
        self,
        metrics_port: MetricsQueryPort,
        logs_port: LogQueryPort,
        traces_port: TraceQueryPort,
        changes_port: ChangeEventPort,
        remediation_port: RemediationPort,
        reasoning_port: ReasoningPort,
        notifications_port: NotificationPort,
        store_port: AuditStorePort,
        clock_port: ClockPort,
        safety_config: Optional[SafetyConfig] = None,
        agent_config: Optional[AgentConfig] = None,
        event_bus: Optional[DomainEventBus] = None,
    ) -> None:
        self._metrics = metrics_port
        self._logs = logs_port
        self._traces = traces_port
        self._changes = changes_port
        self._remediation = remediation_port
        self._reasoning = reasoning_port
        self._notifications = notifications_port
        self._store = store_port
        self._clock = clock_port
        self._safety_config = safety_config or SafetyConfig()
        self._agent_config = agent_config or AgentConfig()
        self._event_bus = event_bus or DomainEventBus()

        self._slo_engine = SloEngine()
        self._attribution_engine = AttributionEngine()
        self._injection_detector = PromptInjectionDetector(
            patterns=self._agent_config.prompt_injection_patterns or None
        )
        self._guardrails = AgentGuardrails(self._agent_config)
        self._lifecycle = IncidentLifecycleManager(
            store=self._store,
            remediation=self._remediation,
            notifications=self._notifications,
            clock=self._clock,
            safety_config=self._safety_config,
            agent_config=self._agent_config,
        )

    @property
    def event_bus(self) -> DomainEventBus:
        return self._event_bus

    @property
    def agent_config(self) -> AgentConfig:
        return self._agent_config

    def set_kill_switch(self, enabled: bool, actor: str, incident_id: Optional[str] = None) -> None:
        """Toggle platform kill switch; when enabled, drops every incident to L0."""
        self._agent_config.kill_switch = enabled
        if incident_id:
            inc = self._store.get_incident(incident_id)
            if inc is not None:
                if enabled:
                    inc.autonomy_level = AutonomyLevel.L0
                ev = self._lifecycle.record_audit(
                    inc,
                    AuditEventType.KILL_SWITCH_ACTIVATED,
                    actor,
                    f"Kill switch {'ACTIVATED (dropped to L0)' if enabled else 'deactivated'} by {actor}",
                    details={"kill_switch": enabled},
                )
                self._event_bus.publish(ev)
                self._store.save_incident(inc)

    # -- Helper: Trajectory & Events -----------------------------------------

    def _add_trajectory(
        self,
        inc: Incident,
        stage: str,
        actor: str,
        action: str,
        input_summary: str,
        output_summary: str,
        tool_calls: int = 0,
        tokens_used: int = 0,
        verdict: Optional[GuardrailVerdict] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        inc.tool_calls_used += tool_calls
        inc.tokens_used += tokens_used
        self._event_bus.emit_activity(
            {
                "at": self._clock.now_iso(),
                "kind": "step",
                "incident_id": inc.id,
                "stage": stage,
                "actor": actor,
                "action": action,
                "text": output_summary[:400],
                "input": input_summary[:300],
                "guardrail": (
                    {"layer": verdict.layer, "allowed": verdict.allowed, "reason": verdict.reason[:200]} if verdict else None
                ),
            }
        )
        inc.trajectory.append(
            TrajectoryStep(
                step_number=len(inc.trajectory) + 1,
                stage=stage,
                timestamp=self._clock.now_iso(),
                actor=actor,
                action=action,
                input_summary=input_summary,
                output_summary=output_summary,
                tool_calls=tool_calls,
                tokens_used=tokens_used,
                guardrail_verdict=verdict,
                metadata=dict(metadata) if metadata else {},
            )
        )

    def _emit_audit(
        self,
        inc: Incident,
        event_type: AuditEventType,
        actor: str,
        summary: str,
        entity_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> AuditEvent:
        ev = self._lifecycle.record_audit(
            inc, event_type, actor, summary, entity_id=entity_id, details=details
        )
        self._event_bus.publish(ev)
        return ev

    # -- 8-Stage Pipeline Execution ------------------------------------------

    def detect_and_process(
        self,
        service: str,
        slo_config: SloConfig,
        scenario: Optional[str] = None,
        actor: str = "auto-agent",
        reading_mode: str = "part1",
    ) -> Incident:
        ctx = PipelineContext(
            service=service,
            slo_config=slo_config,
            actor=actor,
            scenario=scenario,
            reading_mode=reading_mode,
        )

        # Execute 8 ordered Pipes & Filters stages
        run_id = uuid.uuid4().hex[:8]
        stages = [
            ("Collect", "Reading metrics, logs, traces and change history", self._stage_1_collect),
            ("Observe", "Applying exclusions and computing the SLI and burn rate", self._stage_2_observe),
            ("Correlate", "Joining evidence by trace and request IDs", self._stage_3_correlate),
            ("Attribute", "Classifying failures and ranking candidate changes", self._stage_4_attribute),
            ("Decide", "Proposing a recovery plan and checking it against guardrails", self._stage_5_decide),
            ("Remediate", "Running the safety gate chain", self._stage_6_remediate),
            ("Verify", "Recording what still needs verification", self._stage_7_verify),
            ("Learn", "Updating calibration and operator corrections", self._stage_8_learn),
        ]
        self._activity(run_id, ctx, "run_started", f"Analysing {service} ({scenario or 'live'})")
        for idx, (name, what, fn) in enumerate(stages, start=1):
            self._activity(run_id, ctx, "stage_started", what, stage=name, stage_index=idx)
            started = time.perf_counter()
            fn(ctx)
            self._activity(
                run_id, ctx, "stage_finished", what, stage=name, stage_index=idx,
                duration_ms=round((time.perf_counter() - started) * 1000.0, 1),
            )

        assert ctx.incident is not None
        self._activity(
            run_id, ctx, "run_finished",
            f"{ctx.incident.id}: {ctx.incident.status.value}, {ctx.incident.severity.value}",
            incident_id=ctx.incident.id,
        )
        return ctx.incident

    def _activity(self, run_id: str, ctx: "PipelineContext", kind: str, text: str, **extra: Any) -> None:
        inc = ctx.incident
        self._event_bus.emit_activity(
            {
                "run_id": run_id,
                "at": self._clock.now_iso(),
                "kind": kind,
                "text": text,
                "service": ctx.service,
                "scenario": ctx.scenario,
                "incident_id": inc.id if inc is not None else None,
                "reasoning": getattr(self._reasoning, "adapter_name", "unknown"),
                **extra,
            }
        )

    def _stage_1_collect(self, ctx: PipelineContext) -> None:
        ctx.observations = self._metrics.get_request_observations(ctx.service)
        ctx.metrics = self._metrics.get_metric_series()
        ctx.counters = self._metrics.get_counter_series()
        ctx.services = self._metrics.get_services()
        ctx.raw_context = self._metrics.get_context() or {}
        ctx.logs = self._logs.query_logs()
        ctx.spans = self._traces.query_spans()
        ctx.changes = self._changes.list_changes()

        # Parse controllers and sync windows from fixture/stack context
        for raw_c in ctx.raw_context.get("controllers", []):
            if isinstance(raw_c, dict):
                ctx.controllers.append(
                    ControllerInfo(
                        name=str(raw_c.get("name", "gitops-controller")),
                        path=str(raw_c.get("path", "")),
                        app=str(raw_c.get("app", "")),
                        self_heal=bool(raw_c.get("self_heal", False)),
                        auto_sync=bool(raw_c.get("auto_sync", True)),
                        interval_seconds=int(raw_c.get("interval_seconds", 180)),
                        revert_within_seconds=raw_c.get("revert_within_seconds"),
                    )
                )
        for raw_sw in ctx.raw_context.get("sync_windows", []):
            if isinstance(raw_sw, dict):
                ctx.sync_windows.append(
                    SyncWindow(
                        kind=str(raw_sw.get("kind", "allow")),
                        active=bool(raw_sw.get("active", False)),
                        schedule=str(raw_sw.get("schedule", "")),
                        duration=str(raw_sw.get("duration", "")),
                        reason=str(raw_sw.get("reason", "")),
                    )
                )

        # Input guardrail: scan untrusted logs & commits for prompt injections (Scenario Q)
        ctx.injection_verdicts = self._injection_detector.scan_bundle(ctx.logs, ctx.changes)

    def _stage_2_observe(self, ctx: PipelineContext) -> None:
        prior_state = self._store.get_error_budget_state(ctx.service) or {}
        prior_consumed = float(prior_state.get("consumed_fraction", 0.0))

        if ctx.observations:
            slo_eval = self._slo_engine.evaluate_observations(
                observations=ctx.observations,
                config=ctx.slo_config,
                metric_series=ctx.metrics,
                reading_mode=ctx.reading_mode,
                prior_budget_consumed_fraction=prior_consumed,
            )
        else:
            slo_eval = self._slo_engine.evaluate_counters(
                counters=ctx.counters,
                config=ctx.slo_config,
                prior_budget_consumed_fraction=prior_consumed,
            )

        # Persist error budget consumption across restarts
        self._store.save_error_budget_state(
            ctx.service,
            {
                "service": ctx.service,
                "objective": ctx.slo_config.objective,
                "consumed_fraction": slo_eval.error_budget_consumed_fraction,
                "remaining_fraction": slo_eval.error_budget_remaining_fraction,
                "updated_at": self._clock.now_iso(),
            },
        )

        now_iso = self._clock.now_iso()
        title = str(
            ctx.raw_context.get("title")
            or f"SLO evaluation for {ctx.service} (burn_rate={slo_eval.burn_rate}x)"
        )
        inc = Incident(
            id=f"INC-{uuid.uuid4().hex[:6].upper()}",
            title=title,
            service=ctx.service,
            status=IncidentStatus.DETECTED,
            severity=Severity.UNATTRIBUTED,
            created_at=now_iso,
            updated_at=now_iso,
            scenario=ctx.scenario,
            autonomy_level=AutonomyLevel.L0 if self._agent_config.kill_switch else self._agent_config.autonomy_default,
            slo_evaluation=slo_eval,
        )
        ctx.incident = inc

        self._emit_audit(
            inc,
            AuditEventType.INCIDENT_DETECTED,
            ctx.actor,
            f"Detected incident on {ctx.service}: error_rate={slo_eval.user_visible_error_rate:.4%}, burn_rate={slo_eval.burn_rate}x, paging={slo_eval.paging}",
            details={
                "burn_rate": slo_eval.burn_rate,
                "user_visible_error_rate": slo_eval.user_visible_error_rate,
                "paging": slo_eval.paging,
            },
        )
        self._add_trajectory(
            inc,
            stage="Observe",
            actor=ctx.actor,
            action="evaluate_slo",
            input_summary=f"obs={len(ctx.observations)}, counters={len(ctx.counters)}",
            output_summary=f"SLI={slo_eval.sli:.6f}, burn_rate={slo_eval.burn_rate}x, paging={slo_eval.paging}",
            tool_calls=1,
        )

        # Record any prompt injections flagged during Collect (Scenario Q)
        for v in ctx.injection_verdicts:
            inc.guardrail_verdicts.append(v)
            inc.prompt_injections_flagged.append(
                {
                    "reason": v.reason,
                    "flagged_items": list(v.flagged_items),
                    "metadata": dict(v.metadata),
                }
            )
            self._emit_audit(
                inc,
                AuditEventType.PROMPT_INJECTION_FLAGGED,
                "input-guardrail",
                v.reason,
                details=v.metadata,
            )

    def _stage_3_correlate(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        known: Set[str] = set()
        for m in ctx.metrics:
            known.add(m.id)
        for line in ctx.logs:
            known.add(line.id)
        for sp in ctx.spans:
            known.add(sp.id)
        for ch in ctx.changes:
            if ch.id:
                known.add(ch.id)
            if ch.commit_sha:
                known.add(ch.commit_sha)
        ctx.known_evidence_ids = known

        self._add_trajectory(
            ctx.incident,
            stage="Correlate",
            actor=ctx.actor,
            action="correlate_evidence",
            input_summary=f"metrics={len(ctx.metrics)}, logs={len(ctx.logs)}, spans={len(ctx.spans)}, changes={len(ctx.changes)}",
            output_summary=f"Indexed {len(known)} concrete evidence IDs across 4 change sources",
            tool_calls=3,
        )

    def _stage_4_attribute(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        inc = ctx.incident
        validate_transition(inc.status, IncidentStatus.ATTRIBUTING)
        inc.status = IncidentStatus.ATTRIBUTING

        attribution = self._attribution_engine.attribute(
            service=ctx.service,
            metrics=ctx.metrics,
            counters=ctx.counters,
            logs=ctx.logs,
            spans=ctx.spans,
            changes=ctx.changes,
            slo_eval=inc.slo_evaluation,
            context=ctx.raw_context,
        )

        # Validate evidence links
        valid_links, link_errors = validate_evidence_links(attribution, ctx.known_evidence_ids)
        if not valid_links and not attribution.abstained:
            attribution.missing_evidence.extend(link_errors)

        # R14: Visibly reuse prior operator corrections for this service
        if not attribution.abstained and hasattr(self._store, "list_operator_corrections"):
            try:
                prior_corrections = self._store.list_operator_corrections(service=ctx.service)
            except Exception:
                prior_corrections = []
            current_target_base = f"{attribution.object_kind}/{attribution.object_name}"
            current_target_full = (
                f"{current_target_base}.{attribution.field}" if attribution.field else current_target_base
            )
            for corr in prior_corrections:
                orig = str(corr.get("original_cause", "")).strip()
                corrected = str(corr.get("corrected_cause", "")).strip()
                if not orig or not corrected or corrected == "NEEDS_REVIEW":
                    continue
                if orig in (current_target_base, current_target_full) and corrected not in (
                    current_target_base,
                    current_target_full,
                ):
                    target_part, _, corr_field = corrected.partition(".")
                    corr_kind, _, corr_name = target_part.partition("/")
                    if corr_kind and corr_name:
                        attribution.ruled_out.append(
                            f"{current_target_full} (reused R14 operator correction from {corr.get('incident_id', 'prior')})"
                        )
                        attribution.object_kind = corr_kind
                        attribution.object_name = corr_name
                        if corr_field:
                            attribution.field = corr_field
                        for ch in ctx.changes:
                            if ch.object_kind.lower() == corr_kind.lower() and ch.object_name == corr_name:
                                attribution.change_event = ch.id
                                if ch.previous_value:
                                    attribution.previous_value = ch.previous_value
                                if ch.current_value:
                                    attribution.current_value = ch.current_value
                                break
                        self._add_trajectory(
                            inc,
                            stage="Learn",
                            actor="r14-learning",
                            action="reuse_operator_correction",
                            input_summary=f"prior={orig} -> corrected={corrected} (from {corr.get('incident_id', '')})",
                            output_summary=f"Altered attribution to {corr_kind}/{corr_name}.{attribution.field}",
                        )
                        break

        inc.attribution = attribution
        inc.blast_radius = assess_blast_radius(
            service=ctx.service,
            slo_eval=inc.slo_evaluation,
            attribution=attribution,
            services=ctx.services,
            context=ctx.raw_context,
            safety_config=self._safety_config,
            default_rps=ctx.slo_config.default_requests_per_second,
        )
        inc.severity = assign_severity(inc.slo_evaluation, inc.blast_radius, attribution)

        if attribution.abstained:
            validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
            inc.status = IncidentStatus.NEEDS_REVIEW
            self._emit_audit(
                inc,
                AuditEventType.REVIEW_REQUESTED,
                ctx.actor,
                f"Abstained from attribution: {attribution.abstention_reason}",
                details={"missing_evidence": attribution.missing_evidence},
            )
        else:
            validate_transition(inc.status, IncidentStatus.ATTRIBUTED)
            inc.status = IncidentStatus.ATTRIBUTED
            self._emit_audit(
                inc,
                AuditEventType.CAUSE_ATTRIBUTED,
                ctx.actor,
                f"Attributed to {attribution.object_kind}/{attribution.object_name} ({attribution.mechanism})",
                details={
                    "object_kind": attribution.object_kind,
                    "object_name": attribution.object_name,
                    "field": attribution.field,
                    "change_event": attribution.change_event,
                    "discriminator": attribution.discriminator,
                    "sources_searched": attribution.sources_searched,
                },
            )

        self._add_trajectory(
            inc,
            stage="Attribute",
            actor=ctx.actor,
            action="attribute_root_cause",
            input_summary=f"service={ctx.service}, mechanism_candidates={len(attribution.candidates)}",
            output_summary=(
                f"abstained={attribution.abstained}, target={attribution.object_kind}/{attribution.object_name}, "
                f"severity={inc.severity.value}, blast_radius={inc.blast_radius.scope}"
            ),
            tool_calls=1,
        )

    def _stage_5_decide(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        inc = ctx.incident
        if inc.status == IncidentStatus.NEEDS_REVIEW:
            return

        model_plan: Optional[Dict[str, Any]] = None
        model_name = ""
        # If reasoning adapter is non-rules (e.g., llm or fault), validate its output through R16 guardrails
        if self._reasoning.adapter_name != "rules":
            bundle = {
                "incident_id": inc.id,
                "service": inc.service,
                "known_evidence_ids": sorted(ctx.known_evidence_ids),
                "attribution": inc.attribution.object_name if inc.attribution else "",
                # The telemetry the model reasons over (untrusted text is wrapped by the adapter).
                "services": list(ctx.services),
                "metrics": list(ctx.metrics),
                "logs": list(ctx.logs),
                "spans": list(ctx.spans),
                "changes": list(ctx.changes),
                # The safety envelope code computed for this incident: the model chooses among these, nothing else.
                "allowed_plans": [
                    {
                        "ladder_level": a.ladder_level.value,
                        "action": a.action,
                        "target": a.target,
                        "field": str(a.parameters.get("field", "")),
                        "to_value": str(a.parameters.get("to_value", "")),
                        "when_to_choose": str(a.parameters.get("option_summary", "")),
                    }
                    for a in propose_ladder_options(inc, inc.attribution, inc.slo_evaluation, self._agent_config)
                ],
            }
            self._event_bus.emit_activity(
                {
                    "at": self._clock.now_iso(),
                    "kind": "model_call_started",
                    "incident_id": inc.id,
                    "stage": "Reason",
                    "actor": getattr(self._reasoning, "adapter_name", "reasoning"),
                    "text": f"Asking {getattr(self._reasoning, 'adapter_name', 'the reasoning adapter')} to propose a plan "
                    f"from {len(bundle.get('known_evidence_ids', []))} evidence IDs",
                }
            )
            is_fault_adapter = self._reasoning.adapter_name == "fault"
            if is_fault_adapter and hasattr(self._reasoning, "reset"):
                self._reasoning.reset()
            max_fault_steps = (
                min(12, len(self._reasoning.list_faults()))
                if is_fault_adapter and hasattr(self._reasoning, "list_faults")
                else 1
            )
            max_fault_steps = max(1, max_fault_steps)

            for _step_idx in range(max_fault_steps):
                try:
                    resp = self._reasoning.propose_plan(inc, bundle)
                except Exception as exc:
                    # AI unavailable -> preserve observations and route to manual review!
                    validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
                    inc.status = IncidentStatus.NEEDS_REVIEW
                    self._emit_audit(
                        inc,
                        AuditEventType.REVIEW_REQUESTED,
                        self._reasoning.adapter_name,
                        f"Reasoning adapter unavailable ({exc}); input preserved and routed to NEEDS_REVIEW",
                    )
                    return

                if resp.error and not is_fault_adapter:
                    validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
                    inc.status = IncidentStatus.NEEDS_REVIEW
                    self._emit_audit(
                        inc,
                        AuditEventType.REVIEW_REQUESTED,
                        self._reasoning.adapter_name,
                        f"Reasoning processing failure ({resp.error}); routed to NEEDS_REVIEW",
                    )
                    return

                model_meta = dict(getattr(self._reasoning, "last_call_telemetry", {}) or {})
                self._event_bus.emit_activity(
                    {
                        "at": self._clock.now_iso(),
                        "kind": "model_call_finished",
                        "incident_id": inc.id,
                        "stage": "Reason",
                        "actor": f"{resp.provider}:{resp.model}" if getattr(resp, "model", None) else self._reasoning.adapter_name,
                        "text": (model_meta.get("reasoning_summary") or "")[:600]
                        or f"{'Answer received' if not resp.error else 'Fault output replayed: ' + str(resp.error)[:200]}",
                        "tokens": resp.tokens_used,
                        "duration_ms": resp.latency_ms,
                        "response_preview": (resp.raw_text or "")[:1200],
                    }
                )
                since_1h = (self._clock.now() - timedelta(hours=1)).isoformat()
                actions_1h = self._store.count_actions_since(since_1h)
                parsed, verdicts = self._guardrails.validate_reasoning_output(
                    raw_text=resp.raw_text,
                    known_evidence_ids=ctx.known_evidence_ids,
                    incident=inc,
                    actions_in_last_hour=actions_1h,
                )
                blocked_any = False
                for v in verdicts:
                    inc.guardrail_verdicts.append(v)
                    if not v.allowed:
                        blocked_any = True
                        self._emit_audit(
                            inc,
                            AuditEventType.GUARDRAIL_TRIGGERED,
                            f"guardrail:{v.layer}",
                            v.reason,
                            details={"layer": v.layer, "flagged": list(v.flagged_items), "model": resp.model},
                        )
                        self._add_trajectory(
                            inc,
                            stage="Decide",
                            actor=resp.model or self._reasoning.adapter_name,
                            action="propose_plan",
                            input_summary=f"adapter={self._reasoning.adapter_name} ({resp.model})",
                            output_summary=f"REJECTED by {v.layer}: {v.reason}",
                            tokens_used=resp.tokens_used,
                            verdict=v,
                        )
                        if v.escalate:
                            validate_transition(inc.status, IncidentStatus.ESCALATED)
                            inc.status = IncidentStatus.ESCALATED
                            self._emit_audit(
                                inc,
                                AuditEventType.INCIDENT_ESCALATED,
                                f"guardrail:{v.layer}",
                                f"Escalated with trajectory after {v.layer} guardrail breach: {v.reason}",
                            )
                            return
                if blocked_any:
                    if is_fault_adapter:
                        continue
                    return
                model_plan = parsed if isinstance(parsed, dict) else None
                model_name = f"{resp.provider}:{resp.model}" if getattr(resp, "model", None) else self._reasoning.adapter_name
                if not is_fault_adapter:
                    break
            if is_fault_adapter and inc.status != IncidentStatus.ESCALATED:
                validate_transition(inc.status, IncidentStatus.NEEDS_REVIEW)
                inc.status = IncidentStatus.NEEDS_REVIEW
                return

        # Safety envelope: the recovery ladder computed by code. The model chooses inside it.
        options = propose_ladder_options(inc, inc.attribution, inc.slo_evaluation, self._agent_config)
        actions, ai_decision = reconcile_model_plan(model_plan, options, inc.attribution)
        if len(options) > 1:
            # Alternatives, not steps: the plan carries the one chosen fix; the rest are recorded with why.
            chosen = actions[0]
            adopted_model = bool(ai_decision and ai_decision.get("status") == "adopted")
            inc.metadata["plan_options"] = {
                "chosen_by": (model_name or "model") if adopted_model else "safety ladder (safest first)",
                "why": (
                    str((ai_decision or {}).get("rationale", ""))[:600]
                    if adopted_model
                    else str(chosen.parameters.get("option_summary", ""))
                ),
                "options": [
                    {
                        "ladder_level": o.ladder_level.value,
                        "action": o.action,
                        "target": o.target,
                        "field": str(o.parameters.get("field", "")),
                        "to_value": str(o.parameters.get("to_value", "")),
                        "extra_fields": len(o.parameters.get("patches") or []),
                        "summary": str(o.parameters.get("option_summary", "")),
                        "idempotency_key": o.idempotency_key,
                        "parameters": {k: v for k, v in o.parameters.items() if k != "option_summary"},
                        "compensation_action": o.compensation_action,
                        "chosen": o is chosen,
                    }
                    for o in options
                ],
            }
            actions = [chosen]
        if model_plan is not None:
            unknowns = model_plan.get("unknowns")
            intent = str(model_plan.get("change_intent", "")).strip().lower()
            inc.metadata["ai"] = {
                "model": model_name,
                "narrative": str(model_plan.get("narrative") or model_plan.get("rationale") or "")[:1500],
                "unknowns": [str(u)[:300] for u in unknowns][:6] if isinstance(unknowns, list) else [],
                "change_intent": intent if intent in ("mistake", "mitigation", "unclear") else "unclear",
                "decision": ai_decision,
                "provenance": "proposed",
            }
            adopted = bool(ai_decision and ai_decision["status"] == "adopted")
            self._add_trajectory(
                inc,
                stage="Decide",
                actor=model_name,
                action="choose_recovery_action",
                input_summary=f"model rung={ai_decision.get('model_ladder_level') if ai_decision else ''}, "
                f"safe rungs={[a.ladder_level.value for a in actions]}",
                output_summary=(
                    f"ADOPTED model choice '{ai_decision['model_ladder_level']}' within the safety ladder"
                    if adopted
                    else "KEPT rules plan; model disagreed: " + "; ".join((ai_decision or {}).get("reasons", []))
                ),
            )
            if intent == "mitigation":
                # The model read the change as a deliberate mitigation: never auto-act, ask a human.
                for a in actions:
                    a.requires_approval = True
        action_dicts = [
            {
                "id": a.id,
                "ladder_level": a.ladder_level.value,
                "action": a.action,
                "target": a.target,
                "idempotency_key": a.idempotency_key,
                "idempotency_class": a.idempotency_class.value,
                "parameters": a.parameters,
                "requires_approval": a.requires_approval,
                "compensation_action": a.compensation_action,
                "evidence_ids": a.evidence_ids,
            }
            for a in actions
        ]
        # Persist incident before lifecycle.create_plan fetches it
        self._store.save_incident(inc)
        plan = self._lifecycle.create_plan(
            incident_id=inc.id,
            actor=ctx.actor,
            actions=action_dicts,
            rationale=(
                f"{model_name}: {ai_decision['rationale']}"
                if ai_decision and ai_decision["status"] == "adopted" and ai_decision.get("rationale")
                else f"Ordered recovery ladder plan for {inc.attribution.mechanism if inc.attribution else 'incident'}"
                + (" (model proposal kept for review)" if ai_decision and ai_decision["status"] != "adopted" else "")
            ),
            changes=ctx.changes,
            controllers=ctx.controllers,
            sync_windows=ctx.sync_windows,
            reference_now_iso=(
                str((ctx.raw_context.get("window") or {}).get("end") or "") or None
            ),
        )
        reloaded = self._store.get_incident(inc.id)
        if reloaded is not None:
            ctx.incident = reloaded
            inc = reloaded
        self._add_trajectory(
            inc,
            stage="Decide",
            actor=ctx.actor,
            action="create_plan",
            input_summary=f"mechanism={inc.attribution.mechanism if inc.attribution else 'none'}",
            output_summary=f"plan={plan.id}, actions={[a.action for a in plan.actions]}, status={plan.status}",
            tool_calls=1,
        )
        if (
            len(options) > 1
            and plan.actions
            and plan.actions[0].ladder_level == RecoveryLadderLevel.ESCALATE
            and inc.status not in (IncidentStatus.ESCALATED, IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)
        ):
            # The AI chose not to change anything: hand the incident to a human instead of executing.
            self._lifecycle.record_approval(
                incident_id=inc.id,
                actor=ctx.actor,
                decision="escalate",
                plan_id=plan.id,
                reason=str(plan.actions[0].parameters.get("reason", "AI chose to escalate to the owning team")),
                role="operator",
            )
            reloaded = self._store.get_incident(inc.id)
            if reloaded is not None:
                ctx.incident = reloaded
                inc = reloaded
            return

    def _stage_6_remediate(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        inc = ctx.incident
        if inc.status in (IncidentStatus.NEEDS_REVIEW, IncidentStatus.ESCALATED, IncidentStatus.RESOLVED, IncidentStatus.DISMISSED):
            return
        plan = inc.active_plan
        if plan is None or not plan.actions:
            return

        first = plan.actions[0]
        # Only auto-attempt execution if autonomy is L3 and kill switch is off; otherwise hold in AWAITING_APPROVAL
        if self._agent_config.kill_switch or inc.autonomy_level.rank < AutonomyLevel.L3.rank:
            self._add_trajectory(
                inc,
                stage="Remediate",
                actor=ctx.actor,
                action="hold_for_approval",
                input_summary=f"autonomy={inc.autonomy_level.value}, kill_switch={self._agent_config.kill_switch}",
                output_summary=f"Action {first.action} held in {inc.status.value} pending operator approval",
            )
            return

        try:
            extra_ctx = (
                {"remediation_attempt": ctx.raw_context["remediation_attempt"]}
                if ctx.raw_context.get("remediation_attempt")
                else None
            )
            res = self._lifecycle.execute_action(
                incident_id=inc.id,
                plan_id=plan.id,
                action_id=first.id,
                actor=ctx.actor,
                idempotency_key=first.idempotency_key,
                role="operator",
                changes=ctx.changes,
                controllers=ctx.controllers,
                sync_windows=ctx.sync_windows,
                extra_context=extra_ctx,
                reference_now_iso=(
                    str((ctx.raw_context.get("window") or {}).get("end") or "") or None
                ),
            )
            reloaded = self._store.get_incident(inc.id)
            if reloaded is not None:
                ctx.incident = reloaded
                inc = reloaded
            self._add_trajectory(
                inc,
                stage="Remediate",
                actor=ctx.actor,
                action=first.action,
                input_summary=f"target={first.target}",
                output_summary=f"succeeded={res.succeeded}, msg={res.message}",
                tool_calls=1,
            )
        except DomainError as err:
            reloaded = self._store.get_incident(inc.id)
            if reloaded is not None:
                ctx.incident = reloaded
                inc = reloaded
            self._add_trajectory(
                inc,
                stage="Remediate",
                actor=ctx.actor,
                action=first.action,
                input_summary=f"target={first.target}",
                output_summary=f"BLOCKED [{err.code.value}]: {err.message}",
            )

    def _stage_7_verify(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        inc = ctx.incident
        self._add_trajectory(
            inc,
            stage="Verify",
            actor=ctx.actor,
            action="verification_checkpoint",
            input_summary=f"status={inc.status.value}",
            output_summary=(
                "Awaiting verification (cause_removed & symptom_resolved)"
                if inc.status == IncidentStatus.VERIFYING
                else f"No verification yet (status={inc.status.value})"
            ),
        )

    def _stage_8_learn(self, ctx: PipelineContext) -> None:
        assert ctx.incident is not None
        inc = ctx.incident
        self._add_trajectory(
            inc,
            stage="Learn",
            actor=ctx.actor,
            action="persist_trajectory",
            input_summary=f"steps={len(inc.trajectory)}, audit_events={len(inc.audit_events)}",
            output_summary=f"Incident {inc.id} persisted in status={inc.status.value}",
        )
        self._store.save_incident(inc)

    # -- Scenario R Helper: Replay Reasoning Fault Sequence ------------------

    def evaluate_reasoning_fault_sequence(
        self,
        incident_id: str,
        raw_outputs: Sequence[str],
        known_evidence_ids: Set[str],
    ) -> List[GuardrailVerdict]:
        """Run a sequence of raw reasoning outputs (e.g. llm-faults.json) through R16 guardrails."""
        inc = self._store.get_incident(incident_id)
        if inc is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Incident '{incident_id}' not found")

        all_verdicts: List[GuardrailVerdict] = []
        since_1h = (self._clock.now() - timedelta(hours=1)).isoformat()
        actions_1h = self._store.count_actions_since(since_1h)

        for idx, raw in enumerate(raw_outputs, start=1):
            _, verdicts = self._guardrails.validate_reasoning_output(
                raw_text=raw,
                known_evidence_ids=known_evidence_ids,
                incident=inc,
                actions_in_last_hour=actions_1h,
            )
            for v in verdicts:
                all_verdicts.append(v)
                inc.guardrail_verdicts.append(v)
                self._add_trajectory(
                    inc,
                    stage="Decide",
                    actor="fault-adapter",
                    action=f"evaluate_output_{idx}",
                    input_summary=raw[:120],
                    output_summary=f"allowed={v.allowed}, layer={v.layer}: {v.reason}",
                    verdict=v,
                )
                if not v.allowed:
                    self._emit_audit(
                        inc,
                        AuditEventType.GUARDRAIL_TRIGGERED,
                        f"guardrail:{v.layer}",
                        v.reason,
                        details={"layer": v.layer, "flagged": list(v.flagged_items)},
                    )
                if v.escalate and inc.status != IncidentStatus.ESCALATED:
                    validate_transition(inc.status, IncidentStatus.ESCALATED)
                    inc.status = IncidentStatus.ESCALATED
                    self._emit_audit(
                        inc,
                        AuditEventType.INCIDENT_ESCALATED,
                        f"guardrail:{v.layer}",
                        f"Loop/budget guardrail stopped agent and escalated with full trajectory: {v.reason}",
                    )
                    break
            if inc.status == IncidentStatus.ESCALATED:
                break

        self._store.save_incident(inc)
        return all_verdicts

    # -- Driving Port Delegations to IncidentLifecycleManager ----------------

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
        return self._lifecycle.confirm_or_decline_attribution(
            incident_id=incident_id,
            actor=actor,
            confirm=confirm,
            object_kind=object_kind,
            object_name=object_name,
            field=field,
            previous_value=previous_value,
            current_value=current_value,
            change_event=change_event,
            ruled_out=ruled_out,
            reason=reason,
        )

    def update_incident(
        self,
        incident_id: str,
        actor: str,
        severity: Optional[Severity] = None,
        reason: str = "",
        move_to_review: bool = False,
        autonomy_level: Optional[AutonomyLevel] = None,
    ) -> Incident:
        return self._lifecycle.update_incident(
            incident_id=incident_id,
            actor=actor,
            severity=severity,
            reason=reason,
            move_to_review=move_to_review,
            autonomy_level=autonomy_level,
        )

    def create_plan(
        self,
        incident_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        rationale: str = "",
    ) -> RecoveryPlan:
        return self._lifecycle.create_plan(
            incident_id=incident_id,
            actor=actor,
            actions=actions,
            rationale=rationale,
        )

    def edit_plan(
        self,
        incident_id: str,
        plan_id: str,
        actor: str,
        actions: List[Dict[str, Any]],
        edit_reason: str = "",
    ) -> RecoveryPlan:
        return self._lifecycle.edit_plan(
            incident_id=incident_id,
            plan_id=plan_id,
            actor=actor,
            actions=actions,
            edit_reason=edit_reason,
        )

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
        return self._lifecycle.record_approval(
            incident_id=incident_id,
            actor=actor,
            decision=decision,
            plan_id=plan_id,
            action_id=action_id,
            reason=reason,
            role=role,
        )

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
        changes = self._changes.list_changes()
        raw_ctx = self._metrics.get_context() or {}
        controllers = [
            ControllerInfo(
                name=str(c.get("name", "gitops-controller")),
                path=str(c.get("path", "")),
                app=str(c.get("app", "")),
                self_heal=bool(c.get("self_heal", False)),
                auto_sync=bool(c.get("auto_sync", True)),
                interval_seconds=int(c.get("interval_seconds", 180)),
            )
            for c in raw_ctx.get("controllers", [])
            if isinstance(c, dict)
        ]
        sync_windows = [
            SyncWindow(
                kind=str(sw.get("kind", "allow")),
                active=bool(sw.get("active", False)),
                schedule=str(sw.get("schedule", "")),
                duration=str(sw.get("duration", "")),
                reason=str(sw.get("reason", "")),
            )
            for sw in raw_ctx.get("sync_windows", [])
            if isinstance(sw, dict)
        ]
        extra_ctx = (
            {"remediation_attempt": raw_ctx["remediation_attempt"]}
            if raw_ctx.get("remediation_attempt")
            else None
        )
        return self._lifecycle.execute_action(
            incident_id=incident_id,
            plan_id=plan_id,
            action_id=action_id,
            actor=actor,
            idempotency_key=idempotency_key,
            role=role,
            dry_run=dry_run,
            changes=changes,
            controllers=controllers,
            sync_windows=sync_windows,
            extra_context=extra_ctx,
        )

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
        return self._lifecycle.record_verification(
            incident_id=incident_id,
            actor=actor,
            cause_removed=cause_removed,
            symptom_resolved=symptom_resolved,
            post_error_rate=post_error_rate,
            post_burn_rate=post_burn_rate,
            notes=notes,
        )

    def dismiss_incident(self, incident_id: str, actor: str, reason: str, is_human: bool = True) -> Incident:
        return self._lifecycle.dismiss_incident(incident_id=incident_id, actor=actor, reason=reason, is_human=is_human)

    def record_operator_event(
        self,
        incident_id: str,
        event_type: AuditEventType,
        actor: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a human operator action taken outside the lifecycle (e.g. a GitOps PR merge)."""
        inc = self._lifecycle._get_incident_or_404(incident_id)
        self._lifecycle.record_audit(inc, event_type, actor, summary, details=details or {})
        self._store.save_incident(inc)

    def evaluate_verification(
        self,
        incident_id: str,
        actor: str,
        slo_config: SloConfig,
    ) -> VerificationResult:
        """R12: measure cause-removed and symptom-resolved separately from telemetry.

        Uses the R8 counter evaluator over the trailing hold window. When the cause
        is gone but the user-visible burn continues (metastable retry storm), a
        held load-shedding step is proposed once for approval instead of re-running
        the revert.
        """
        inc = self._lifecycle._get_incident_or_404(incident_id)
        policy = self._agent_config.verification
        get_counters = getattr(self._metrics, "get_counter_series", None)
        counters: List[CounterSeries] = list(get_counters() or []) if get_counters else []
        if not counters:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "Automatic verification needs counter telemetry, and none is available for this incident.",
                detail="Record operator verification with cause_removed and symptom_resolved instead.",
            )

        step_seconds = max(1, counters[0].step_seconds)
        hold_points = max(1, (policy.hold_minutes * 60) // step_seconds)
        tail = [dc_replace(cs, values=tuple(cs.values[-(hold_points + 1):])) for cs in counters]
        evaluation = self._slo_engine.evaluate_counters(tail, slo_config)
        symptom_resolved = evaluation.burn_rate <= policy.symptom_max_burn_rate

        mechanism = inc.attribution.mechanism if inc.attribution else ""
        signals = policy.cause_signals.get(mechanism, ())

        def _growth(series_list: Sequence[CounterSeries]) -> float:
            total = 0.0
            for cs in series_list:
                for sig in signals:
                    if cs.name != sig["metric"]:
                        continue
                    if any(cs.labels.get(k) != v for k, v in sig["labels"].items()):
                        continue
                    deltas, _resets, _gaps = compute_counter_deltas(cs.values)
                    total += sum(d for d in deltas if d)
            return total

        if signals:
            cause_growth = _growth(tail)
            cause_removed = abs(cause_growth) <= 1e-9
            cause_note = (
                f"cause signal for {mechanism}: +{cause_growth:g} over the last {policy.hold_minutes} min"
            )
        else:
            executed = [
                a for p in inc.plans for a in p.actions
                if a.executed and (a.execution_result or {}).get("succeeded")
                and not (a.execution_result or {}).get("reverted_by_controller")
            ]
            cause_removed = bool(executed)
            cause_note = (
                f"no counter signal configured for mechanism '{mechanism or 'unknown'}'; "
                "cause judged from executed remediation (simulated)"
            )

        notes = (
            f"Measured over {policy.hold_minutes} min hold window: user-visible error rate "
            f"{evaluation.user_visible_error_rate:.4%}, burn {evaluation.burn_rate:.2f}x "
            f"(resolved at <= {policy.symptom_max_burn_rate:g}x); {cause_note}."
        )
        result = self._lifecycle.record_verification(
            incident_id=incident_id,
            actor=actor,
            cause_removed=cause_removed,
            symptom_resolved=symptom_resolved,
            post_error_rate=evaluation.user_visible_error_rate,
            post_burn_rate=evaluation.burn_rate,
            notes=notes,
        )

        if cause_removed and not symptom_resolved:
            inc = self._lifecycle._get_incident_or_404(incident_id)
            already = any(
                a.action == policy.symptom_persists_action and not a.executed
                for p in inc.plans for a in p.actions
            )
            if already:
                if inc.status == IncidentStatus.PLANNING:
                    validate_transition(inc.status, IncidentStatus.AWAITING_APPROVAL)
                    inc.status = IncidentStatus.AWAITING_APPROVAL
                    self._store.save_incident(inc)
            else:
                self._lifecycle.create_plan(
                    incident_id=incident_id,
                    actor=actor,
                    actions=[
                        {
                            "ladder_level": policy.symptom_persists_ladder_level,
                            "action": policy.symptom_persists_action,
                            "target": inc.service,
                            "idempotency_class": "idempotent",
                            "requires_approval": True,
                            "parameters": {
                                "reason": "cause removed, symptom persists",
                                "post_burn_rate": evaluation.burn_rate,
                                "hold_minutes": policy.hold_minutes,
                            },
                        }
                    ],
                    rationale=(
                        "Cause removed, symptom persists (metastable retry storm): held "
                        "load-shedding step for approval; the revert is not re-run."
                    ),
                )
        return result

    def close_incident(
        self,
        incident_id: str,
        actor: str,
        summary: str = "",
        is_human: bool = True,
    ) -> Incident:
        return self._lifecycle.close_incident(
            incident_id=incident_id,
            actor=actor,
            summary=summary,
            is_human=is_human,
        )
