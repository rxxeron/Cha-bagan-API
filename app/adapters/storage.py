"""SQLAlchemy storage adapter implementing AuditStorePort + Event Sourcing + CQRS + Outbox + Idempotency.

Supports both SQLite (`sqlite:///data/chabagan.db`, `sqlite:///:memory:`) and
PostgreSQL (`postgresql://...`) via `DATABASE_URL`.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import uuid
import threading
import time
from dataclasses import asdict
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import Integer, String, Text, create_engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.models import (
    Attribution,
    AttributionCandidate,
    AuditEvent,
    AuditEventType,
    AutonomyLevel,
    BlastRadius,
    BurnRateResult,
    ErrorCode,
    EvidenceRef,
    ExclusionImpact,
    GuardrailVerdict,
    IdempotencyClass,
    Incident,
    IncidentStatus,
    RecoveryAction,
    RecoveryLadderLevel,
    RecoveryPlan,
    Severity,
    SloEvaluation,
    TrajectoryStep,
    VerificationResult,
)


class Base(DeclarativeBase):
    pass


class IncidentRow(Base):
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    service: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    scenario: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)
    closed_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class AuditEventRow(Base):
    __tablename__ = "audit_events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class OutboxMessageRow(Base):
    __tablename__ = "outbox_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    aggregate_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    dispatched_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class IdempotencyRecordRow(Base):
    __tablename__ = "idempotency_records"

    key: Mapped[str] = mapped_column(String(256), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ErrorBudgetStateRow(Base):
    __tablename__ = "error_budget_state"

    service: Mapped[str] = mapped_column(String(128), primary_key=True)
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class OperatorCorrectionRow(Base):
    __tablename__ = "operator_corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    service: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    original_cause: Mapped[str] = mapped_column(String(256), nullable=False)
    corrected_cause: Mapped[str] = mapped_column(String(256), nullable=False)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ChatMessageRow(Base):
    """Saved assistant conversations: one thread per operator page or per incident."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user | assistant
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    meta_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(String(64), index=True, nullable=False)


class RuntimeStateRow(Base):
    """Shared key-value runtime config (SLO overrides, adapter selections, kill switch) across HA API instances."""

    __tablename__ = "runtime_state"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class AuditLedgerRow(Base):
    """Append-only, hash-chained audit ledger: every request, decision, model call and setting change.

    Each row's `hash` is SHA-256 over the previous row's hash plus this row's canonical content, so editing,
    reordering or deleting any earlier row breaks the chain that `verify_ledger()` walks. Database triggers
    refuse UPDATE and DELETE on this table, and `reset_all()` never touches it.
    """

    __tablename__ = "audit_ledger"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    recorded_at: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    action: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    actor: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    incident_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    request_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    method: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    path: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    client_ip: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    user_agent: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)


LEDGER_GENESIS_HASH = "0" * 64
LEDGER_HASHED_FIELDS = (
    "id", "recorded_at", "category", "action", "actor", "role", "outcome", "incident_id", "request_id",
    "method", "path", "status_code", "duration_ms", "client_ip", "user_agent", "summary", "details_json",
)
_SECRET_KEY_RE = re.compile(
    r"^(password|passwd|pass|secret|client_secret|token|access_token|refresh_token|id_token|bearer|api_key|apikey|"
    r"authorization|cookie|set-cookie|approval_code|merge_approval_code|code|github_token)$",
    re.I,
)
_MAX_DETAIL_CHARS = 60_000


def redact_secrets(value: Any) -> Any:
    """Replace values under secret-looking keys with a marker, recursively. Never store credentials."""
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _SECRET_KEY_RE.search(str(k)) and v not in (None, "") else redact_secrets(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_secrets(v) for v in value]
    return value


def ledger_hash(prev_hash: str, fields: Dict[str, Any]) -> str:
    canonical = json.dumps({k: fields.get(k, "") for k in LEDGER_HASHED_FIELDS}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev_hash + "|" + canonical).encode("utf-8")).hexdigest()


def _ledger_row_to_dict(r: AuditLedgerRow) -> Dict[str, Any]:
    try:
        details = json.loads(r.details_json or "{}")
    except ValueError:
        details = {"raw": r.details_json}
    return {
        "seq": r.seq, "id": r.id, "recorded_at": r.recorded_at, "category": r.category, "action": r.action,
        "actor": r.actor, "role": r.role, "outcome": r.outcome, "incident_id": r.incident_id,
        "request_id": r.request_id, "method": r.method, "path": r.path, "status_code": r.status_code,
        "duration_ms": r.duration_ms, "client_ip": r.client_ip, "user_agent": r.user_agent, "summary": r.summary,
        "details": details, "prev_hash": r.prev_hash, "hash": r.hash,
    }


_LEDGER_TRIGGERS_SQLITE = (
    "CREATE TRIGGER IF NOT EXISTS audit_ledger_no_update BEFORE UPDATE ON audit_ledger "
    "BEGIN SELECT RAISE(ABORT, 'audit_ledger is append-only'); END;",
    "CREATE TRIGGER IF NOT EXISTS audit_ledger_no_delete BEFORE DELETE ON audit_ledger "
    "BEGIN SELECT RAISE(ABORT, 'audit_ledger is append-only'); END;",
)
_LEDGER_TRIGGERS_PG = (
    "CREATE OR REPLACE FUNCTION audit_ledger_append_only() RETURNS trigger AS $$ "
    "BEGIN RAISE EXCEPTION 'audit_ledger is append-only'; END; $$ LANGUAGE plpgsql;",
    "DROP TRIGGER IF EXISTS audit_ledger_no_mutation ON audit_ledger;",
    "CREATE TRIGGER audit_ledger_no_mutation BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_ledger "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_ledger_append_only();",
)
_LEDGER_LOCK_KEY = 72839105


# ---------------------------------------------------------------------------
# Serialization / Deserialization Helpers (Pure Domain <-> JSON)
# ---------------------------------------------------------------------------


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, (set, tuple)):
        return list(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _serialize_incident(incident: Incident) -> str:
    return json.dumps(asdict(incident), default=_json_default)


def _deser_guardrail(data: Optional[Dict[str, Any]]) -> Optional[GuardrailVerdict]:
    if not data:
        return None
    ec = data.get("error_code")
    return GuardrailVerdict(
        allowed=bool(data.get("allowed", False)),
        layer=str(data.get("layer", "policy")),
        reason=str(data.get("reason", "")),
        error_code=ErrorCode(ec) if ec else None,
        requires_approval=bool(data.get("requires_approval", False)),
        escalate=bool(data.get("escalate", False)),
        flagged_items=tuple(data.get("flagged_items") or ()),
        metadata=dict(data.get("metadata") or {}),
    )


def _deser_slo_eval(data: Optional[Dict[str, Any]]) -> Optional[SloEvaluation]:
    if not data:
        return None
    return SloEvaluation(
        service=str(data["service"]),
        objective=float(data["objective"]),
        window_days=int(data["window_days"]),
        budgeting_method=str(data.get("budgeting_method", "occurrences")),
        raw_total=int(data.get("raw_total", 0)),
        raw_errors=int(data.get("raw_errors", 0)),
        raw_error_rate=float(data.get("raw_error_rate", 0.0)),
        user_visible_total=int(data.get("user_visible_total", 0)),
        user_visible_errors=int(data.get("user_visible_errors", 0)),
        user_visible_error_rate=float(data.get("user_visible_error_rate", 0.0)),
        sli=float(data.get("sli", 1.0)),
        burn_rate=float(data.get("burn_rate", 0.0)),
        error_budget_total_fraction=float(data.get("error_budget_total_fraction", 0.001)),
        error_budget_consumed_fraction=float(data.get("error_budget_consumed_fraction", 0.0)),
        error_budget_remaining_fraction=float(data.get("error_budget_remaining_fraction", 1.0)),
        exclusions=[
            ExclusionImpact(
                rule_id=str(e["rule_id"]),
                enabled=bool(e.get("enabled", True)),
                removed_total=int(e.get("removed_total", 0)),
                removed_errors=int(e.get("removed_errors", 0)),
                removed_successes=int(e.get("removed_successes", 0)),
                sli_without_rule=float(e.get("sli_without_rule", 1.0)),
                error_rate_without_rule=float(e.get("error_rate_without_rule", 0.0)),
                burn_rate_without_rule=float(e.get("burn_rate_without_rule", 0.0)),
            )
            for e in (data.get("exclusions") or [])
        ],
        burn_rate_tiers=[
            BurnRateResult(
                tier=int(b["tier"]),
                long_window=str(b["long_window"]),
                short_window=str(b["short_window"]),
                threshold_factor=float(b["threshold_factor"]),
                long_burn_rate=float(b["long_burn_rate"]),
                short_burn_rate=float(b["short_burn_rate"]),
                long_error_rate=float(b["long_error_rate"]),
                short_error_rate=float(b["short_error_rate"]),
                firing=bool(b["firing"]),
                action=str(b.get("action", "page")),
                window_eligible=bool(b.get("window_eligible", True)),
            )
            for b in (data.get("burn_rate_tiers") or [])
        ],
        paging=bool(data.get("paging", False)),
        highest_firing_tier=data.get("highest_firing_tier"),
        shed_rate=float(data.get("shed_rate", 0.0)),
        retry_amplification=data.get("retry_amplification"),
        latency_p99_ms=data.get("latency_p99_ms"),
        latency_sli_breached=bool(data.get("latency_sli_breached", False)),
        affected_routes=list(data.get("affected_routes") or []),
        merchant_breaches=list(data.get("merchant_breaches") or []),
        scrape_gaps_detected=int(data.get("scrape_gaps_detected", 0)),
        counter_resets_detected=int(data.get("counter_resets_detected", 0)),
        low_traffic_guarded=bool(data.get("low_traffic_guarded", False)),
        reading_mode=str(data.get("reading_mode", "part1")),
        provenance=str(data.get("provenance", "measured")),
    )


def _deser_blast_radius(data: Optional[Dict[str, Any]]) -> Optional[BlastRadius]:
    if not data:
        return None
    return BlastRadius(
        scope=str(data.get("scope", "unknown")),
        affected_services=tuple(data.get("affected_services") or ()),
        affected_routes=tuple(data.get("affected_routes") or ()),
        affected_pods=tuple(data.get("affected_pods") or ()),
        affected_merchants=tuple(data.get("affected_merchants") or ()),
        edge_path_impacted=bool(data.get("edge_path_impacted", False)),
        user_visible_error_rate=float(data.get("user_visible_error_rate", 0.0)),
        estimated_impacted_rps=float(data.get("estimated_impacted_rps", 0.0)),
        summary=str(data.get("summary", "")),
    )


def _deser_evidence(items: Optional[List[Dict[str, Any]]]) -> List[EvidenceRef]:
    return [
        EvidenceRef(
            id=str(e["id"]),
            kind=str(e.get("kind", "observation")),
            summary=str(e.get("summary", "")),
            source=str(e.get("source", "")),
            timestamp=str(e.get("timestamp", "")),
            metadata=dict(e.get("metadata") or {}),
        )
        for e in (items or [])
    ]


def _deser_attribution(data: Optional[Dict[str, Any]]) -> Optional[Attribution]:
    if not data:
        return None
    return Attribution(
        object_kind=str(data.get("object_kind", "")),
        object_name=str(data.get("object_name", "")),
        field=str(data.get("field", "")),
        previous_value=str(data.get("previous_value", "")),
        current_value=str(data.get("current_value", "")),
        change_event=data.get("change_event"),
        mechanism=str(data.get("mechanism", "")),
        discriminator=str(data.get("discriminator", "")),
        confidence=float(data.get("confidence", 0.0)),
        evidence=_deser_evidence(data.get("evidence")),
        candidates=[
            AttributionCandidate(
                rank=int(c.get("rank", 1)),
                object_kind=str(c.get("object_kind", "")),
                object_name=str(c.get("object_name", "")),
                field=str(c.get("field", "")),
                previous_value=str(c.get("previous_value", "")),
                current_value=str(c.get("current_value", "")),
                change_event_id=c.get("change_event_id"),
                mechanism=str(c.get("mechanism", "")),
                discriminator=str(c.get("discriminator", "")),
                confidence=float(c.get("confidence", 0.0)),
                evidence=_deser_evidence(c.get("evidence")),
            )
            for c in (data.get("candidates") or [])
        ],
        ruled_out=list(data.get("ruled_out") or []),
        sources_searched=list(data.get("sources_searched") or []),
        missing_evidence=list(data.get("missing_evidence") or []),
        abstained=bool(data.get("abstained", False)),
        abstention_reason=str(data.get("abstention_reason", "")),
        confirmed_by=data.get("confirmed_by"),
        confirmed_at=data.get("confirmed_at"),
        provenance=str(data.get("provenance", "proposed")),
    )


def _deser_plan(data: Dict[str, Any]) -> RecoveryPlan:
    actions: List[RecoveryAction] = []
    for a in data.get("actions") or []:
        actions.append(
            RecoveryAction(
                id=str(a["id"]),
                ladder_level=RecoveryLadderLevel(a["ladder_level"]),
                action=str(a["action"]),
                target=str(a["target"]),
                idempotency_key=str(a["idempotency_key"]),
                idempotency_class=IdempotencyClass(a.get("idempotency_class", "idempotent")),
                parameters=dict(a.get("parameters") or {}),
                dry_run=bool(a.get("dry_run", False)),
                requires_approval=bool(a.get("requires_approval", True)),
                approved_by=a.get("approved_by"),
                approved_at=a.get("approved_at"),
                executed=bool(a.get("executed", False)),
                executed_at=a.get("executed_at"),
                execution_result=a.get("execution_result"),
                replayed_count=int(a.get("replayed_count", 0)),
                compensation_action=a.get("compensation_action"),
                evidence_ids=list(a.get("evidence_ids") or []),
            )
        )
    return RecoveryPlan(
        id=str(data["id"]),
        incident_id=str(data["incident_id"]),
        created_at=str(data["created_at"]),
        created_by=str(data["created_by"]),
        actions=actions,
        status=str(data.get("status", "DRAFT")),
        rationale=str(data.get("rationale", "")),
        approved_by=data.get("approved_by"),
        approved_at=data.get("approved_at"),
        rejected_by=data.get("rejected_by"),
        rejection_reason=data.get("rejection_reason"),
        edited_by=data.get("edited_by"),
        edit_notes=list(data.get("edit_notes") or []),
        plan_hash=str(data.get("plan_hash", "")),
        provenance=str(data.get("provenance", "proposed")),
        safety_gates=list(data.get("safety_gates") or []),
    )


def _deserialize_incident(payload_json: str) -> Incident:
    d = json.loads(payload_json)
    return Incident(
        id=str(d["id"]),
        title=str(d["title"]),
        service=str(d["service"]),
        status=IncidentStatus(d["status"]),
        severity=Severity(d["severity"]),
        created_at=str(d["created_at"]),
        updated_at=str(d["updated_at"]),
        scenario=d.get("scenario"),
        autonomy_level=AutonomyLevel(d.get("autonomy_level", "L1")),
        slo_evaluation=_deser_slo_eval(d.get("slo_evaluation")),
        blast_radius=_deser_blast_radius(d.get("blast_radius")),
        attribution=_deser_attribution(d.get("attribution")),
        plans=[_deser_plan(p) for p in (d.get("plans") or [])],
        verifications=[
            VerificationResult(
                verified=bool(v["verified"]),
                cause_removed=bool(v["cause_removed"]),
                symptom_resolved=bool(v["symptom_resolved"]),
                actor=str(v["actor"]),
                recorded_at=str(v["recorded_at"]),
                post_error_rate=v.get("post_error_rate"),
                post_burn_rate=v.get("post_burn_rate"),
                notes=str(v.get("notes", "")),
                recommended_next_step=str(v.get("recommended_next_step", "")),
            )
            for v in (d.get("verifications") or [])
        ],
        audit_events=[
            AuditEvent(
                id=str(e["id"]),
                entity_id=str(e["entity_id"]),
                incident_id=str(e["incident_id"]),
                event_type=AuditEventType(e["event_type"]),
                timestamp=str(e["timestamp"]),
                actor=str(e["actor"]),
                summary=str(e["summary"]),
                details=dict(e.get("details") or {}),
            )
            for e in (d.get("audit_events") or [])
        ],
        trajectory=[
            TrajectoryStep(
                step_number=int(t["step_number"]),
                stage=str(t["stage"]),
                timestamp=str(t["timestamp"]),
                actor=str(t["actor"]),
                action=str(t["action"]),
                input_summary=str(t["input_summary"]),
                output_summary=str(t["output_summary"]),
                tool_calls=int(t.get("tool_calls", 0)),
                tokens_used=int(t.get("tokens_used", 0)),
                guardrail_verdict=_deser_guardrail(t.get("guardrail_verdict")),
                metadata=dict(t.get("metadata") or {}),
            )
            for t in (d.get("trajectory") or [])
        ],
        prompt_injections_flagged=list(d.get("prompt_injections_flagged") or []),
        guardrail_verdicts=[
            gv
            for gv in (_deser_guardrail(g) for g in (d.get("guardrail_verdicts") or []))
            if gv is not None
        ],
        executed_idempotency_keys=dict(d.get("executed_idempotency_keys") or {}),
        plan_hashes_seen=dict(d.get("plan_hashes_seen") or {}),
        tool_calls_used=int(d.get("tool_calls_used", 0)),
        tokens_used=int(d.get("tokens_used", 0)),
        closed_at=d.get("closed_at"),
        closed_by=d.get("closed_by"),
        closure_summary=d.get("closure_summary"),
        budget_consumed_at_closure=d.get("budget_consumed_at_closure"),
        metadata=dict(d.get("metadata") or {}),
    )


def _normalize_db_url(db_url: str) -> str:
    """Normalize plain `postgresql://` / `postgres://` URLs to `postgresql+psycopg2://`
    when `psycopg` (v3) is not installed and `psycopg2` is available (SQLAlchemy 2.1 compat).
    """
    url = db_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        has_psycopg3 = importlib.util.find_spec("psycopg") is not None
        has_psycopg2 = importlib.util.find_spec("psycopg2") is not None
        if not has_psycopg3 and has_psycopg2:
            url = "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


class SQLAlchemyAuditStore:
    """SQLAlchemy-backed Event Sourcing + CQRS + Transactional Outbox + Idempotency store."""

    def __init__(self, db_url: str = "sqlite:///data/chabagan.db") -> None:
        self.db_url = _normalize_db_url(db_url)
        if self.db_url.startswith("sqlite:///") and not self.db_url.startswith("sqlite:///:memory:"):
            db_path = Path(self.db_url.replace("sqlite:///", "", 1))
            db_path.parent.mkdir(parents=True, exist_ok=True)

        connect_args = {"check_same_thread": False} if self.db_url.startswith("sqlite") else {}
        self.engine = create_engine(self.db_url, connect_args=connect_args, future=True)
        self._init_schema_safely()
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self._lock = threading.RLock()

    def _init_schema_safely(self) -> None:
        """Create tables safely under concurrent HA multi-process startup (advisory lock + retry)."""
        is_pg = self.db_url.startswith("postgresql")
        for attempt in range(3):
            try:
                if is_pg:
                    with self.engine.begin() as conn:
                        conn.execute(text("SELECT pg_advisory_xact_lock(72839104)"))
                        Base.metadata.create_all(conn, checkfirst=True)
                        for stmt in _LEDGER_TRIGGERS_PG:
                            conn.execute(text(stmt))
                else:
                    Base.metadata.create_all(self.engine, checkfirst=True)
                    with self.engine.begin() as conn:
                        for stmt in _LEDGER_TRIGGERS_SQLITE:
                            conn.execute(text(stmt))
                return
            except (IntegrityError, ProgrammingError):
                if attempt == 2:
                    raise
                time.sleep(0.15 * (attempt + 1))

    def _session(self) -> Session:
        return self._session_factory()

    def check_health(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:  # noqa: BLE001
            return False

    # -- Saved assistant conversations -------------------------------------------------
    def append_chat_message(
        self, thread_id: str, role: str, text: str, actor: str = "", incident_id: str = "", meta: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        row = ChatMessageRow(
            thread_id=thread_id,
            incident_id=incident_id or "",
            role=role,
            actor=actor,
            text=text,
            meta_json=json.dumps(meta or {}, default=str),
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock, self._session() as session:
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._chat_dict(row)

    @staticmethod
    def _chat_dict(row: "ChatMessageRow") -> Dict[str, Any]:
        try:
            meta = json.loads(row.meta_json or "{}")
        except ValueError:
            meta = {}
        return {
            "id": row.id,
            "thread_id": row.thread_id,
            "incident_id": row.incident_id or None,
            "role": row.role,
            "actor": row.actor,
            "text": row.text,
            "created_at": row.created_at,
            **({"meta": meta} if meta else {}),
        }

    def list_chat_messages(self, thread_id: str, limit: int = 200) -> List[Dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(ChatMessageRow)
                .where(ChatMessageRow.thread_id == thread_id)
                .order_by(ChatMessageRow.id.desc())
                .limit(limit)
            ).scalars().all()
            return [self._chat_dict(r) for r in reversed(rows)]

    def clear_chat_thread(self, thread_id: str) -> int:
        with self._lock, self._session() as session:
            n = session.execute(delete(ChatMessageRow).where(ChatMessageRow.thread_id == thread_id)).rowcount or 0
            session.commit()
            return int(n)

    def reset_all(self) -> Dict[str, int]:
        """Atomically wipe all tables for clean demo/test reset (`POST /admin/reset`)."""
        with self._lock, self._session() as session:
            counts = {
                "incidents": session.execute(delete(IncidentRow)).rowcount or 0,
                "audit_events": session.execute(delete(AuditEventRow)).rowcount or 0,
                "outbox_messages": session.execute(delete(OutboxMessageRow)).rowcount or 0,
                "idempotency_records": session.execute(delete(IdempotencyRecordRow)).rowcount or 0,
                "error_budget_state": session.execute(delete(ErrorBudgetStateRow)).rowcount or 0,
                "operator_corrections": session.execute(delete(OperatorCorrectionRow)).rowcount or 0,
                "runtime_state": session.execute(delete(RuntimeStateRow)).rowcount or 0,
                "chat_messages": session.execute(delete(ChatMessageRow)).rowcount or 0,
            }
            session.commit()
            counts = {k: int(v) for k, v in counts.items()}
        # The ledger is never wiped: the reset itself becomes a ledger entry.
        self.append_ledger(
            category="system", action="state_reset", actor="system", outcome="success",
            summary="Demo state reset; operational tables cleared, audit ledger preserved.",
            details={"rows_cleared": counts},
        )
        return counts

    # --- AuditStorePort ---

    def save_incident(self, incident: Incident) -> None:
        payload = _serialize_incident(incident)
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            row = session.get(IncidentRow, incident.id)
            if row is None:
                row = IncidentRow(
                    id=incident.id,
                    title=incident.title,
                    service=incident.service,
                    status=incident.status.value,
                    severity=incident.severity.value,
                    scenario=incident.scenario,
                    created_at=incident.created_at,
                    updated_at=incident.updated_at,
                    closed_at=incident.closed_at,
                    payload_json=payload,
                )
                session.add(row)
            else:
                row.title = incident.title
                row.service = incident.service
                row.status = incident.status.value
                row.severity = incident.severity.value
                row.scenario = incident.scenario
                row.updated_at = incident.updated_at
                row.closed_at = incident.closed_at
                row.payload_json = payload

            # Sync any audit events on the aggregate into the append-only stream + outbox
            if incident.audit_events:
                existing_ids = set(
                    session.scalars(
                        select(AuditEventRow.id).where(AuditEventRow.incident_id == incident.id)
                    ).all()
                )
                for ev in incident.audit_events:
                    if ev.id not in existing_ids:
                        session.add(
                            AuditEventRow(
                                id=ev.id,
                                entity_id=ev.entity_id,
                                incident_id=ev.incident_id,
                                event_type=ev.event_type.value,
                                timestamp=ev.timestamp,
                                actor=ev.actor,
                                summary=ev.summary,
                                details_json=json.dumps(ev.details, default=_json_default),
                            )
                        )
                        if ev.event_type in (
                            AuditEventType.INCIDENT_DETECTED,
                            AuditEventType.APPROVAL_REQUESTED,
                            AuditEventType.ACTION_EXECUTED,
                            AuditEventType.INCIDENT_ESCALATED,
                            AuditEventType.INCIDENT_CLOSED,
                        ):
                            session.add(
                                OutboxMessageRow(
                                    aggregate_id=incident.id,
                                    event_type=ev.event_type.value,
                                    payload_json=json.dumps(
                                        {
                                            "event_id": ev.id,
                                            "incident_id": incident.id,
                                            "service": incident.service,
                                            "severity": incident.severity.value,
                                            "actor": ev.actor,
                                            "summary": ev.summary,
                                            "details": ev.details,
                                        },
                                        default=_json_default,
                                    ),
                                    status="pending",
                                    attempts=0,
                                    created_at=now_iso,
                                )
                            )

            # Sync idempotency records
            for idem_key, outcome in (incident.executed_idempotency_keys or {}).items():
                if session.get(IdempotencyRecordRow, idem_key) is None:
                    session.add(
                        IdempotencyRecordRow(
                            key=idem_key,
                            incident_id=incident.id,
                            response_json=json.dumps(outcome, default=_json_default),
                            created_at=now_iso,
                        )
                    )

            session.commit()

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        with self._session() as session:
            row = session.get(IncidentRow, incident_id)
            if row is None:
                return None
            return _deserialize_incident(row.payload_json)

    def list_incidents(
        self,
        severity: Optional[Severity] = None,
        status: Optional[str] = None,
        service: Optional[str] = None,
    ) -> List[Incident]:
        with self._session() as session:
            stmt = select(IncidentRow).order_by(IncidentRow.created_at.desc())
            if severity is not None:
                sev_val = severity.value if isinstance(severity, Severity) else str(severity)
                stmt = stmt.where(IncidentRow.severity == sev_val)
            if status is not None:
                st_val = status.value if isinstance(status, IncidentStatus) else str(status)
                stmt = stmt.where(IncidentRow.status == st_val)
            if service is not None:
                stmt = stmt.where(IncidentRow.service == service)
            rows = session.scalars(stmt).all()
            return [_deserialize_incident(r.payload_json) for r in rows]

    def append_audit_event(self, event: AuditEvent) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            exists = session.scalar(
                select(AuditEventRow.seq).where(AuditEventRow.id == event.id)
            )
            if exists is not None:
                return
            session.add(
                AuditEventRow(
                    id=event.id,
                    entity_id=event.entity_id,
                    incident_id=event.incident_id,
                    event_type=event.event_type.value,
                    timestamp=event.timestamp,
                    actor=event.actor,
                    summary=event.summary,
                    details_json=json.dumps(event.details, default=_json_default),
                )
            )
            self._add_ledger_row(
                session,
                category="incident",
                action=event.event_type.value,
                actor=event.actor,
                outcome="success",
                incident_id=event.incident_id,
                summary=event.summary,
                details={"event_id": event.id, "entity_id": event.entity_id, "domain_timestamp": event.timestamp,
                         **(event.details or {})},
            )
            if event.event_type in (
                AuditEventType.INCIDENT_DETECTED,
                AuditEventType.APPROVAL_REQUESTED,
                AuditEventType.ACTION_EXECUTED,
                AuditEventType.INCIDENT_ESCALATED,
                AuditEventType.INCIDENT_CLOSED,
            ):
                session.add(
                    OutboxMessageRow(
                        aggregate_id=event.incident_id,
                        event_type=event.event_type.value,
                        payload_json=json.dumps(
                            {
                                "event_id": event.id,
                                "incident_id": event.incident_id,
                                "actor": event.actor,
                                "summary": event.summary,
                                "details": event.details,
                            },
                            default=_json_default,
                        ),
                        status="pending",
                        attempts=0,
                        created_at=now_iso,
                    )
                )
            session.commit()

    def get_history(self, entity_id: str) -> List[AuditEvent]:
        with self._session() as session:
            stmt = (
                select(AuditEventRow)
                .where(
                    (AuditEventRow.entity_id == entity_id)
                    | (AuditEventRow.incident_id == entity_id)
                )
                .order_by(AuditEventRow.seq.asc())
            )
            rows = session.scalars(stmt).all()
            return [
                AuditEvent(
                    id=r.id,
                    entity_id=r.entity_id,
                    incident_id=r.incident_id,
                    event_type=AuditEventType(r.event_type),
                    timestamp=r.timestamp,
                    actor=r.actor,
                    summary=r.summary,
                    details=json.loads(r.details_json or "{}"),
                )
                for r in rows
            ]

    # --- Append-only audit ledger ---

    def _add_ledger_row(self, session: Session, **fields: Any) -> AuditLedgerRow:
        """Add one chained ledger row inside an open session (caller commits). Serialised per database."""
        if self.db_url.startswith("postgresql"):
            session.execute(text(f"SELECT pg_advisory_xact_lock({_LEDGER_LOCK_KEY})"))
        details = redact_secrets(fields.pop("details", None) or {})
        details_json = json.dumps(details, default=_json_default, sort_keys=True)
        if len(details_json) > _MAX_DETAIL_CHARS:
            details_json = json.dumps({"truncated": True, "preview": details_json[:_MAX_DETAIL_CHARS]})
        row_fields: Dict[str, Any] = {
            "id": f"AUD-{uuid.uuid4().hex}",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "category": str(fields.get("category") or "system")[:32],
            "action": str(fields.get("action") or "unknown")[:128],
            "actor": str(fields.get("actor") or "system")[:128],
            "role": str(fields.get("role") or "")[:64],
            "outcome": str(fields.get("outcome") or "success")[:32],
            "incident_id": str(fields.get("incident_id") or "")[:64],
            "request_id": str(fields.get("request_id") or "")[:64],
            "method": str(fields.get("method") or "")[:16],
            "path": str(fields.get("path") or "")[:512],
            "status_code": int(fields.get("status_code") or 0),
            "duration_ms": int(fields.get("duration_ms") or 0),
            "client_ip": str(fields.get("client_ip") or "")[:64],
            "user_agent": str(fields.get("user_agent") or "")[:256],
            "summary": str(fields.get("summary") or ""),
            "details_json": details_json,
        }
        # Include rows this session has added but not yet flushed, so two rows in one transaction chain.
        session.flush()
        last = session.scalar(select(AuditLedgerRow.hash).order_by(AuditLedgerRow.seq.desc()).limit(1))
        prev = last or LEDGER_GENESIS_HASH
        row = AuditLedgerRow(**row_fields, prev_hash=prev, hash=ledger_hash(prev, row_fields))
        session.add(row)
        session.flush()
        return row

    def append_ledger(self, **fields: Any) -> Dict[str, Any]:
        """Append one entry to the tamper-evident audit ledger and return it."""
        with self._lock, self._session() as session:
            row = self._add_ledger_row(session, **fields)
            session.commit()
            return _ledger_row_to_dict(row)

    def list_ledger(
        self,
        limit: int = 200,
        before_seq: Optional[int] = None,
        category: Optional[str] = None,
        actor: Optional[str] = None,
        outcome: Optional[str] = None,
        incident_id: Optional[str] = None,
        action: Optional[str] = None,
        q: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Newest-first ledger entries with optional filters and keyset paging (`before_seq`)."""
        with self._session() as session:
            stmt = select(AuditLedgerRow)
            if before_seq:
                stmt = stmt.where(AuditLedgerRow.seq < before_seq)
            if category:
                stmt = stmt.where(AuditLedgerRow.category == category)
            if actor:
                stmt = stmt.where(AuditLedgerRow.actor == actor)
            if outcome:
                stmt = stmt.where(AuditLedgerRow.outcome == outcome)
            if incident_id:
                stmt = stmt.where(AuditLedgerRow.incident_id == incident_id)
            if action:
                stmt = stmt.where(AuditLedgerRow.action == action)
            if q:
                like = f"%{q}%"
                stmt = stmt.where(
                    AuditLedgerRow.summary.ilike(like) | AuditLedgerRow.path.ilike(like) | AuditLedgerRow.action.ilike(like)
                )
            rows = session.scalars(stmt.order_by(AuditLedgerRow.seq.desc()).limit(max(1, min(limit, 1000)))).all()
            return [_ledger_row_to_dict(r) for r in rows]

    def iter_ledger(self, batch: int = 1000):
        """Oldest-first iteration over the whole ledger (export and verification)."""
        after = 0
        while True:
            with self._session() as session:
                rows = session.scalars(
                    select(AuditLedgerRow).where(AuditLedgerRow.seq > after).order_by(AuditLedgerRow.seq).limit(batch)
                ).all()
            if not rows:
                return
            for r in rows:
                yield r
            after = rows[-1].seq

    def verify_ledger(self) -> Dict[str, Any]:
        """Recompute the whole hash chain. Any edited, reordered or removed row is reported."""
        prev = LEDGER_GENESIS_HASH
        count = 0
        for r in self.iter_ledger():
            fields = {k: getattr(r, k) for k in LEDGER_HASHED_FIELDS}
            if r.prev_hash != prev:
                return {"ok": False, "entries": count, "broken_at_seq": r.seq,
                        "reason": "prev_hash does not match the previous entry (a row was removed or reordered)",
                        "head_hash": prev}
            if ledger_hash(prev, fields) != r.hash:
                return {"ok": False, "entries": count, "broken_at_seq": r.seq,
                        "reason": "content does not match its hash (the row was edited)", "head_hash": prev}
            prev = r.hash
            count += 1
        return {"ok": True, "entries": count, "broken_at_seq": None, "reason": "", "head_hash": prev}

    def ledger_stats(self) -> Dict[str, Any]:
        with self._session() as session:
            by_cat = dict(session.execute(
                select(AuditLedgerRow.category, func.count()).group_by(AuditLedgerRow.category)).all())
            by_outcome = dict(session.execute(
                select(AuditLedgerRow.outcome, func.count()).group_by(AuditLedgerRow.outcome)).all())
        return {"by_category": by_cat, "by_outcome": by_outcome, "total": sum(by_cat.values())}

    def list_audit_events(
        self,
        limit: int = 200,
        actor: Optional[str] = None,
        event_type: Optional[str] = None,
        incident_id: Optional[str] = None,
    ) -> List[AuditEvent]:
        """Newest-first audit events across all incidents (read-only projection)."""
        with self._session() as session:
            stmt = select(AuditEventRow)
            if actor:
                stmt = stmt.where(AuditEventRow.actor == actor)
            if event_type:
                stmt = stmt.where(AuditEventRow.event_type == event_type)
            if incident_id:
                stmt = stmt.where(AuditEventRow.incident_id == incident_id)
            rows = session.scalars(stmt.order_by(AuditEventRow.seq.desc()).limit(max(1, min(limit, 1000)))).all()
            return [
                AuditEvent(
                    id=r.id,
                    entity_id=r.entity_id,
                    incident_id=r.incident_id,
                    event_type=AuditEventType(r.event_type),
                    timestamp=r.timestamp,
                    actor=r.actor,
                    summary=r.summary,
                    details=json.loads(r.details_json or "{}"),
                )
                for r in rows
            ]

    def save_error_budget_state(self, service: str, state: Dict[str, Any]) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        blob = json.dumps(state, default=_json_default)
        with self._lock, self._session() as session:
            row = session.get(ErrorBudgetStateRow, service)
            if row is None:
                session.add(
                    ErrorBudgetStateRow(service=service, state_json=blob, updated_at=now_iso)
                )
            else:
                row.state_json = blob
                row.updated_at = now_iso
            session.commit()

    def get_error_budget_state(self, service: str) -> Optional[Dict[str, Any]]:
        with self._session() as session:
            row = session.get(ErrorBudgetStateRow, service)
            if row is None:
                return None
            return json.loads(row.state_json)

    def set_runtime_state(self, key: str, value: Dict[str, Any]) -> str:
        """Persist shared runtime config (SLO / adapter / kill-switch overrides) across HA workers."""
        now_iso = datetime.now(timezone.utc).isoformat()
        blob = json.dumps(value, default=str)
        with self._lock, self._session() as session:
            row = session.get(RuntimeStateRow, key)
            if row is None:
                session.add(RuntimeStateRow(key=key, value_json=blob, updated_at=now_iso))
            else:
                row.value_json = blob
                row.updated_at = now_iso
            session.commit()
        return now_iso

    def get_runtime_state(self, key: str) -> Optional[tuple[Dict[str, Any], str]]:
        """Read shared runtime config and its updated_at timestamp."""
        with self._session() as session:
            row = session.get(RuntimeStateRow, key)
            if row is None:
                return None
            try:
                data = json.loads(row.value_json)
            except ValueError:
                return None
            return (data if isinstance(data, dict) else {}, str(row.updated_at or ""))

    def count_actions_since(self, since_iso: str) -> int:
        with self._session() as session:
            stmt = select(func.count(AuditEventRow.seq)).where(
                AuditEventRow.event_type == AuditEventType.ACTION_EXECUTED.value,
                AuditEventRow.timestamp >= since_iso,
            )
            return int(session.scalar(stmt) or 0)

    # --- Event Sourcing Replay ---

    def replay_incident_from_events(self, incident_id: str) -> Dict[str, Any]:
        """Reconstruct incident projection deterministically from append-only audit_events."""
        events = self.get_history(incident_id)
        projection: Dict[str, Any] = {
            "incident_id": incident_id,
            "event_count": len(events),
            "status": IncidentStatus.DETECTED.value,
            "severity": Severity.UNATTRIBUTED.value,
            "attributed": False,
            "plan_count": 0,
            "approvals_granted": 0,
            "actions_executed": 0,
            "actions_replayed": 0,
            "actions_refused": 0,
            "verifications_recorded": 0,
            "closed": False,
            "escalated": False,
            "guardrails_triggered": 0,
            "prompt_injections_flagged": 0,
        }
        for ev in events:
            et = ev.event_type
            if et == AuditEventType.INCIDENT_DETECTED:
                projection["status"] = IncidentStatus.DETECTED.value
                if "severity" in ev.details:
                    projection["severity"] = ev.details["severity"]
            elif et == AuditEventType.CAUSE_ATTRIBUTED:
                projection["attributed"] = True
                projection["status"] = IncidentStatus.ATTRIBUTED.value
            elif et == AuditEventType.ATTRIBUTION_DECLINED:
                projection["attributed"] = False
                projection["status"] = IncidentStatus.NEEDS_REVIEW.value
            elif et == AuditEventType.SEVERITY_CHANGED and "to" in ev.details:
                projection["severity"] = ev.details["to"]
            elif et == AuditEventType.PLAN_CREATED:
                projection["plan_count"] += 1
                projection["status"] = IncidentStatus.PLANNING.value
            elif et == AuditEventType.APPROVAL_REQUESTED:
                projection["status"] = IncidentStatus.AWAITING_APPROVAL.value
            elif et == AuditEventType.APPROVAL_GRANTED:
                projection["approvals_granted"] += 1
            elif et == AuditEventType.ACTION_EXECUTED:
                projection["actions_executed"] += 1
                projection["status"] = IncidentStatus.VERIFYING.value
            elif et == AuditEventType.ACTION_REPLAYED:
                projection["actions_replayed"] += 1
            elif et == AuditEventType.ACTION_REFUSED:
                projection["actions_refused"] += 1
            elif et == AuditEventType.VERIFICATION_RECORDED:
                projection["verifications_recorded"] += 1
            elif et == AuditEventType.INCIDENT_ESCALATED:
                projection["escalated"] = True
                projection["status"] = IncidentStatus.ESCALATED.value
            elif et == AuditEventType.INCIDENT_CLOSED:
                projection["closed"] = True
                projection["status"] = IncidentStatus.RESOLVED.value
            elif et == AuditEventType.GUARDRAIL_TRIGGERED:
                projection["guardrails_triggered"] += 1
            elif et == AuditEventType.PROMPT_INJECTION_FLAGGED:
                projection["prompt_injections_flagged"] += 1
        return projection

    # --- Transactional Outbox (for worker.py) ---

    def enqueue_outbox(
        self,
        aggregate_id: str,
        event_type: str,
        payload: Dict[str, Any],
    ) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            msg = OutboxMessageRow(
                aggregate_id=aggregate_id,
                event_type=event_type,
                payload_json=json.dumps(payload, default=_json_default),
                status="pending",
                attempts=0,
                created_at=now_iso,
            )
            session.add(msg)
            session.commit()
            return int(msg.id)

    def claim_pending_outbox(
        self,
        limit: int = 20,
        now_iso: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        now = now_iso or datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            stmt = (
                select(OutboxMessageRow)
                .where(
                    OutboxMessageRow.status == "pending",
                    (OutboxMessageRow.next_retry_at.is_(None))
                    | (OutboxMessageRow.next_retry_at <= now),
                )
                .order_by(OutboxMessageRow.id.asc())
                .limit(limit)
            )
            rows = session.scalars(stmt).all()
            claimed: List[Dict[str, Any]] = []
            for r in rows:
                r.attempts += 1
                claimed.append(
                    {
                        "id": r.id,
                        "aggregate_id": r.aggregate_id,
                        "event_type": r.event_type,
                        "payload": json.loads(r.payload_json),
                        "attempts": r.attempts,
                        "created_at": r.created_at,
                    }
                )
            session.commit()
            return claimed

    def mark_outbox_dispatched(self, outbox_id: int) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            row = session.get(OutboxMessageRow, outbox_id)
            if row is not None:
                row.status = "dispatched"
                row.dispatched_at = now_iso
                session.commit()

    def mark_outbox_failed(
        self,
        outbox_id: int,
        error: str,
        next_retry_at: Optional[str] = None,
        max_attempts: int = 5,
    ) -> None:
        with self._lock, self._session() as session:
            row = session.get(OutboxMessageRow, outbox_id)
            if row is not None:
                row.last_error = error
                if row.attempts >= max_attempts:
                    row.status = "failed"
                else:
                    row.status = "pending"
                    row.next_retry_at = next_retry_at
                session.commit()

    def get_outbox_stats(self) -> Dict[str, Any]:
        with self._session() as session:
            pending = int(
                session.scalar(
                    select(func.count(OutboxMessageRow.id)).where(
                        OutboxMessageRow.status == "pending"
                    )
                )
                or 0
            )
            dispatched = int(
                session.scalar(
                    select(func.count(OutboxMessageRow.id)).where(
                        OutboxMessageRow.status == "dispatched"
                    )
                )
                or 0
            )
            failed = int(
                session.scalar(
                    select(func.count(OutboxMessageRow.id)).where(
                        OutboxMessageRow.status == "failed"
                    )
                )
                or 0
            )
            oldest_created = session.scalar(
                select(func.min(OutboxMessageRow.created_at)).where(
                    OutboxMessageRow.status == "pending"
                )
            )
            oldest_age_seconds = 0.0
            if oldest_created:
                try:
                    dt = datetime.fromisoformat(oldest_created.replace("Z", "+00:00"))
                    oldest_age_seconds = max(
                        0.0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()
                    )
                except ValueError:
                    oldest_age_seconds = 0.0
            return {
                "pending": pending,
                "dispatched": dispatched,
                "failed": failed,
                "oldest_pending_age_seconds": round(oldest_age_seconds, 2),
            }

    # --- Idempotency Store ---

    def save_idempotency_record(
        self,
        key: str,
        incident_id: str,
        response: Dict[str, Any],
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            row = session.get(IdempotencyRecordRow, key)
            blob = json.dumps(response, default=_json_default)
            if row is None:
                session.add(
                    IdempotencyRecordRow(
                        key=key,
                        incident_id=incident_id,
                        response_json=blob,
                        created_at=now_iso,
                    )
                )
            else:
                row.response_json = blob
            session.commit()

    def get_idempotency_record(self, key: str) -> Optional[Dict[str, Any]]:
        with self._session() as session:
            row = session.get(IdempotencyRecordRow, key)
            if row is None:
                return None
            return json.loads(row.response_json)

    # --- Operator Corrections (R14 learning reuse) ---

    def record_operator_correction(
        self,
        incident_id: str,
        service: str,
        original_cause: str,
        corrected_cause: str,
        actor: str,
        notes: str = "",
    ) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._session() as session:
            row = OperatorCorrectionRow(
                incident_id=incident_id,
                service=service,
                original_cause=original_cause,
                corrected_cause=corrected_cause,
                actor=actor,
                notes=notes,
                created_at=now_iso,
            )
            session.add(row)
            session.commit()
            return int(row.id)

    def list_operator_corrections(self, service: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._session() as session:
            stmt = select(OperatorCorrectionRow).order_by(OperatorCorrectionRow.id.desc())
            if service:
                stmt = stmt.where(OperatorCorrectionRow.service == service)
            rows = session.scalars(stmt).all()
            return [
                {
                    "id": r.id,
                    "incident_id": r.incident_id,
                    "service": r.service,
                    "original_cause": r.original_cause,
                    "corrected_cause": r.corrected_cause,
                    "actor": r.actor,
                    "notes": r.notes,
                    "created_at": r.created_at,
                }
                for r in rows
            ]
