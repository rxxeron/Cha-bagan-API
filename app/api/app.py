"""FastAPI HTTP & SSE entrypoint for CHA-BAGAN OPS AI.

Driving adapter in the Hexagonal Architecture: translates HTTP requests,
headers, and SSE subscriptions into calls on `IncidentCommandPort` and
runtime container services without containing domain business rules.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import secrets
import time
import uuid
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Set, Tuple

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from app.api.schemas import (
    AdapterConfigUpdateRequest,
    AdminResetRequest,
    ApprovalRequest,
    AttributionRequest,
    AutonomyUpdateRequest,
    ClosureRequest,
    CreatePlanRequest,
    DismissRequest,
    ExecuteActionRequest,
    GitOpsMergeRequest,
    IncidentPatchRequest,
    KillSwitchRequest,
    LoginRequest,
    ScenarioRunRequest,
    SloUpdateRequest,
    VerificationRequest,
    format_bst,
    serialize_domain,
)
from app.core.models import (
    AuditEvent,
    AuditEventType,
    AutonomyLevel,
    DomainError,
    ErrorCode,
    Incident,
    IncidentStatus,
    Severity,
)

logger = logging.getLogger("chabagan.api")

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
UI_DIST_DIR = REPO_ROOT / "app" / "ui" / "dist"


# ---------------------------------------------------------------------------
# Seeded RBAC Role Matrix (Section 12 / Demo Roles)
# ---------------------------------------------------------------------------

ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "sre-oncall": {
        "read",
        "attribute",
        "patch_incident",
        "plan",
        "approve",
        "execute",
        "verify",
        "close",
        "run_scenario",
        "update_slo",
        "update_adapters",
        "update_autonomy",
        "kill_switch",
    },
    "operator": {
        "read",
        "attribute",
        "patch_incident",
        "plan",
        "approve",
        "execute",
        "verify",
        "close",
        "run_scenario",
        "update_slo",
        "update_adapters",
        "update_autonomy",
        "kill_switch",
    },
    "platform-engineer": {
        "read",
        "attribute",
        "patch_incident",
        "plan",
        "approve",
        "execute",
        "verify",
        "close",
        "run_scenario",
        "update_slo",
        "update_adapters",
        "update_autonomy",
        "kill_switch",
    },
    "service-owner": {
        "read",
        "attribute",
        "patch_incident",
        "plan",
        "approve",
        "verify",
        "close",
        "run_scenario",
        "update_slo",
    },
    "engineering-manager": {
        "read",
        "patch_incident",
        "approve",
        "close",
        "update_autonomy",
        "kill_switch",
    },
    "viewer": {"read"},
    "read-only": {"read"},
    "auto-agent": {"read", "attribute", "plan", "execute", "run_scenario"},
    "agent": {"read", "attribute", "plan", "execute", "run_scenario"},
}

HUMAN_ROLES: Set[str] = {
    "sre-oncall",
    "operator",
    "platform-engineer",
    "service-owner",
    "engineering-manager",
    "viewer",
    "read-only",
}

_PROCESS_TOKEN_SECRET = secrets.token_hex(32)
_PROCESS_FALLBACK_CREDENTIAL = secrets.token_urlsafe(16)


def _auth_demo_password() -> str:
    configured = os.environ.get("AUTH_DEMO_PASSWORD", "").strip()
    return configured if configured else _PROCESS_FALLBACK_CREDENTIAL


def _auth_token_secret() -> bytes:
    return os.environ.get("AUTH_TOKEN_SECRET", _PROCESS_TOKEN_SECRET).encode("utf-8")


def _auth_token_ttl_seconds() -> int:
    try:
        return max(60, int(os.environ.get("AUTH_TOKEN_TTL_SECONDS", "28800")))
    except ValueError:
        return 28800


def _role_permissions_flags(role: str) -> Dict[str, bool]:
    perms = ROLE_PERMISSIONS.get(role, set())
    return {
        "can_attribute": "attribute" in perms,
        "can_plan": "plan" in perms,
        "can_approve": "approve" in perms,
        "can_execute": "execute" in perms,
        "can_verify": "verify" in perms,
        "can_close": "close" in perms,
        "can_kill_switch": "kill_switch" in perms,
        "can_reset_demo": "kill_switch" in perms,
        "can_swap_adapters": "update_adapters" in perms,
        "can_update_slo": "update_slo" in perms,
        "can_update_autonomy": "update_autonomy" in perms,
    }


SEEDED_OPERATOR_ACCOUNTS: Tuple[Dict[str, str], ...] = (
    {
        "username": "sre-oncall",
        "actor_id": "sre-oncall",
        "display_name": "Tariqul Islam",
        "role": "sre-oncall",
        "team": "SRE On-Call",
        "demo_hint": "Full incident response: approve, execute, verify, close, kill switch",
    },
    {
        "username": "platform-engineer",
        "actor_id": "platform-engineer",
        "display_name": "Nusrat Jahan",
        "role": "platform-engineer",
        "team": "Platform Engineering",
        "demo_hint": "Full mesh/SLO/adapter control: approve, execute, swap adapters, close",
    },
    {
        "username": "service-owner",
        "actor_id": "service-owner",
        "display_name": "Rafiqul Haque",
        "role": "service-owner",
        "team": "Payments Service Owner",
        "owns_team": "TEAM-PAYMENTS",
        "demo_hint": "Approve, update SLO, verify & close (cannot execute or toggle kill switch)",
    },
    {
        "username": "engineering-manager",
        "actor_id": "engineering-manager",
        "display_name": "Farhana Rahman",
        "role": "engineering-manager",
        "team": "Engineering Management",
        "demo_hint": "Approve, autonomy, kill switch & close (cannot execute or swap adapters)",
    },
)

_ACCOUNTS_BY_USERNAME: Dict[str, Dict[str, str]] = {
    acc["username"]: acc for acc in SEEDED_OPERATOR_ACCOUNTS
}


def _build_user_profile(account: Dict[str, str]) -> Dict[str, Any]:
    role = account["role"]
    return {
        "username": account["username"],
        "actor_id": account["actor_id"],
        "display_name": account["display_name"],
        "role": role,
        "team": account["team"],
        "owns_team": account.get("owns_team", ""),
        "permissions": _role_permissions_flags(role),
        "demo_hint": account["demo_hint"],
    }


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _sign_bearer_token(account: Dict[str, str]) -> Tuple[str, str, Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=_auth_token_ttl_seconds())
    claims = {
        "jti": uuid.uuid4().hex,
        "sub": account["username"],
        "actor_id": account["actor_id"],
        "role": account["role"],
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    payload_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_auth_token_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    token = f"{payload_b64}.{_b64url_encode(sig)}"
    return token, exp.isoformat(), claims


def _verify_bearer_token(token: str, revoked_jtis: Set[str]) -> Dict[str, Any]:
    parts = token.strip().split(".")
    if len(parts) != 2:
        raise HTTPException(status_code=401, detail="Invalid bearer token format.")
    payload_b64, sig_b64 = parts
    expected_sig = _b64url_encode(
        hmac.new(_auth_token_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise HTTPException(status_code=401, detail="Invalid bearer token signature.")
    try:
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Malformed bearer token payload.") from exc
    if claims.get("jti") in revoked_jtis:
        raise HTTPException(status_code=401, detail="Session has been signed out.")
    if int(claims.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="Session token has expired.")
    return claims


def _extract_bearer_token(request: Request) -> Optional[str]:
    auth_header = (request.headers.get("Authorization") or "").strip()
    if not auth_header:
        return None
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


def _holders_of(permission: str) -> str:
    holders = sorted(r for r, perms in ROLE_PERMISSIONS.items() if permission in perms)
    return ", ".join(holders)


ANONYMOUS_ROLE = "anonymous"  # no permissions at all


def _header_auth_enabled() -> bool:
    """Trust X-Actor-Role / X-Actor-Id headers only when explicitly enabled (tests, local scripts)."""
    return os.environ.get("ALLOW_HEADER_AUTH", "").strip().lower() in ("1", "true", "yes")


def _get_revoked_tokens(request: Request) -> Set[str]:
    """Return revoked token JTIs from both local process state and shared HA store."""
    local: Set[str] = getattr(request.app.state, "revoked_tokens", set())
    container = getattr(request.app.state, "container", None)
    store = _get_store(container) if container is not None else None
    if store is None or not hasattr(store, "get_runtime_state"):
        return local
    try:
        entry = store.get_runtime_state("revoked_tokens")
        if entry is not None:
            data, _ = entry
            if isinstance(data, dict):
                now = int(time.time())
                shared = {str(jti) for jti, exp in data.items() if int(exp or 0) >= now}
                if shared:
                    return local | shared
    except Exception:  # noqa: BLE001
        pass
    return local


def _revoke_token(request: Request, jti: str, exp: int) -> None:
    """Persist token revocation both locally and in shared HA runtime_state."""
    request.app.state.revoked_tokens.add(jti)
    container = getattr(request.app.state, "container", None)
    store = _get_store(container) if container is not None else None
    if store is None or not hasattr(store, "set_runtime_state"):
        return
    try:
        now = int(time.time())
        existing: Dict[str, int] = {}
        entry = store.get_runtime_state("revoked_tokens")
        if entry is not None and isinstance(entry[0], dict):
            existing = {str(k): int(v or 0) for k, v in entry[0].items() if int(v or 0) >= now}
        existing[jti] = max(int(exp or 0), now + 60)
        store.set_runtime_state("revoked_tokens", existing)
    except Exception:  # noqa: BLE001
        pass


def resolve_actor(
    request: Request,
    body_actor: Optional[str] = None,
    body_role: Optional[str] = None,
) -> Tuple[str, str, bool]:
    """Return (actor_id, role, is_human).

    Fail closed: identity comes from a signed Bearer token issued by /auth/login. Without one the caller
    is anonymous and holds no permissions. Self-declared X-Actor-Role / X-Actor-Id headers are honoured
    only when ALLOW_HEADER_AUTH is set (automated tests and local drill scripts), never by default.
    """
    bearer = _extract_bearer_token(request)
    if bearer:
        revoked = _get_revoked_tokens(request)
        claims = _verify_bearer_token(bearer, revoked)
        role = str(claims.get("role", ANONYMOUS_ROLE)).lower()
        actor = str(claims.get("actor_id", claims.get("sub", role)))
        return actor, role, role in HUMAN_ROLES

    if not _header_auth_enabled():
        return ANONYMOUS_ROLE, ANONYMOUS_ROLE, False

    header_role = (request.headers.get("X-Actor-Role") or "").strip().lower()
    header_actor = (request.headers.get("X-Actor-Id") or "").strip()

    role = header_role or (body_role or "").strip().lower()
    actor = header_actor or (body_actor or "").strip()

    if not role:
        if actor.lower() in ("auto-agent", "agent", "bot"):
            role = "auto-agent"
        elif actor.lower() in ROLE_PERMISSIONS:
            role = actor.lower()
        else:
            role = "sre-oncall"

    if not actor:
        actor = role

    is_human = role in HUMAN_ROLES and actor.lower() not in ("auto-agent", "agent")
    return actor, role, is_human


def require_permission(role: str, permission: str, *, human_only: bool = False) -> None:
    """Enforce RBAC and human-only gates with actionable 403 UNAUTHORIZED errors."""
    if human_only and role not in HUMAN_ROLES:
        raise DomainError(
            ErrorCode.UNAUTHORIZED,
            f"Role '{role}' is not permitted to perform human-only action '{permission}'.",
            detail=(
                f"Permission '{permission}' requires a human operator role "
                f"({_holders_of(permission)})."
            ),
            context={"role": role, "required_permission": permission, "human_only": True},
        )
    perms = ROLE_PERMISSIONS.get(role)
    if perms is None or permission not in perms:
        raise DomainError(
            ErrorCode.UNAUTHORIZED,
            f"Caller role '{role}' lacks required permission '{permission}'.",
            detail=f"Required permission: '{permission}'. Held by roles: {_holders_of(permission)}.",
            context={"role": role, "required_permission": permission},
        )


# ---------------------------------------------------------------------------
# Optional OpenTelemetry Setup (R13 — graceful no-op if collector is off)
# ---------------------------------------------------------------------------


class _NoopSpan:
    def set_attribute(self, key: str, value: Any) -> None:
        pass


class _NoopTracer:
    def start_as_current_span(self, name: str) -> Any:
        return nullcontext(_NoopSpan())


def _init_tracer() -> Any:
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return _NoopTracer()
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": "cha-bagan-ops-ai-api"})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        return trace.get_tracer("chabagan.api")
    except Exception as exc:  # pragma: no cover - optional telemetry
        logger.debug("OTel tracing disabled (fallback to noop): %s", exc)
        return _NoopTracer()


# ---------------------------------------------------------------------------
# In-Process HTTP Metrics & SSE Broadcaster
# ---------------------------------------------------------------------------


class _ApiMetrics:
    def __init__(self) -> None:
        self.http_requests: Dict[Tuple[str, str, int], int] = {}
        self.http_duration_sum: Dict[Tuple[str, str], float] = {}
        self.http_duration_count: Dict[Tuple[str, str], int] = {}

    def record_request(self, method: str, path: str, status: int, duration_s: float) -> None:
        key = (method, path, status)
        self.http_requests[key] = self.http_requests.get(key, 0) + 1
        dkey = (method, path)
        self.http_duration_sum[dkey] = self.http_duration_sum.get(dkey, 0.0) + duration_s
        self.http_duration_count[dkey] = self.http_duration_count.get(dkey, 0) + 1


class _LocalEventBroker:
    """Fallback SSE broker if the container's notification adapter does not expose one."""

    def __init__(self) -> None:
        self._subscribers: Set[asyncio.Queue[Dict[str, Any]]] = set()

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        msg = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "timestamp_bst": format_bst(datetime.now(timezone.utc).isoformat()),
            "data": payload,
        }
        dead: List[asyncio.Queue[Dict[str, Any]]] = []
        for q in list(self._subscribers):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            self._subscribers.discard(q)

    def subscribe(self) -> asyncio.Queue[Dict[str, Any]]:
        q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[Dict[str, Any]]) -> None:
        self._subscribers.discard(q)


# ---------------------------------------------------------------------------
# Container Resolution Helpers
# ---------------------------------------------------------------------------


def _build_default_container(
    config_dir: Optional[str | Path] = None,
    db_url: Optional[str] = None,
) -> Any:
    from app.adapters import build_runtime_container

    resolved_config = config_dir or os.environ.get("CHABAGAN_CONFIG_DIR")
    resolved_db = db_url or os.environ.get("DATABASE_URL")
    return build_runtime_container(config_dir=resolved_config, db_url=resolved_db)


def _get_container(request: Request) -> Any:
    container = getattr(request.app.state, "container", None)
    if container is None:
        container = _build_default_container(
            config_dir=getattr(request.app.state, "config_dir", None),
            db_url=getattr(request.app.state, "db_url", None),
        )
        request.app.state.container = container
    return container


def _get_pipeline(container: Any) -> Any:
    for attr in ("pipeline", "incident_pipeline", "commands", "service"):
        val = getattr(container, attr, None)
        if val is not None:
            return val
    raise DomainError(
        ErrorCode.SERVICE_UNAVAILABLE,
        "Incident pipeline is not initialized in runtime container.",
    )


def _get_store(container: Any) -> Any:
    for attr in ("store", "audit_store", "storage"):
        val = getattr(container, attr, None)
        if val is not None:
            return val
    raise DomainError(
        ErrorCode.SERVICE_UNAVAILABLE,
        "Audit store is not initialized in runtime container.",
    )


def _get_config_manager(container: Any) -> Any:
    for attr in ("config_manager", "config"):
        val = getattr(container, attr, None)
        if val is not None:
            return val
    return None


def _get_metrics_port(container: Any) -> Any:
    for attr in ("metrics_port", "telemetry", "fixture_telemetry"):
        val = getattr(container, attr, None)
        if val is not None:
            return val
    return None


def _get_log_port(container: Any) -> Any:
    for attr in ("log_port", "logs_port", "telemetry", "fixture_telemetry"):
        val = getattr(container, attr, None)
        if val is not None and hasattr(val, "query_logs"):
            return val
    return None


def _get_trace_port(container: Any) -> Any:
    for attr in ("trace_port", "traces_port", "telemetry", "fixture_telemetry"):
        val = getattr(container, attr, None)
        if val is not None and hasattr(val, "query_spans"):
            return val
    return None


def _get_change_port(container: Any) -> Any:
    for attr in ("change_port", "changes_port", "telemetry", "fixture_telemetry"):
        val = getattr(container, attr, None)
        if val is not None and hasattr(val, "list_changes"):
            return val
    return None


def _get_notifications(container: Any) -> Any:
    for attr in ("notifications", "notification_port", "notifier"):
        val = getattr(container, attr, None)
        if val is not None:
            return val
    return None


# ---------------------------------------------------------------------------
# Audit ledger helpers: every request, denial and setting change is written to the DB
# ---------------------------------------------------------------------------

_AUDIT_SKIP_PREFIXES = ("/assets", "/ui", "/favicon", "/metrics", "/healthz", "/readyz", "/events")
_AUDIT_ALWAYS_READ = ("/audit-log/export", "/pir")
_AUDIT_MAX_BODY = 16_384


def _audit_reads_enabled() -> bool:
    return os.environ.get("AUDIT_LOG_READS", "").strip().lower() in ("1", "true", "yes")


def _outcome_for_status(status: int) -> str:
    if status in (401, 403):
        return "denied"
    if status >= 500:
        return "error"
    if status >= 400:
        return "rejected"
    return "success"


def _request_identity(request: Request) -> Tuple[str, str]:
    try:
        actor, role, _ = resolve_actor(request)
        return actor, role
    except Exception:  # invalid/expired token
        return "invalid-token", ANONYMOUS_ROLE


def ledger_record(request: Optional[Request], **fields: Any) -> None:
    """Best-effort semantic ledger entry tied to the current request (auth, settings, agent control)."""
    try:
        if request is None:
            return
        store = _get_store(_get_container(request))
        if not hasattr(store, "append_ledger"):
            return
        fields.setdefault("request_id", getattr(request.state, "request_id", ""))
        fields.setdefault("client_ip", request.client.host if request.client else "")
        store.append_ledger(**fields)
    except Exception:  # noqa: BLE001
        logger.exception("audit ledger write failed")


def _now_iso(container: Any) -> str:
    clock = getattr(container, "clock", None)
    if clock is not None and hasattr(clock, "now_iso"):
        return str(clock.now_iso())
    return datetime.now(timezone.utc).isoformat()


def _emit_sse(request: Request, event_type: str, payload: Dict[str, Any]) -> None:
    broker: _LocalEventBroker = request.app.state.event_broker
    broker.publish(event_type, payload)
    container = getattr(request.app.state, "container", None)
    if container is not None:
        notif = _get_notifications(container)
        if notif is not None and hasattr(notif, "publish_event"):
            try:
                notif.publish_event(event_type, payload)
            except Exception:
                pass


def _default_service(container: Any) -> str:
    cfg_mgr = _get_config_manager(container)
    if cfg_mgr is not None and hasattr(cfg_mgr, "get_all_slos"):
        slos = cfg_mgr.get_all_slos()
        if slos:
            return next(iter(slos.keys()))
    metrics_port = _get_metrics_port(container)
    if metrics_port is not None and hasattr(metrics_port, "get_services"):
        services = metrics_port.get_services()
        if services:
            return services[0].id
    return "default"


def _telemetry_provenance(container: Any) -> str:
    cfg_mgr = _get_config_manager(container)
    if cfg_mgr is not None and hasattr(cfg_mgr, "get_adapters_config"):
        tel = str((cfg_mgr.get_adapters_config().get("adapters") or {}).get("telemetry", "fixture")).lower()
        if tel in ("stack", "live", "mesh"):
            return "measured"
    return "simulated"


def _serialize_incident(inc: Incident, container: Any = None) -> Dict[str, Any]:
    data = serialize_domain(inc)
    data["created_at_bst"] = format_bst(inc.created_at)
    data["updated_at_bst"] = format_bst(inc.updated_at)
    if inc.closed_at:
        data["closed_at_bst"] = format_bst(inc.closed_at)

    # Enrich SLO evaluation with UI-friendly aliases and mirror under `indicator`
    slo_data = data.get("slo_evaluation")
    if isinstance(slo_data, dict):
        slo_data.setdefault("edge_sli", slo_data.get("sli"))
        slo_data.setdefault("burn_rates", slo_data.get("burn_rate_tiers", []))
        rem_frac = slo_data.get("error_budget_remaining_fraction")
        con_frac = slo_data.get("error_budget_consumed_fraction")
        if rem_frac is not None:
            slo_data.setdefault("error_budget_remaining_pct", round(float(rem_frac) * 100.0, 2))
        if con_frac is not None:
            slo_data.setdefault("error_budget_consumed_pct", round(float(con_frac) * 100.0, 2))
        data["indicator"] = slo_data
    else:
        data["indicator"] = None

    tel_prov = _telemetry_provenance(container) if container is not None else "simulated"
    has_counters = False
    if container is not None:
        try:
            mp = _get_metrics_port(container)
            has_counters = bool(mp is not None and mp.get_counter_series())
        except Exception:  # noqa: BLE001
            has_counters = False
    data["has_counter_telemetry"] = has_counters
    slo_prov = getattr(inc.slo_evaluation, "provenance", None) or "implemented"
    attr_prov = (
        getattr(inc.attribution, "provenance", None)
        or ("implemented" if (inc.attribution and inc.attribution.confirmed_by) else "proposed")
    )
    plan_prov = (
        getattr(inc.active_plan, "provenance", None)
        or ("implemented" if (inc.active_plan and inc.active_plan.approved_by) else "proposed")
    )
    data["provenance"] = {
        "telemetry": tel_prov,
        "slo_evaluation": slo_prov,
        "attribution": attr_prov,
        "plan": plan_prov,
        "remediation": "simulated" if tel_prov == "simulated" else "implemented",
    }
    return data


def _worker_alert_thresholds(container: Any) -> Tuple[float, float]:
    stall_s = float(os.environ.get("WORKER_STALL_THRESHOLD_SECONDS", "60"))
    queue_age_s = float(os.environ.get("OUTBOX_AGE_THRESHOLD_SECONDS", "120"))
    cfg_mgr = _get_config_manager(container)
    if cfg_mgr is not None and hasattr(cfg_mgr, "get_adapters_config"):
        worker_cfg = cfg_mgr.get_adapters_config().get("worker") or {}
        if "stall_threshold_seconds" in worker_cfg:
            stall_s = float(worker_cfg["stall_threshold_seconds"])
        if "queue_age_threshold_seconds" in worker_cfg:
            queue_age_s = float(worker_cfg["queue_age_threshold_seconds"])
    return stall_s, queue_age_s


def _build_incident_timeseries(inc: Incident, container: Any) -> Dict[str, Any]:
    """Build structured time-series points for Svelte 5 burn-rate & 72h charts."""
    cfg_mgr = _get_config_manager(container)
    slo_cfg = cfg_mgr.get_slo(inc.service) if cfg_mgr is not None else None
    budget_fraction = slo_cfg.error_budget_fraction if slo_cfg is not None else 1e-3
    thresholds = [
        {
            "tier": w.tier,
            "long_window": w.long_window,
            "short_window": w.short_window,
            "factor": w.factor,
            "action": w.action,
        }
        for w in (slo_cfg.burn_rate_ladder if slo_cfg is not None else ())
    ]
    provenance = _telemetry_provenance(container)
    metrics_port = _get_metrics_port(container)

    # Delegate to adapter helper if available (Phase 2 adapters-builder hook)
    for helper_name in ("get_timeseries", "extract_timeseries"):
        if metrics_port is not None and hasattr(metrics_port, helper_name):
            try:
                raw_ts = getattr(metrics_port, helper_name)(service=inc.service, slo_config=slo_cfg)
                if isinstance(raw_ts, dict) and "timestamps" in raw_ts:
                    return {
                        "incident_id": inc.id,
                        "service": inc.service,
                        "provenance": raw_ts.get("provenance", provenance),
                        "objective": slo_cfg.objective if slo_cfg else None,
                        "latency_objective_ms": slo_cfg.latency_objective_ms if slo_cfg else None,
                        "thresholds": raw_ts.get("thresholds", thresholds),
                        "timestamps": raw_ts.get("timestamps", []),
                        "error_rate": raw_ts.get("error_rate", []),
                        "burn_rate": raw_ts.get("burn_rate", []),
                        "latency_p99_ms": raw_ts.get("latency_p99_ms", []),
                        "scrape_gap_indices": raw_ts.get("scrape_gap_indices", []),
                        "point_count": len(raw_ts.get("timestamps", [])),
                    }
            except Exception:
                pass

    timestamps: List[str] = []
    error_rates: List[Optional[float]] = []
    burn_rates: List[Optional[float]] = []
    latency_p99s: List[Optional[float]] = []
    scrape_gap_indices: List[int] = []

    if metrics_port is not None:
        obs = metrics_port.get_request_observations(inc.service)
        counters = metrics_port.get_counter_series()

        if counters:
            from app.core.slo import compute_counter_deltas

            req_counters = [c for c in counters if c.name == "istio_requests_total"]
            if req_counters:
                n_points = max(len(c.values) for c in req_counters)
                step_s = req_counters[0].step_seconds or 60
                totals: List[Optional[float]] = [0.0] * n_points
                errors: List[Optional[float]] = [0.0] * n_points
                gap_mask: List[bool] = [True] * n_points

                for cs in req_counters:
                    dest = cs.labels.get("destination_service", "")
                    if dest and dest != inc.service:
                        continue
                    deltas, _, _ = compute_counter_deltas(cs.values)
                    code = str(cs.labels.get("response_code", "200"))
                    is_err = code.startswith("5") or code == "0"
                    for i, d in enumerate(deltas):
                        if d is None:
                            continue
                        gap_mask[i] = False
                        totals[i] = (totals[i] or 0.0) + d
                        if is_err:
                            errors[i] = (errors[i] or 0.0) + d

                # Downsample to <= 120 buckets for responsive SVG charts while preserving gaps
                target_buckets = min(n_points, 120)
                stride = max(1, (n_points + target_buckets - 1) // max(1, target_buckets))
                for b_idx, start in enumerate(range(0, n_points, stride)):
                    end = min(n_points, start + stride)
                    slice_gaps = gap_mask[start:end]
                    timestamps.append(f"T+{int(start * step_s // 60)}m")
                    if all(slice_gaps):
                        scrape_gap_indices.append(b_idx)
                        error_rates.append(None)
                        burn_rates.append(None)
                        latency_p99s.append(None)
                    else:
                        tot = sum(totals[i] or 0.0 for i in range(start, end) if not gap_mask[i])
                        err = sum(errors[i] or 0.0 for i in range(start, end) if not gap_mask[i])
                        er = (err / tot) if tot > 0 else 0.0
                        error_rates.append(round(er, 6))
                        burn_rates.append(round(er / budget_fraction, 3))
                        latency_p99s.append(
                            inc.slo_evaluation.latency_p99_ms if inc.slo_evaluation else None
                        )
        elif obs:
            sorted_obs = sorted(obs, key=lambda o: o.timestamp)
            n_buckets = min(len(sorted_obs), 30)
            chunk = max(1, (len(sorted_obs) + n_buckets - 1) // n_buckets)
            for idx, start in enumerate(range(0, len(sorted_obs), chunk)):
                bucket = sorted_obs[start : start + chunk]
                ts_val = bucket[0].timestamp
                try:
                    ts_label = datetime.fromtimestamp(ts_val, tz=timezone.utc).isoformat()
                except (OSError, ValueError, OverflowError):
                    ts_label = f"bucket-{idx}"
                tot = len(bucket)
                err = sum(1 for o in bucket if o.outcome != "success")
                er = (err / tot) if tot > 0 else 0.0
                lats = sorted(o.latency_ms for o in bucket if o.latency_ms is not None)
                p99 = lats[int(0.99 * (len(lats) - 1))] if lats else None
                timestamps.append(ts_label)
                error_rates.append(round(er, 6))
                burn_rates.append(round(er / budget_fraction, 3))
                latency_p99s.append(round(p99, 2) if p99 is not None else None)

    return {
        "incident_id": inc.id,
        "service": inc.service,
        "provenance": provenance,
        "objective": slo_cfg.objective if slo_cfg else None,
        "latency_objective_ms": slo_cfg.latency_objective_ms if slo_cfg else None,
        "thresholds": thresholds,
        "timestamps": timestamps,
        "error_rate": error_rates,
        "burn_rate": burn_rates,
        "latency_p99_ms": latency_p99s,
        "scrape_gap_indices": scrape_gap_indices,
        "point_count": len(timestamps),
    }


def _build_pipeline_health(container: Any) -> Dict[str, Any]:
    """Return live OTel/Prometheus/Loki/Tempo health, pipeline fault diagnostics, and worker status."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    store = _get_store(container)
    provenance = _telemetry_provenance(container)

    # Worker heartbeat & outbox queue age
    worker_state = store.get_error_budget_state("__worker_heartbeat__") or {}
    last_hb = worker_state.get("last_heartbeat")
    hb_age_s: Optional[float] = None
    if last_hb:
        try:
            hb_dt = datetime.fromisoformat(str(last_hb).replace("Z", "+00:00"))
            if hb_dt.tzinfo is None:
                hb_dt = hb_dt.replace(tzinfo=timezone.utc)
            hb_age_s = round(max(0.0, (now_dt - hb_dt).total_seconds()), 2)
        except ValueError:
            hb_age_s = None
    pending_outbox = int(worker_state.get("pending_outbox", 0))
    oldest_age_s = float(worker_state.get("oldest_outbox_age_seconds", 0.0))
    if hasattr(store, "get_outbox_stats"):
        try:
            stats = store.get_outbox_stats()
            pending_outbox = int(stats.get("pending", pending_outbox))
            oldest_age_s = float(stats.get("oldest_age_seconds", oldest_age_s))
        except Exception:
            pass
    worker_payload = {
        "last_heartbeat": last_hb,
        "heartbeat_age_seconds": hb_age_s,
        "outbox_pending": pending_outbox,
        "outbox_oldest_age_seconds": round(oldest_age_s, 2),
    }

    # Prefer adapter/container diagnose_pipeline_health() when available
    diag: Optional[Dict[str, Any]] = None
    for target in (
        container,
        getattr(container, "telemetry", None),
        getattr(container, "live_telemetry", None),
    ):
        if target is not None and hasattr(target, "diagnose_pipeline_health"):
            try:
                diag = target.diagnose_pipeline_health()
                break
            except Exception as exc:
                diag = {"degraded_mode": True, "error": str(exc)}
                break

    if diag is None:
        live = getattr(container, "live_telemetry", None)
        backends: Dict[str, Any] = {}
        degraded = False
        if provenance == "measured" and live is not None and hasattr(live, "check_readiness"):
            try:
                backends = live.check_readiness()
                degraded = any(not b.get("healthy", False) for b in backends.values())
            except Exception as exc:
                degraded = True
                backends = {"error": str(exc)}
        else:
            backends = {
                "fixture_telemetry": {"healthy": True, "mode": "fixture"},
            }
        diag = {
            "degraded_mode": degraded,
            "backends": backends,
            "faults": {
                "broken_traceparent": False,
                "split_tail_sampler": False,
                "dropped_exemplars": False,
            },
        }

    degraded_mode = bool(diag.get("degraded_mode", False))
    return {
        "status": "degraded" if degraded_mode else "healthy",
        "mode": "live" if provenance == "measured" else "fixture",
        "provenance": provenance,
        "degraded_mode": degraded_mode,
        "backends": diag.get("backends", {}),
        "faults": diag.get(
            "faults",
            {
                "broken_traceparent": False,
                "split_tail_sampler": False,
                "dropped_exemplars": False,
            },
        ),
        "worker": worker_payload,
        "evaluated_at": now_iso,
        "evaluated_at_bst": format_bst(now_iso),
    }


# ---------------------------------------------------------------------------
# Alert & PIR Computation Helpers (R13 / R14 / 14B)
# ---------------------------------------------------------------------------


def _compute_alerts(container: Any) -> List[Dict[str, Any]]:
    """Compute the 3 mandatory R13/14B alerts (firing/clearing state)."""
    store = _get_store(container)
    incidents = store.list_incidents()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    # Alert 1: SLO burn-rate threshold crossed
    firing_burn_incidents = [
        inc.id
        for inc in incidents
        if inc.status not in (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)
        and inc.slo_evaluation is not None
        and inc.slo_evaluation.paging
    ]
    alert_burn = {
        "id": "slo_burn_threshold_crossed",
        "name": "SLO Burn-Rate Threshold Crossed",
        "severity": "critical" if firing_burn_incidents else "info",
        "state": "firing" if firing_burn_incidents else "clear",
        "firing": bool(firing_burn_incidents),
        "value": len(firing_burn_incidents),
        "threshold": 1,
        "active_incidents": firing_burn_incidents,
        "summary": (
            f"Burn-rate paging threshold crossed on {len(firing_burn_incidents)} active incident(s)."
            if firing_burn_incidents
            else "All services within burn-rate paging thresholds."
        ),
        "evaluated_at": now_iso,
    }

    # Alert 2: Worker stall or outbox queue age
    worker_state = store.get_error_budget_state("__worker_heartbeat__") or {}
    last_hb = worker_state.get("last_heartbeat")
    hb_age_s: Optional[float] = None
    if last_hb:
        try:
            hb_dt = datetime.fromisoformat(str(last_hb).replace("Z", "+00:00"))
            if hb_dt.tzinfo is None:
                hb_dt = hb_dt.replace(tzinfo=timezone.utc)
            hb_age_s = max(0.0, (now_dt - hb_dt).total_seconds())
        except ValueError:
            hb_age_s = None
    pending_count = int(worker_state.get("pending_outbox", 0))
    oldest_age_s = float(worker_state.get("oldest_outbox_age_seconds", 0.0))
    if hasattr(store, "get_outbox_stats"):
        try:
            stats = store.get_outbox_stats()
            pending_count = int(stats.get("pending", pending_count))
            oldest_age_s = float(stats.get("oldest_age_seconds", oldest_age_s))
        except Exception:
            pass
    stall_threshold_s, queue_age_threshold_s = _worker_alert_thresholds(container)
    worker_stalled = (
        (hb_age_s is not None and hb_age_s > stall_threshold_s)
        or (oldest_age_s > queue_age_threshold_s)
    )
    alert_worker = {
        "id": "worker_stall_or_queue_age",
        "name": "Outbox Worker Stall / Queue Age",
        "severity": "warning" if worker_stalled else "info",
        "state": "firing" if worker_stalled else "clear",
        "firing": worker_stalled,
        "value": round(oldest_age_s if oldest_age_s > 0 else (hb_age_s or 0.0), 1),
        "threshold": queue_age_threshold_s,
        "worker_heartbeat_age_seconds": hb_age_s,
        "outbox_pending": pending_count,
        "outbox_oldest_age_seconds": oldest_age_s,
        "summary": (
            "Background outbox worker heartbeat is stale or queue age exceeded threshold."
            if worker_stalled
            else "Outbox worker healthy (or idle with no queued backlog)."
        ),
        "evaluated_at": now_iso,
    }

    # Alert 3: Self-heal controller revert conflict (Scenario G)
    self_heal_incidents: List[str] = []
    for inc in incidents:
        if inc.status in (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED):
            continue
        has_conflict = any(
            v.error_code == ErrorCode.SELF_HEAL_CONFLICT for v in inc.guardrail_verdicts
        ) or any(
            ev.event_type == AuditEventType.ACTION_REFUSED
            and "self_heal" in json.dumps(ev.details).lower()
            for ev in inc.audit_events
        )
        if has_conflict:
            self_heal_incidents.append(inc.id)
    notif = _get_notifications(container)
    if notif is not None and hasattr(notif, "get_alerts"):
        try:
            for ext_alert in notif.get_alerts():
                if ext_alert.get("id") == "self_heal_controller_revert" and ext_alert.get("firing"):
                    if ext_alert.get("incident_id") and ext_alert["incident_id"] not in self_heal_incidents:
                        self_heal_incidents.append(str(ext_alert["incident_id"]))
        except Exception:
            pass

    alert_self_heal = {
        "id": "self_heal_controller_revert",
        "name": "Self-Heal Controller Revert Conflict",
        "severity": "critical" if self_heal_incidents else "info",
        "state": "firing" if self_heal_incidents else "clear",
        "firing": bool(self_heal_incidents),
        "value": len(self_heal_incidents),
        "threshold": 1,
        "active_incidents": self_heal_incidents,
        "summary": (
            f"GitOps self-heal controller conflict detected on {len(self_heal_incidents)} incident(s); "
            "direct cluster patch blocked in favor of Git revert."
            if self_heal_incidents
            else "No active self-heal controller revert conflicts."
        ),
        "evaluated_at": now_iso,
    }

    return [alert_burn, alert_worker, alert_self_heal]


def _build_pir(inc: Incident) -> Dict[str, Any]:
    """Generate structured + markdown Post-Incident Review (PIR) for R14."""
    attr = inc.attribution
    slo = inc.slo_evaluation
    timeline = [
        {
            "timestamp": ev.timestamp,
            "timestamp_bst": format_bst(ev.timestamp),
            "event_type": ev.event_type.value,
            "actor": ev.actor,
            "summary": ev.summary,
        }
        for ev in inc.audit_events
    ]
    ruled_out = list(attr.ruled_out) if attr else []
    cause_summary = (
        f"{attr.object_kind}/{attr.object_name} ({attr.field}: "
        f"{attr.previous_value} -> {attr.current_value})"
        if attr and not attr.abstained
        else (attr.abstention_reason if attr else "Unattributed / pending review")
    )
    budget_consumed = (
        inc.budget_consumed_at_closure
        if inc.budget_consumed_at_closure is not None
        else (slo.error_budget_consumed_fraction if slo else 0.0)
    )

    md_lines = [
        f"# Post-Incident Review: {inc.id} — {inc.title}",
        "",
        f"- **Service**: `{inc.service}`",
        f"- **Severity**: `{inc.severity.value}`",
        f"- **Status**: `{inc.status.value}`",
        f"- **Opened (UTC / BST)**: `{inc.created_at}` / `{format_bst(inc.created_at)}`",
        f"- **Closed (UTC / BST)**: `{inc.closed_at or 'Open'}` / `{format_bst(inc.closed_at) or 'Open'}`",
        f"- **Error Budget Consumed**: `{budget_consumed:.4%}`",
        "",
        "## Root Cause Attribution",
        f"- **Attributed Cause**: {cause_summary}",
        (f"- **Evidence**: {len(attr.evidence)} linked items (no probability is claimed)" if attr else "- **Evidence**: none"),
        f"- **Change Event**: `{attr.change_event or 'None'}`" if attr else "- **Change Event**: `None`",
        "",
        "## Ruled-Out Hypotheses",
    ]
    if ruled_out:
        md_lines.extend(f"- {item}" for item in ruled_out)
    else:
        md_lines.append("- None recorded.")

    md_lines.extend(["", "## Timeline"])
    for item in timeline:
        md_lines.append(
            f"- `{item['timestamp_bst']}` **{item['event_type']}** ({item['actor']}): {item['summary']}"
        )

    md_lines.extend(["", "## Verification & Closure"])
    if inc.latest_verification:
        v = inc.latest_verification
        md_lines.append(
            f"- Verified: `{v.verified}` (cause_removed=`{v.cause_removed}`, "
            f"symptom_resolved=`{v.symptom_resolved}`) by `{v.actor}` — {v.notes}"
        )
    else:
        md_lines.append("- No verification recorded yet.")
    if inc.closure_summary:
        md_lines.append(f"- Closure summary: {inc.closure_summary}")

    return {
        "incident_id": inc.id,
        "title": inc.title,
        "service": inc.service,
        "severity": inc.severity.value,
        "status": inc.status.value,
        "created_at": inc.created_at,
        "created_at_bst": format_bst(inc.created_at),
        "closed_at": inc.closed_at,
        "closed_at_bst": format_bst(inc.closed_at),
        "error_budget_consumed_fraction": budget_consumed,
        "cause_summary": cause_summary,
        "abstained": bool(attr.abstained) if attr else False,
        "ruled_out": ruled_out,
        "verifications": serialize_domain(inc.verifications),
        "timeline": timeline,
        "markdown": "\n".join(md_lines),
    }


def _compute_calibration(container: Any) -> Dict[str, Any]:
    """Compute R14 calibration metrics and PIR summaries from stored incidents."""
    store = _get_store(container)
    incidents = store.list_incidents()
    total = len(incidents)
    attributed = sum(1 for i in incidents if i.attribution and not i.attribution.abstained)
    abstained = sum(1 for i in incidents if i.attribution and i.attribution.abstained)
    confirmed = sum(1 for i in incidents if i.attribution and i.attribution.confirmed_by)
    resolved = sum(1 for i in incidents if i.status == IncidentStatus.RESOLVED)
    escalated = sum(1 for i in incidents if i.status == IncidentStatus.ESCALATED)
    needs_review = sum(1 for i in incidents if i.status == IncidentStatus.NEEDS_REVIEW)

    approvals_granted = 0
    approvals_rejected = 0
    actions_executed = 0
    actions_replayed = 0
    actions_refused = 0
    guardrails_triggered = 0
    prompt_injections = 0

    for inc in incidents:
        prompt_injections += len(inc.prompt_injections_flagged)
        for ev in inc.audit_events:
            if ev.event_type == AuditEventType.APPROVAL_GRANTED:
                approvals_granted += 1
            elif ev.event_type == AuditEventType.APPROVAL_REJECTED:
                approvals_rejected += 1
            elif ev.event_type == AuditEventType.ACTION_EXECUTED:
                actions_executed += 1
            elif ev.event_type == AuditEventType.ACTION_REPLAYED:
                actions_replayed += 1
            elif ev.event_type == AuditEventType.ACTION_REFUSED:
                actions_refused += 1
            elif ev.event_type == AuditEventType.GUARDRAIL_TRIGGERED:
                guardrails_triggered += 1

    operator_corrections: List[Dict[str, Any]] = []
    if hasattr(store, "list_operator_corrections"):
        try:
            operator_corrections = list(store.list_operator_corrections())
        except Exception:
            operator_corrections = []

    # Evidence validity & attribution precision for R14 calibration
    total_evidence_refs = 0
    invalid_evidence_outputs = 0
    for inc in incidents:
        if inc.attribution:
            total_evidence_refs += len(inc.attribution.evidence)
        for gv in inc.guardrail_verdicts:
            if not gv.allowed and gv.layer == "output":
                invalid_evidence_outputs += 1

    evidence_checks = max(1, attributed + invalid_evidence_outputs)
    evidence_validity_rate = (
        round(attributed / evidence_checks, 4) if (attributed + invalid_evidence_outputs) > 0 else 1.0
    )
    attribution_precision = (
        round((confirmed or attributed) / attributed, 4) if attributed > 0 else 1.0
    )

    approval_total = approvals_granted + approvals_rejected
    return {
        "total_incidents": total,
        "resolved_incidents": resolved,
        "escalated_incidents": escalated,
        "needs_review_incidents": needs_review,
        "attributed_count": attributed,
        "abstained_count": abstained,
        "confirmed_attribution_count": confirmed,
        "attribution_precision": attribution_precision,
        "abstention_rate": round(abstained / total, 4) if total else 0.0,
        "evidence_validity_rate": evidence_validity_rate,
        "total_evidence_refs": total_evidence_refs,
        "approval_acceptance_rate": (
            round(approvals_granted / approval_total, 4) if approval_total else 1.0
        ),
        "approvals_granted": approvals_granted,
        "approvals_rejected": approvals_rejected,
        "actions_executed": actions_executed,
        "actions_replayed": actions_replayed,
        "actions_refused": actions_refused,
        "guardrails_triggered": guardrails_triggered,
        "prompt_injections_flagged": prompt_injections,
        "operator_corrections_count": len(operator_corrections),
        "operator_corrections_reused": len(operator_corrections),
        "operator_corrections": operator_corrections[:20],
        "pir_summaries": [
            {
                "incident_id": inc.id,
                "title": inc.title,
                "service": inc.service,
                "severity": inc.severity.value,
                "status": inc.status.value,
                "closed_at": inc.closed_at,
            }
            for inc in incidents
        ],
    }


def _render_prometheus_metrics(request: Request, container: Any) -> str:
    """Render Prometheus OpenMetrics text format for R13 meta-observability."""
    lines: List[str] = []
    api_metrics: _ApiMetrics = request.app.state.api_metrics
    store = _get_store(container)
    cfg_mgr = _get_config_manager(container)
    incidents = store.list_incidents()

    lines.append("# HELP chabagan_http_requests_total Total HTTP requests handled by API.")
    lines.append("# TYPE chabagan_http_requests_total counter")
    for (method, path, status), count in sorted(api_metrics.http_requests.items()):
        lines.append(
            f'chabagan_http_requests_total{{method="{method}",path="{path}",status="{status}"}} {count}'
        )

    lines.append("# HELP chabagan_http_request_duration_seconds_sum Total HTTP request duration.")
    lines.append("# TYPE chabagan_http_request_duration_seconds_sum counter")
    for (method, path), total_s in sorted(api_metrics.http_duration_sum.items()):
        lines.append(
            f'chabagan_http_request_duration_seconds_sum{{method="{method}",path="{path}"}} {total_s:.6f}'
        )

    inc_counts: Dict[Tuple[str, str, str], int] = {}
    guardrail_counts: Dict[str, int] = {}
    latest_slo_by_service: Dict[str, Any] = {}
    for inc in incidents:
        k = (inc.severity.value, inc.status.value, inc.service)
        inc_counts[k] = inc_counts.get(k, 0) + 1
        if inc.slo_evaluation is not None:
            latest_slo_by_service[inc.service] = inc.slo_evaluation
        for gv in inc.guardrail_verdicts:
            if not gv.allowed:
                guardrail_counts[gv.layer] = guardrail_counts.get(gv.layer, 0) + 1

    lines.append("# HELP chabagan_incidents_total Current incidents by severity, status, and service.")
    lines.append("# TYPE chabagan_incidents_total gauge")
    for (sev, status, svc), count in sorted(inc_counts.items()):
        lines.append(
            f'chabagan_incidents_total{{severity="{sev}",status="{status}",service="{svc}"}} {count}'
        )

    lines.append("# HELP chabagan_slo_burn_rate Current SLO burn rate per service.")
    lines.append("# TYPE chabagan_slo_burn_rate gauge")
    lines.append("# HELP chabagan_slo_error_budget_remaining Remaining SLO error budget fraction.")
    lines.append("# TYPE chabagan_slo_error_budget_remaining gauge")
    for svc, ev in sorted(latest_slo_by_service.items()):
        lines.append(f'chabagan_slo_burn_rate{{service="{svc}"}} {ev.burn_rate:.4f}')
        lines.append(
            f'chabagan_slo_error_budget_remaining{{service="{svc}"}} '
            f"{ev.error_budget_remaining_fraction:.6f}"
        )

    lines.append("# HELP chabagan_guardrail_triggers_total Blocked guardrail verdicts by layer.")
    lines.append("# TYPE chabagan_guardrail_triggers_total counter")
    for layer, count in sorted(guardrail_counts.items()):
        lines.append(f'chabagan_guardrail_triggers_total{{layer="{layer}"}} {count}')

    alerts = _compute_alerts(container)
    lines.append("# HELP chabagan_alerts_firing Whether each R13/14B alert is firing (1) or clear (0).")
    lines.append("# TYPE chabagan_alerts_firing gauge")
    for al in alerts:
        val = 1 if al["firing"] else 0
        lines.append(f'chabagan_alerts_firing{{alert="{al["id"]}"}} {val}')
        if al["id"] == "worker_stall_or_queue_age":
            lines.append("# HELP chabagan_outbox_pending_messages Pending transactional outbox messages.")
            lines.append("# TYPE chabagan_outbox_pending_messages gauge")
            lines.append(f'chabagan_outbox_pending_messages {al.get("outbox_pending", 0)}')
            lines.append("# HELP chabagan_outbox_oldest_age_seconds Age of oldest pending outbox message.")
            lines.append("# TYPE chabagan_outbox_oldest_age_seconds gauge")
            lines.append(
                f'chabagan_outbox_oldest_age_seconds {al.get("outbox_oldest_age_seconds", 0.0):.2f}'
            )
            hb_age = al.get("worker_heartbeat_age_seconds")
            if hb_age is not None:
                lines.append("# HELP chabagan_worker_heartbeat_age_seconds Seconds since last worker heartbeat.")
                lines.append("# TYPE chabagan_worker_heartbeat_age_seconds gauge")
                lines.append(f"chabagan_worker_heartbeat_age_seconds {hb_age:.2f}")

    kill_switch_val = 0
    if cfg_mgr is not None:
        kill_switch_val = 1 if cfg_mgr.get_agent_config().kill_switch else 0
    lines.append("# HELP chabagan_kill_switch_active Whether the global agent kill-switch is active.")
    lines.append("# TYPE chabagan_kill_switch_active gauge")
    lines.append(f"chabagan_kill_switch_active {kill_switch_val}")

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# FastAPI Application Factory
# ---------------------------------------------------------------------------


def _live_watch_tick(fastapi_app: FastAPI) -> Optional[str]:
    """One pass of the live-mesh watcher. Returns the new incident ID, if one was opened.

    It only detects: it opens an incident when the tier-1 page condition from slo.yaml is met
    on live Prometheus data, and only if no live incident for that service is still open.
    Approving, executing and merging stay with humans.
    """
    container = getattr(fastapi_app.state, "container", None)
    if container is None:
        return None
    cfg_mgr = _get_config_manager(container)
    if str((cfg_mgr.get_adapters_config().get("adapters") or {}).get("telemetry", "")).lower() != "mesh":
        return None
    service = _default_service(container)
    slo = cfg_mgr.get_slo(service)
    store = _get_store(container)
    for inc in store.list_incidents(service=service):
        if inc.scenario == "live-mesh" and inc.status not in (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED):
            return None
    ladder = list(slo.burn_rate_ladder or [])
    if not ladder:
        return None
    page = min(ladder, key=lambda w: w.tier)
    window = f"{max(1, int(page.short_minutes))}m"
    mesh = getattr(container, "mesh_telemetry", None)
    if mesh is None:
        return None
    base = f'istio_requests_total{{reporter="destination",destination_service="{service}"'
    query = (
        f'sum(increase({base},response_code=~"5.."}}[{window}])) / '
        f"sum(increase({base}}}[{window}]))"
    )
    try:
        payload = mesh._http_get_json(f"{mesh.prometheus_url}/api/v1/query", params={"query": query})
        result = (payload.get("data") or {}).get("result") or []
        error_rate = float(result[0]["value"][1]) if result else 0.0
    except Exception as exc:  # telemetry down: the watcher waits, it never guesses
        logger.warning("live watch: query failed: %s", exc)
        return None
    threshold = (1.0 - slo.objective) * page.factor
    firing = not math.isnan(error_rate) and error_rate > threshold
    if hasattr(container, "record_activity"):
        container.record_activity(
            {
                "at": datetime.now(timezone.utc).isoformat(),
                "kind": "watch_check",
                "service": service,
                "actor": "live-watch",
                "text": (
                    f"{service}: {error_rate:.2%} errors over {window} "
                    f"({'above' if firing else 'below'} the {threshold:.2%} page threshold)"
                ),
                "firing": firing,
            }
        )
    if not firing:  # NaN or below page
        return None
    pipeline = _get_pipeline(container)
    inc = pipeline.detect_and_process(service=service, slo_config=slo, scenario="live-mesh", actor="live-watch")
    fastapi_app.state.event_broker.publish(
        "scenario_completed", {"scenario_id": "live-mesh", "incident_id": inc.id, "source": "live-watch"}
    )
    logger.info("live watch: opened %s (error rate %.4f over %s)", inc.id, error_rate, window)
    return inc.id


def create_app(
    container: Any = None,
    config_dir: Optional[str | Path] = None,
    db_url: Optional[str] = None,
) -> FastAPI:
    """Create and configure the CHA-BAGAN OPS AI FastAPI application."""
    tracer = _init_tracer()

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        if getattr(fastapi_app.state, "container", None) is None:
            try:
                fastapi_app.state.container = _build_default_container(
                    config_dir=fastapi_app.state.config_dir,
                    db_url=fastapi_app.state.db_url,
                )
            except Exception as exc:
                logger.warning("Deferred runtime container init: %s", exc)
        watch_task: Optional[asyncio.Task[None]] = None
        interval = float(os.environ.get("LIVE_WATCH_INTERVAL_SECONDS", "0") or 0)
        container_ = getattr(fastapi_app.state, "container", None)
        if interval > 0 and container_ is not None:
            if hasattr(container_, "swap_adapters"):
                container_.swap_adapters({"telemetry": "mesh"})

            async def _watch_loop() -> None:
                while True:
                    try:
                        await asyncio.to_thread(_live_watch_tick, fastapi_app)
                    except Exception as exc:  # keep watching
                        logger.warning("live watch tick failed: %s", exc)
                    await asyncio.sleep(interval)

            watch_task = asyncio.create_task(_watch_loop())
            logger.info("live watch: every %.0fs on the live mesh", interval)
        try:
            yield
        finally:
            if watch_task is not None:
                watch_task.cancel()

    api = FastAPI(
        title="CHA-BAGAN OPS AI",
        version="2.0.0",
        description="SLO Burn-Rate Attribution, Guardrailed Remediation & Meta-Observability API",
        lifespan=lifespan,
    )

    api.state.container = container
    api.state.config_dir = config_dir
    api.state.db_url = db_url
    api.state.api_metrics = _ApiMetrics()
    api.state.event_broker = _LocalEventBroker()
    api.state.tracer = tracer
    api.state.revoked_tokens: Set[str] = set()

    # CORS for Vite dev server & local/HA stack (never combine wildcard '*' with allow_credentials=True)
    extra_origins = [
        o.strip()
        for o in os.environ.get("CORS_ALLOW_ORIGINS", "").split(",")
        if o.strip() and o.strip() != "*"
    ]
    api.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "http://localhost:8001",
            "http://127.0.0.1:8001",
            "http://localhost:8002",
            "http://127.0.0.1:8002",
            "http://localhost:8080",
            "http://127.0.0.1:8080",
            *extra_origins,
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _sync_shared_runtime_state(container: Any) -> None:
        """Pull shared SLO, adapter, and kill-switch overrides written by peer HA API instances."""
        store = _get_store(container)
        cfg_mgr = _get_config_manager(container)
        if store is None or cfg_mgr is None or not hasattr(store, "get_runtime_state"):
            return
        seen: Dict[str, str] = getattr(container, "_shared_state_ts", None) or {}
        container._shared_state_ts = seen

        try:
            slo_entry = store.get_runtime_state("slo_overrides")
            if slo_entry is not None:
                slo_data, ts = slo_entry
                if ts and seen.get("slo_overrides") != ts:
                    for svc_name, svc_updates in slo_data.items():
                        if isinstance(svc_updates, dict):
                            cfg_mgr.update_slo(service=svc_name, updates=svc_updates, persist=False)
                    seen["slo_overrides"] = ts

            adp_entry = store.get_runtime_state("adapter_overrides")
            if adp_entry is not None:
                adp_data, ts = adp_entry
                if ts and seen.get("adapter_overrides") != ts:
                    if hasattr(container, "swap_adapters"):
                        container.swap_adapters(adp_data)
                    else:
                        cfg_mgr.update_adapters(adp_data, persist=False)
                    seen["adapter_overrides"] = ts

            ks_entry = store.get_runtime_state("kill_switch")
            if ks_entry is not None:
                ks_data, ts = ks_entry
                if ts and seen.get("kill_switch") != ts:
                    if "active" in ks_data:
                        cfg_mgr.update_autonomy(kill_switch=bool(ks_data["active"]))
                    seen["kill_switch"] = ts
        except Exception:  # noqa: BLE001
            pass

    # HTTP metrics + OTel tracing middleware
    @api.middleware("http")
    async def observability_middleware(request: Request, call_next: Any) -> Any:
        start = time.perf_counter()
        request_id = request.headers.get("X-Request-ID") or f"REQ-{uuid.uuid4().hex[:16]}"
        request.state.request_id = request_id
        path = request.url.path
        if not path.startswith(("/assets/", "/healthz", "/metrics")) and path != "/":
            _sync_shared_runtime_state(getattr(request.app.state, "container", None))
        method = request.method.upper()
        mutating = method in ("POST", "PUT", "PATCH", "DELETE")
        body_obj: Any = None
        if mutating and path not in ("/",):
            raw = await request.body()
            if raw:
                try:
                    body_obj = json.loads(raw[:_AUDIT_MAX_BODY])
                except ValueError:
                    body_obj = {"non_json_bytes": len(raw)}
        span_name = f"{request.method} {path}"
        with tracer.start_as_current_span(span_name) as span:
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.target", path)
            response = await call_next(request)
            elapsed = time.perf_counter() - start
            span.set_attribute("http.status_code", response.status_code)
            api.state.api_metrics.record_request(
                request.method, path, response.status_code, elapsed
            )
        response.headers["X-Request-ID"] = request_id

        status = response.status_code
        skip = method == "OPTIONS" or path.startswith(_AUDIT_SKIP_PREFIXES) or (
            method == "GET" and "." in path.rsplit("/", 1)[-1]
        )
        always_read = method == "GET" and any(m in path for m in _AUDIT_ALWAYS_READ)
        log_it = not skip and (mutating or status in (401, 403) or always_read or _audit_reads_enabled())
        if log_it and method == "GET" and path == "/" :
            log_it = False
        if log_it:
            actor, role = _request_identity(request)
            details: Dict[str, Any] = {}
            if request.url.query:
                details["query"] = dict(request.query_params)
            if body_obj is not None:
                details["body"] = body_obj
            fields = {
                "category": "http",
                "action": f"{method} {request.scope.get('route').path if request.scope.get('route') else path}",
                "actor": actor,
                "role": role,
                "outcome": _outcome_for_status(status),
                "request_id": request_id,
                "method": method,
                "path": path,
                "status_code": status,
                "duration_ms": int(elapsed * 1000),
                "client_ip": request.client.host if request.client else "",
                "user_agent": request.headers.get("user-agent", ""),
                "incident_id": str((request.path_params or {}).get("incident_id", "")),
                "summary": f"{actor} ({role}) {method} {path} -> {status}",
                "details": details,
            }
            try:
                store = _get_store(_get_container(request))
                if hasattr(store, "append_ledger"):
                    await run_in_threadpool(lambda: store.append_ledger(**fields))
            except Exception:  # noqa: BLE001
                logger.exception("audit ledger write failed for %s %s", method, path)
        return response

    # -----------------------------------------------------------------------
    # Exception Handlers (exact examples/api/error-body.json shape)
    # -----------------------------------------------------------------------

    @api.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_error_body())

    @api.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = ".".join(str(p) for p in first.get("loc", []))
        msg = first.get("msg", "Invalid request payload")
        return JSONResponse(
            status_code=422,
            content={
                "error": ErrorCode.VALIDATION_ERROR.value,
                "message": f"Validation error on field '{loc}': {msg}" if loc else msg,
                "detail": "Check required fields, types, and allowed enum values.",
                "context": {"errors": errors},
            },
        )

    @api.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        code_map = {
            400: ErrorCode.VALIDATION_ERROR.value,
            401: ErrorCode.UNAUTHORIZED.value,
            403: ErrorCode.UNAUTHORIZED.value,
            404: ErrorCode.NOT_FOUND.value,
            409: ErrorCode.INVALID_STATE_TRANSITION.value,
            503: ErrorCode.SERVICE_UNAVAILABLE.value,
        }
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": code_map.get(exc.status_code, f"HTTP_{exc.status_code}"),
                "message": str(exc.detail),
                "detail": str(exc.detail),
            },
        )

    # -----------------------------------------------------------------------
    # 0. Authentication & RBAC Session Endpoints
    # -----------------------------------------------------------------------

    @api.get("/auth/accounts")
    def list_auth_accounts() -> Dict[str, Any]:
        """Return seeded demo operator accounts with RBAC permissions (no raw passwords)."""
        return {
            "accounts": [_build_user_profile(acc) for acc in SEEDED_OPERATOR_ACCOUNTS],
            "demo_password_env": "AUTH_DEMO_PASSWORD",
            "demo_hint": "Select an operator role card and sign in with the configured demo password.",
        }

    @api.post("/auth/login")
    def auth_login(request: Request, body: LoginRequest) -> Dict[str, Any]:
        """Authenticate operator credentials and issue a signed HMAC-SHA256 bearer token."""
        username = body.username.strip().lower()
        account = _ACCOUNTS_BY_USERNAME.get(username)
        expected_pw = _auth_demo_password()
        if account is None or not hmac.compare_digest(body.password, expected_pw):
            ledger_record(
                request, category="auth", action="login_failed", actor=username or "unknown",
                outcome="denied", summary=f"Failed sign-in attempt for '{username}'.",
                details={"username": username, "known_account": account is not None},
            )
            raise HTTPException(
                status_code=401,
                detail="Invalid username or password. Select one of the 4 seeded operator accounts.",
            )

        token, expires_at, claims = _sign_bearer_token(account)
        user_profile = _build_user_profile(account)

        ledger_record(
            request, category="auth", action="login_succeeded", actor=account["actor_id"],
            role=account["role"], outcome="success",
            summary=f"Operator '{account['actor_id']}' ({account['role']}) signed in.",
            details={"username": account["username"], "jti": claims["jti"], "expires_at": expires_at},
        )

        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_at": expires_at,
            "user": user_profile,
        }

    @api.get("/auth/me")
    def auth_me(request: Request) -> Dict[str, Any]:
        """Validate Authorization: Bearer <token> and return current authenticated operator."""
        bearer = _extract_bearer_token(request)
        if not bearer:
            raise HTTPException(
                status_code=401,
                detail="Missing Authorization: Bearer <token> header.",
            )
        claims = _verify_bearer_token(bearer, _get_revoked_tokens(request))
        account = _ACCOUNTS_BY_USERNAME.get(str(claims.get("sub", "")))
        if account is None:
            raise HTTPException(status_code=401, detail="Unknown operator account in token.")
        exp_iso = datetime.fromtimestamp(int(claims["exp"]), tz=timezone.utc).isoformat()
        return {
            "authenticated": True,
            "expires_at": exp_iso,
            "user": _build_user_profile(account),
        }

    @api.post("/auth/logout")
    def auth_logout(request: Request) -> Dict[str, Any]:
        """Revoke the current bearer token cleanly."""
        bearer = _extract_bearer_token(request)
        if bearer:
            try:
                claims = _verify_bearer_token(bearer, _get_revoked_tokens(request))
                jti = claims.get("jti")
                if jti:
                    _revoke_token(request, str(jti), int(claims.get("exp", 0)))
                ledger_record(
                    request, category="auth", action="logout", actor=str(claims.get("actor_id", claims.get("sub", ""))),
                    role=str(claims.get("role", "")), outcome="success", summary="Operator signed out; token revoked.",
                    details={"jti": jti},
                )
            except HTTPException:
                pass
        return {"logged_out": True}

    # -----------------------------------------------------------------------
    # 1. Core `docs/API.md` Endpoints (14)
    # -----------------------------------------------------------------------

    @api.get("/services")
    def list_services(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        metrics_port = _get_metrics_port(container)
        services = metrics_port.get_services() if metrics_port else []
        catalog = _service_catalog(container)
        rows = []
        for s in services:
            row = serialize_domain(s)
            if not row.get("owner"):
                row["owner"] = catalog.get(row.get("id", ""), {}).get("owner", "")
            rows.append(row)
        return {"count": len(rows), "services": rows}

    @api.get("/slo")
    def get_slo_config(
        request: Request,
        service: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")

        if service:
            all_slos = cfg_mgr.get_all_slos()
            if service not in all_slos:
                raise DomainError(
                    ErrorCode.NOT_FOUND,
                    f"Unknown service '{service}' in SLO configuration.",
                    detail="Query GET /services or GET /slo for configured services.",
                )
            slo_map = {service: all_slos[service]}
        else:
            slo_map = cfg_mgr.get_all_slos()

        services_payload: Dict[str, Any] = {}
        for svc_name, slo_cfg in slo_map.items():
            entry = serialize_domain(slo_cfg)
            entry["error_budget_state"] = store.get_error_budget_state(svc_name)
            services_payload[svc_name] = entry

        return {
            "services": services_payload,
            "default_service": next(iter(services_payload.keys()), _default_service(container)),
            "provenance": "implemented",
        }

    @api.put("/slo")
    def update_slo_config(request: Request, body: SloUpdateRequest) -> Dict[str, Any]:
        """Live SLO config update + recompute on stored incidents without re-ingest (R1)."""
        actor, role, _ = resolve_actor(request)
        require_permission(role, "update_slo")

        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        metrics_port = _get_metrics_port(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")

        target_service = body.service or _default_service(container)
        updates = body.model_dump(exclude_none=True, exclude={"service"})
        try:
            slo_before = serialize_domain(cfg_mgr.get_slo(target_service))
        except Exception:  # noqa: BLE001
            slo_before = None
        updated_slo = cfg_mgr.update_slo(service=target_service, updates=updates, persist=False)
        if hasattr(store, "set_runtime_state"):
            existing = (store.get_runtime_state("slo_overrides") or ({}, ""))[0]
            merged = dict(existing)
            svc_ov = dict(merged.get(target_service) or {})
            svc_ov.update(updates)
            merged[target_service] = svc_ov
            ts = store.set_runtime_state("slo_overrides", merged)
            seen = getattr(container, "_shared_state_ts", None)
            if isinstance(seen, dict):
                seen["slo_overrides"] = ts
        ledger_record(
            request, category="config", action="slo_updated", actor=actor, role=role, outcome="success",
            summary=f"SLO for {target_service} changed: {', '.join(sorted(updates)) or 'no fields'}",
            details={"service": target_service, "changes": updates, "before": slo_before,
                     "after": serialize_domain(updated_slo)},
        )

        # Recompute SLO evaluation on stored incidents for this service without re-ingest
        recomputed: List[Dict[str, Any]] = []
        pipeline = _get_pipeline(container)
        stored_incidents = store.list_incidents(service=target_service)

        from app.core.slo import SloEngine

        slo_engine = SloEngine()
        adapters_cfg = cfg_mgr.get_adapters_config() if hasattr(cfg_mgr, "get_adapters_config") else {}
        reading_mode = str((adapters_cfg.get("paths") or {}).get("reading_mode", "part1"))

        for inc in stored_incidents:
            if hasattr(pipeline, "recompute_incident_slo"):
                updated_inc = pipeline.recompute_incident_slo(inc.id, updated_slo)
                recomputed.append(
                    {
                        "incident_id": updated_inc.id,
                        "slo_evaluation": serialize_domain(updated_inc.slo_evaluation),
                    }
                )
            elif metrics_port is not None:
                obs = metrics_port.get_request_observations(target_service)
                if obs:
                    metric_series = metrics_port.get_metric_series(service=target_service)
                    inc_reading_mode = (
                        inc.slo_evaluation.reading_mode
                        if inc.slo_evaluation is not None
                        else reading_mode
                    )
                    new_eval = slo_engine.evaluate_observations(
                        observations=obs,
                        config=updated_slo,
                        metric_series=metric_series,
                        reading_mode=inc_reading_mode,
                    )
                else:
                    counters = metrics_port.get_counter_series()
                    new_eval = slo_engine.evaluate_counters(
                        counters=counters,
                        config=updated_slo,
                    )
                inc.slo_evaluation = new_eval
                inc.updated_at = _now_iso(container)
                store.save_incident(inc)
                store.save_error_budget_state(
                    target_service,
                    {
                        "objective": updated_slo.objective,
                        "sli": new_eval.sli,
                        "burn_rate": new_eval.burn_rate,
                        "error_budget_consumed_fraction": new_eval.error_budget_consumed_fraction,
                        "error_budget_remaining_fraction": new_eval.error_budget_remaining_fraction,
                        "paging": new_eval.paging,
                        "updated_at": inc.updated_at,
                    },
                )
                recomputed.append(
                    {
                        "incident_id": inc.id,
                        "slo_evaluation": serialize_domain(new_eval),
                    }
                )

        _emit_sse(
            request,
            "slo_updated",
            {"service": target_service, "objective": updated_slo.objective, "actor": actor},
        )
        return {
            "service": target_service,
            "slo": serialize_domain(updated_slo),
            "recomputed_incidents": recomputed,
            "provenance": "implemented",
        }

    @api.get("/observations")
    def get_observations(
        request: Request,
        service: Optional[str] = Query(default=None),
        window_start: Optional[str] = Query(default=None),
        window_end: Optional[str] = Query(default=None),
        trace_id: Optional[str] = Query(default=None),
        level: Optional[str] = Query(default=None),
        limit: int = Query(default=500, ge=1, le=5000),
    ) -> Dict[str, Any]:
        container = _get_container(request)
        target_service = service or _default_service(container)
        metrics_port = _get_metrics_port(container)
        log_port = _get_log_port(container)
        trace_port = _get_trace_port(container)

        obs = (
            metrics_port.get_request_observations(target_service, window_start, window_end)[:limit]
            if metrics_port
            else []
        )
        metrics = metrics_port.get_metric_series(service=target_service) if metrics_port else []
        counters = metrics_port.get_counter_series() if metrics_port else []
        logs = (
            log_port.query_logs(service=target_service, trace_id=trace_id, level=level)[:limit]
            if log_port
            else []
        )
        spans = (
            trace_port.query_spans(trace_id=trace_id, service=target_service)[:limit]
            if trace_port
            else []
        )
        ctx = metrics_port.get_context() if metrics_port else {}

        return {
            "service": target_service,
            "provenance": _telemetry_provenance(container),
            "request_observations": serialize_domain(obs),
            "metric_series": serialize_domain(metrics),
            "counter_series": serialize_domain(counters),
            "logs": serialize_domain(logs),
            "spans": serialize_domain(spans),
            "context": serialize_domain(ctx),
        }

    @api.get("/incidents")
    def list_incidents(
        request: Request,
        severity: Optional[str] = Query(default=None),
        status: Optional[str] = Query(default=None),
        service: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        container = _get_container(request)
        store = _get_store(container)
        sev_enum: Optional[Severity] = None
        if severity:
            try:
                sev_enum = Severity(severity)
            except ValueError as exc:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"Invalid severity filter '{severity}'.",
                    detail="Allowed values: SEV-1, SEV-2, SEV-3, UNATTRIBUTED.",
                ) from exc
        incidents = store.list_incidents(severity=sev_enum, status=status, service=service)
        return {
            "count": len(incidents),
            "incidents": [_serialize_incident(inc, container) for inc in incidents],
        }

    @api.get("/incidents/{incident_id}")
    def get_incident(request: Request, incident_id: str) -> Dict[str, Any]:
        container = _get_container(request)
        store = _get_store(container)
        inc = store.get_incident(incident_id)
        if inc is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Incident '{incident_id}' not found.",
                detail="Verify the incident ID via GET /incidents; never substitute another ID.",
            )
        return _serialize_incident(inc, container)

    @api.get("/incidents/{incident_id}/timeseries")
    def get_incident_timeseries(request: Request, incident_id: str) -> Dict[str, Any]:
        """Structured time-series points and configured 4-tier thresholds for UI charts."""
        container = _get_container(request)
        store = _get_store(container)
        inc = store.get_incident(incident_id)
        if inc is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Incident '{incident_id}' not found.",
                detail="Cannot build time series for an unknown incident ID.",
            )
        return _build_incident_timeseries(inc, container)

    @api.post("/incidents/{incident_id}/attribution")
    def post_attribution(
        request: Request, incident_id: str, body: AttributionRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "attribute")

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        prior_inc = container.store.get_incident(incident_id)
        prior_cause = ""
        if prior_inc is not None and prior_inc.attribution is not None:
            pa = prior_inc.attribution
            prior_cause = f"{pa.object_kind}/{pa.object_name}"
            if pa.field:
                prior_cause = f"{prior_cause}.{pa.field}"

        inc = pipeline.confirm_or_decline_attribution(
            incident_id=incident_id,
            actor=actor,
            confirm=body.confirm,
            object_kind=body.object_kind,
            object_name=body.object_name,
            field=body.field,
            previous_value=body.previous_value,
            current_value=body.current_value,
            change_event=body.change_event,
            ruled_out=body.ruled_out,
            reason=body.reason,
        )

        # R14: Persist operator attribution corrections / declines for future learning reuse
        if hasattr(container.store, "record_operator_correction"):
            new_cause = "NEEDS_REVIEW"
            if body.confirm and inc.attribution is not None:
                na = inc.attribution
                new_cause = f"{na.object_kind}/{na.object_name}"
                if na.field:
                    new_cause = f"{new_cause}.{na.field}"
            if (not body.confirm) or (prior_cause and new_cause != prior_cause):
                try:
                    container.store.record_operator_correction(
                        incident_id=inc.id,
                        service=inc.service,
                        original_cause=prior_cause or "unattributed",
                        corrected_cause=new_cause,
                        actor=actor,
                        notes=body.reason or "",
                    )
                except Exception:
                    pass

        _emit_sse(
            request,
            "incident_updated",
            {"incident_id": inc.id, "status": inc.status.value, "event": "attribution"},
        )
        return _serialize_incident(inc)

    @api.patch("/incidents/{incident_id}")
    def patch_incident(
        request: Request, incident_id: str, body: IncidentPatchRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "patch_incident")

        if body.severity is None and not body.move_to_review and body.autonomy_level is None:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "PATCH /incidents/{id} requires at least one of severity, move_to_review, or autonomy_level.",
                detail="Provide severity (with reason), move_to_review=true, or autonomy_level.",
            )

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        inc = pipeline.update_incident(
            incident_id=incident_id,
            actor=actor,
            severity=Severity(body.severity) if body.severity else None,
            reason=body.reason,
            move_to_review=body.move_to_review,
            autonomy_level=AutonomyLevel(body.autonomy_level) if body.autonomy_level else None,
        )
        _emit_sse(
            request,
            "incident_updated",
            {"incident_id": inc.id, "status": inc.status.value, "severity": inc.severity.value},
        )
        return _serialize_incident(inc)

    @api.post("/incidents/{incident_id}/plans")
    def post_plan(
        request: Request, incident_id: str, body: CreatePlanRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "plan")

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        actions_dicts = [a.model_dump(exclude_none=True) for a in body.actions]

        if body.edit_plan_id:
            plan = pipeline.edit_plan(
                incident_id=incident_id,
                plan_id=body.edit_plan_id,
                actor=actor,
                actions=actions_dicts,
                edit_reason=body.edit_reason or body.rationale,
            )
        else:
            plan = pipeline.create_plan(
                incident_id=incident_id,
                actor=actor,
                actions=actions_dicts,
                rationale=body.rationale,
            )
        _emit_sse(
            request,
            "plan_updated",
            {"incident_id": incident_id, "plan_id": plan.id, "status": plan.status},
        )
        return serialize_domain(plan)

    @api.post("/incidents/{incident_id}/approvals")
    def post_approval(
        request: Request, incident_id: str, body: ApprovalRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor, body_role=body.role)
        require_permission(role, "approve", human_only=True)

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        inc = pipeline.record_approval(
            incident_id=incident_id,
            actor=actor,
            decision=body.decision,
            plan_id=body.plan_id,
            action_id=body.action_id,
            reason=body.reason,
            role=role,
        )
        _emit_sse(
            request,
            "approval_recorded",
            {"incident_id": inc.id, "decision": body.decision, "actor": actor},
        )
        return _serialize_incident(inc)

    @api.get("/incidents/{incident_id}/work-log")
    def get_work_log(request: Request, incident_id: str) -> Dict[str, Any]:
        """Live steps the remediation agent has taken for this incident (read, write, branch, commit, PR)."""
        actor, role, _ = resolve_actor(request)
        require_permission(role, "read")
        adapter = _get_container(request).remediation
        events = adapter.progress_for(incident_id.upper()) if hasattr(adapter, "progress_for") else []
        return {"incident_id": incident_id, "events": events}

    @api.post("/incidents/{incident_id}/actions")
    def post_action(
        request: Request, incident_id: str, body: ExecuteActionRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor, body_role=body.role)
        require_permission(role, "execute")

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        result = pipeline.execute_action(
            incident_id=incident_id,
            plan_id=body.plan_id,
            action_id=body.action_id,
            actor=actor,
            idempotency_key=body.idempotency_key,
            role=role,
            dry_run=body.dry_run,
        )
        payload = serialize_domain(result)
        payload["event_type"] = (
            AuditEventType.ACTION_REPLAYED.value
            if result.replayed
            else AuditEventType.ACTION_EXECUTED.value
        )
        _emit_sse(
            request,
            payload["event_type"],
            {
                "incident_id": incident_id,
                "action_id": body.action_id,
                "replayed": result.replayed,
                "succeeded": result.succeeded,
            },
        )
        return payload

    @api.get("/incidents/{incident_id}/gitops")
    def get_incident_gitops(request: Request, incident_id: str) -> Dict[str, Any]:
        """R11: PR merge state and GitOps controller sync for this incident's PR actions."""
        container = _get_container(request)
        inc = _get_store(container).get_incident(incident_id)
        if inc is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Incident '{incident_id}' not found.")
        adapter = container.remediation
        items: List[Dict[str, Any]] = []
        for plan in inc.plans:
            for action in plan.actions:
                if not action.executed or not hasattr(adapter, "sync_status"):
                    continue
                if "/" not in action.target or not action.parameters.get("field"):
                    continue
                items.append({"plan_id": plan.id, "action_id": action.id, **adapter.sync_status(action)})
        return {
            "incident_id": incident_id,
            "remediation_adapter": getattr(adapter, "adapter_name", "unknown"),
            "actions": items,
        }

    _merge_failures: Dict[str, List[float]] = {}
    _MERGE_MAX_FAILURES = int(os.environ.get("MERGE_CODE_MAX_FAILURES", "5"))
    _MERGE_LOCKOUT_SECONDS = float(os.environ.get("MERGE_CODE_LOCKOUT_SECONDS", "600"))

    @api.post("/incidents/{incident_id}/gitops/merge")
    def merge_incident_gitops_pr(
        request: Request, incident_id: str, body: GitOpsMergeRequest
    ) -> Dict[str, Any]:
        """Human-only merge of this incident's GitOps PR, gated by a secret approval code.

        The code is compared in constant time against MERGE_APPROVAL_CODE (environment only,
        never stored, logged or returned). No code configured means merging here is disabled.
        GitHub's own merge API is used, so branch protection and required checks still apply.
        """
        import hmac
        import time as _time

        actor, role, is_human = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "approve", human_only=True)
        if not is_human:
            raise DomainError(ErrorCode.UNAUTHORIZED, "Only a human operator can merge a GitOps PR.")
        container = _get_container(request)
        pipeline = _get_pipeline(container)
        inc = _get_store(container).get_incident(incident_id)
        if inc is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Incident '{incident_id}' not found.")
        if container.config_manager.get_agent_config().kill_switch:
            raise DomainError(ErrorCode.APPROVAL_REQUIRED, "Kill switch is active; merging is blocked.")

        now = _time.time()
        recent = [t for t in _merge_failures.get(incident_id, []) if now - t < _MERGE_LOCKOUT_SECONDS]
        _merge_failures[incident_id] = recent
        if len(recent) >= _MERGE_MAX_FAILURES:
            raise DomainError(
                ErrorCode.UNAUTHORIZED,
                "Too many wrong approval codes for this incident; merging is locked for now.",
                detail=f"Try again after {int(_MERGE_LOCKOUT_SECONDS // 60)} minutes.",
            )

        expected = os.environ.get("MERGE_APPROVAL_CODE", "")
        if not expected:
            raise DomainError(
                ErrorCode.SERVICE_UNAVAILABLE,
                "Merging from CHA-BAGAN is disabled: no approval code is configured on the server.",
                detail="Set MERGE_APPROVAL_CODE in the server's environment, or merge the PR on GitHub.",
            )
        if not hmac.compare_digest(body.code.encode("utf-8"), expected.encode("utf-8")):
            _merge_failures[incident_id].append(now)
            pipeline.record_operator_event(
                incident_id,
                AuditEventType.GITOPS_MERGE_REFUSED,
                actor,
                f"GitOps merge refused for {actor}: wrong approval code",
                details={"role": role, "action_id": body.action_id},
            )
            raise DomainError(ErrorCode.UNAUTHORIZED, "Wrong approval code; the PR was not merged.")

        action = next(
            (a for p in inc.plans for a in p.actions if a.id == body.action_id and a.executed), None
        )
        if action is None:
            raise DomainError(ErrorCode.VALIDATION_ERROR, f"No executed GitOps action '{body.action_id}' on this incident.")
        adapter = container.remediation
        if not hasattr(adapter, "merge_pr"):
            raise DomainError(ErrorCode.VALIDATION_ERROR, "The active remediation adapter does not open real PRs.")
        result = adapter.merge_pr(action, merged_for=actor, reason=body.reason)
        _merge_failures.pop(incident_id, None)
        pipeline.record_operator_event(
            incident_id,
            AuditEventType.GITOPS_PR_MERGED if result.get("merged") else AuditEventType.GITOPS_MERGE_REFUSED,
            actor,
            (
                f"GitOps PR #{result.get('pr_number')} merged by {actor} ({role})"
                if result.get("merged")
                else f"GitHub refused the merge: {result.get('message')}"
            ),
            details={"role": role, "reason": body.reason, **{k: v for k, v in result.items() if k != "message"}},
        )
        _emit_sse(request, "gitops_merge", {"incident_id": incident_id, "merged": bool(result.get("merged"))})
        if not result.get("merged"):
            raise DomainError(
                ErrorCode.APPROVAL_REQUIRED,
                f"GitHub refused the merge: {result.get('message')}",
                detail="Usually required checks are still running or failed; wait for them and try again.",
            )
        return {"incident_id": incident_id, "actor": actor, **result}

    @api.post("/incidents/{incident_id}/verification")
    def post_verification(
        request: Request, incident_id: str, body: VerificationRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "verify")

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        if body.auto or (body.cause_removed is None and body.symptom_resolved is None):
            inc_for_slo = _get_store(container).get_incident(incident_id)
            cfg_mgr = _get_config_manager(container)
            svc = getattr(inc_for_slo, "service", None) or _default_service(container)
            result = pipeline.evaluate_verification(
                incident_id=incident_id,
                actor=actor,
                slo_config=cfg_mgr.get_slo(svc),
            )
            _emit_sse(
                request,
                "verification_recorded",
                {"incident_id": incident_id, "verified": result.verified, "auto": True},
            )
            return serialize_domain(result)
        if body.cause_removed is None or body.symptom_resolved is None:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "Provide both cause_removed and symptom_resolved, or set auto=true.",
            )
        # A human cannot declare recovery while telemetry exists to measure it: the platform must
        # observe the indicator recover. Manual verification remains only where no post-change
        # telemetry exists (recorded Part I scenarios), and is labelled as operator-asserted.
        metrics_port = _get_metrics_port(container)
        has_counters = False
        try:
            has_counters = bool(metrics_port is not None and metrics_port.get_counter_series())
        except Exception:
            has_counters = False
        if body.symptom_resolved and has_counters:
            raise DomainError(
                ErrorCode.CLOSURE_WITHOUT_VERIFICATION,
                "Recovery must be measured, not declared: telemetry is available for this incident.",
                detail="Use 'Measure from telemetry' (POST /incidents/{id}/verification with auto=true).",
            )
        if body.symptom_resolved and not has_counters:
            body.notes = (body.notes + " " if body.notes else "") + "[operator-asserted: no post-change telemetry in this recorded scenario]"
        result = pipeline.record_verification(
            incident_id=incident_id,
            actor=actor,
            cause_removed=body.cause_removed,
            symptom_resolved=body.symptom_resolved,
            post_error_rate=body.post_error_rate,
            post_burn_rate=body.post_burn_rate,
            notes=body.notes,
        )
        _emit_sse(
            request,
            "verification_recorded",
            {"incident_id": incident_id, "verified": result.verified},
        )
        return serialize_domain(result)

    @api.post("/incidents/{incident_id}/dismiss")
    def post_dismiss(request: Request, incident_id: str, body: DismissRequest) -> Dict[str, Any]:
        """Human-only: end an incident without remediation. Nothing is deleted from history."""
        actor, role, is_human = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "close", human_only=True)
        container = _get_container(request)
        inc = _get_pipeline(container).dismiss_incident(
            incident_id=incident_id, actor=actor, reason=body.reason, is_human=is_human
        )
        _emit_sse(request, "incident_dismissed", {"incident_id": inc.id, "actor": actor})
        return _serialize_incident(inc, container)

    @api.post("/incidents/{incident_id}/closure")
    def post_closure(
        request: Request, incident_id: str, body: ClosureRequest
    ) -> Dict[str, Any]:
        actor, role, is_human = resolve_actor(request, body_actor=body.actor)
        if not body.is_human or not is_human:
            raise DomainError(
                ErrorCode.UNAUTHORIZED,
                "Incident closure is human-only and cannot be performed by an automated agent.",
                detail=f"Retry with a human operator role ({_holders_of('close')}).",
            )
        require_permission(role, "close", human_only=True)

        container = _get_container(request)
        pipeline = _get_pipeline(container)
        inc = pipeline.close_incident(
            incident_id=incident_id,
            actor=actor,
            summary=body.summary,
            is_human=True,
        )
        _emit_sse(
            request,
            "incident_closed",
            {"incident_id": inc.id, "closed_by": actor},
        )
        return _serialize_incident(inc)

    @api.get("/revisions")
    def list_revisions(
        request: Request,
        path: Optional[str] = Query(default=None),
        source: Optional[str] = Query(default=None),
        object_name: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        container = _get_container(request)
        change_port = _get_change_port(container)
        sources = [source] if source else None
        revisions = (
            change_port.list_changes(sources=sources, path=path, object_name=object_name)
            if change_port
            else []
        )
        return {
            "count": len(revisions),
            "revisions": serialize_domain(revisions),
        }

    @api.get("/history/{entity_id}")
    def get_entity_history(request: Request, entity_id: str) -> Dict[str, Any]:
        container = _get_container(request)
        store = _get_store(container)
        events = store.get_history(entity_id)
        if not events and store.get_incident(entity_id) is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"No history or entity found for '{entity_id}'.",
                detail="Check the incident, plan, or action identifier.",
            )
        serialized = []
        for ev in events:
            item = serialize_domain(ev)
            item["timestamp_bst"] = format_bst(ev.timestamp)
            serialized.append(item)
        return {
            "entity_id": entity_id,
            "count": len(serialized),
            "events": serialized,
        }

    # -----------------------------------------------------------------------
    # 2. Platform & UI Endpoints
    # -----------------------------------------------------------------------

    @api.post("/incidents/detect-live")
    def detect_live_incident(
        request: Request,
        service: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        """Run the full pipeline on the real mesh (telemetry: mesh), not on fixtures."""
        actor, role, _ = resolve_actor(request)
        require_permission(role, "run_scenario")
        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        active = str((cfg_mgr.get_adapters_config().get("adapters") or {}).get("telemetry", "fixture")).lower()
        if active != "mesh" and hasattr(container, "swap_adapters"):
            container.swap_adapters({"telemetry": "mesh"})
        target = service or _default_service(container)
        pipeline = _get_pipeline(container)
        inc = pipeline.detect_and_process(
            service=target,
            slo_config=cfg_mgr.get_slo(target),
            scenario="live-mesh",
            actor="auto-agent",
        )
        _emit_sse(request, "scenario_completed", {"scenario_id": "live-mesh", "incident_id": inc.id})
        return {
            "scenario_id": "live-mesh",
            "dataset": "live",
            "provenance": "measured",
            "telemetry_adapter": "mesh",
            "incident": _serialize_incident(inc, container),
        }

    @api.get("/scenarios")
    def list_scenarios(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        scenarios: List[Dict[str, Any]] = []
        if hasattr(container, "list_scenarios"):
            scenarios = container.list_scenarios()
        else:
            metrics_port = _get_metrics_port(container)
            if metrics_port is not None and hasattr(metrics_port, "list_scenarios"):
                scenarios = metrics_port.list_scenarios()
            else:
                try:
                    from app.adapters.fixture_telemetry import list_scenarios as _list_fixture_scenarios

                    fx = getattr(container, "fixture_telemetry", None)
                    fx_dir = getattr(fx, "fixtures_dir", None)
                    scenarios = _list_fixture_scenarios(fixtures_dir=fx_dir)
                except Exception:
                    scenarios = []
        part1 = [s for s in scenarios if s.get("part") == "part1"]
        part2 = [s for s in scenarios if s.get("part") in ("part2", "agentic")]
        variants = [
            s
            for s in scenarios
            if s.get("part") == "variant" or s.get("dataset") == "variant"
        ]
        return {
            "count": len(scenarios),
            "provenance": "simulated",
            "groups": {
                "part1": part1,
                "part2": part2,
                "variants": variants,
            },
            "part1": part1,
            "part2": part2,
            "variants": variants,
            "scenarios": scenarios,
        }

    @api.post("/scenarios/{scenario_id}/run")
    def run_scenario(
        request: Request,
        scenario_id: str,
        dataset: str = Query(default="corrected"),
        service: Optional[str] = Query(default=None),
        fault_id: Optional[str] = Query(default=None),
        body: Optional[ScenarioRunRequest] = None,
    ) -> Dict[str, Any]:
        _, role, _ = resolve_actor(request, body_actor=body.actor if body else None)
        require_permission(role, "run_scenario")

        effective_dataset = (body.dataset if body and body.dataset else dataset).lower()
        if effective_dataset not in ("corrected", "original", "advanced", "variant"):
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                f"Invalid dataset '{effective_dataset}'.",
                detail="Allowed values: corrected, original, advanced, variant.",
            )

        container = _get_container(request)
        effective_service = (body.service if body and body.service else service) or _default_service(
            container
        )
        effective_fault = body.fault_id if body and body.fault_id else fault_id
        reasoning_override = body.reasoning_adapter if body else None

        if reasoning_override and hasattr(container, "swap_adapters"):
            container.swap_adapters({"reasoning": reasoning_override})

        if hasattr(container, "run_scenario"):
            inc = container.run_scenario(
                scenario_id=scenario_id,
                dataset=effective_dataset,
                service=effective_service,
                actor="auto-agent",
                fault_id=effective_fault,
            )
        else:
            if hasattr(container, "load_scenario"):
                container.load_scenario(scenario_id, dataset=effective_dataset)
            else:
                telemetry = _get_metrics_port(container)
                if telemetry is not None and hasattr(telemetry, "load_scenario"):
                    telemetry.load_scenario(scenario_id, dataset=effective_dataset)
            if effective_fault and hasattr(container, "set_fault_id"):
                container.set_fault_id(effective_fault)
            cfg_mgr = _get_config_manager(container)
            slo_cfg = cfg_mgr.get_slo(effective_service) if cfg_mgr else None
            # A recorded scenario is always analysed from its fixture, even while the
            # operator has switched telemetry to a live source; restore it afterwards.
            active_tel = (
                str((cfg_mgr.get_adapters_config().get("adapters") or {}).get("telemetry", "fixture")).lower()
                if cfg_mgr is not None
                else "fixture"
            )
            swapped = active_tel != "fixture" and hasattr(container, "swap_adapters")
            if swapped:
                container.swap_adapters({"telemetry": "fixture"})
            try:
                pipeline = _get_pipeline(container)
                inc = pipeline.detect_and_process(
                    service=effective_service,
                    slo_config=slo_cfg,
                    scenario=scenario_id,
                    actor="auto-agent",
                )
            finally:
                if swapped:
                    container.swap_adapters({"telemetry": active_tel})

        _emit_sse(
            request,
            "scenario_completed",
            {
                "scenario_id": scenario_id,
                "dataset": effective_dataset,
                "incident_id": inc.id,
                "severity": inc.severity.value,
                "status": inc.status.value,
            },
        )
        return {
            "scenario_id": scenario_id,
            "dataset": effective_dataset,
            "provenance": _telemetry_provenance(container),
            "incident": _serialize_incident(inc, container),
        }

    @api.get("/config/adapters")
    def get_adapters_config(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")
        cfg = cfg_mgr.get_adapters_config()
        llm_cfg = cfg.get("llm") or {}
        supported_models = list(llm_cfg.get("supported_local_models") or [])
        active_model = llm_cfg.get("model")
        if active_model and active_model not in supported_models:
            supported_models.insert(0, active_model)
        return {
            "adapters": cfg.get("adapters", {}),
            "paths": cfg.get("paths", {}),
            "llm_model": active_model,
            "llm_provider": llm_cfg.get("provider"),
            "llm_endpoint": llm_cfg.get("endpoint"),
            "supported_local_models": supported_models,
            "llm": {
                "provider": llm_cfg.get("provider"),
                "model": active_model,
                "endpoint": llm_cfg.get("endpoint"),
                "supported_local_models": supported_models,
            },
            "available": {
                "telemetry": ["fixture", "stack", "mesh"],
                "reasoning": ["rules", "llm", "fault"],
                "remediation": ["simulated", "git_pr", "gitops"],
                "store": ["sqlite", "postgres", "memory"],
                "notifications": ["log", "webhook", "event_bus"],
                "llm_models": supported_models,
            },
        }

    @api.put("/config/adapters")
    def put_adapters_config(
        request: Request, body: AdapterConfigUpdateRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request)
        require_permission(role, "update_adapters")

        container = _get_container(request)
        raw_updates = body.model_dump(exclude_none=True)
        _cfg_mgr_before = _get_config_manager(_get_container(request))
        try:
            adapters_before = json.loads(json.dumps(_cfg_mgr_before.get_adapters_config(), default=str))
        except Exception:  # noqa: BLE001
            adapters_before = None
        if not raw_updates:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "No adapter fields specified for update.",
                detail="Provide at least one of telemetry, reasoning, remediation, reading_mode, or llm_model.",
            )

        updates: Dict[str, Any] = {
            k: v
            for k, v in raw_updates.items()
            if k not in ("llm_model", "llm_provider", "llm")
        }
        llm_patch: Dict[str, Any] = dict(raw_updates.get("llm") or {})
        if "llm_model" in raw_updates:
            llm_patch["model"] = raw_updates["llm_model"]
        if "llm_provider" in raw_updates:
            llm_patch["provider"] = raw_updates["llm_provider"]
        if llm_patch:
            updates["llm"] = llm_patch

        if hasattr(container, "swap_adapters"):
            updated_cfg = container.swap_adapters(updates)
        else:
            cfg_mgr = _get_config_manager(container)
            if cfg_mgr is None:
                raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")
            updated_cfg = cfg_mgr.update_adapters(updates, persist=False)

        store = _get_store(container)
        if store is not None and hasattr(store, "set_runtime_state"):
            persisted_adp: Dict[str, Any] = dict(updated_cfg.get("adapters") or {})
            if (updated_cfg.get("paths") or {}).get("reading_mode"):
                persisted_adp["reading_mode"] = updated_cfg["paths"]["reading_mode"]
            if updated_cfg.get("llm"):
                persisted_adp["llm"] = {
                    k: updated_cfg["llm"][k]
                    for k in ("model", "provider", "endpoint")
                    if k in updated_cfg["llm"]
                }
            ts = store.set_runtime_state("adapter_overrides", persisted_adp)
            seen = getattr(container, "_shared_state_ts", None)
            if isinstance(seen, dict):
                seen["adapter_overrides"] = ts

        llm_cfg = updated_cfg.get("llm") or {}
        supported_models = list(llm_cfg.get("supported_local_models") or [])
        active_model = llm_cfg.get("model")
        if active_model and active_model not in supported_models:
            supported_models.insert(0, active_model)

        _emit_sse(
            request,
            "adapters_swapped",
            {
                "actor": actor,
                "adapters": updated_cfg.get("adapters", {}),
                "llm_model": active_model,
            },
        )
        _swap_result = {
            "adapters": updated_cfg.get("adapters", {}),
            "paths": updated_cfg.get("paths", {}),
            "llm_model": active_model,
            "llm_provider": llm_cfg.get("provider"),
            "supported_local_models": supported_models,
            "swapped_by": actor,
        }
        try:
            adapters_after = json.loads(json.dumps(_cfg_mgr_before.get_adapters_config(), default=str))
        except Exception:  # noqa: BLE001
            adapters_after = None
        ledger_record(
            request, category="config", action="adapters_updated", actor=actor, role=role, outcome="success",
            summary=f"Adapters changed: {', '.join(sorted(raw_updates))}",
            details={"changes": raw_updates, "before": (adapters_before or {}).get("adapters"),
                     "after": (adapters_after or {}).get("adapters"),
                     "llm_before": (adapters_before or {}).get("llm"), "llm_after": (adapters_after or {}).get("llm")},
        )
        return _swap_result

    @api.get("/agent/status")
    def get_agent_status(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")
        agent_cfg = cfg_mgr.get_agent_config()
        adapters_cfg = (
            cfg_mgr.get_adapters_config() if hasattr(cfg_mgr, "get_adapters_config") else {}
        )
        llm_cfg = adapters_cfg.get("llm") or {}
        supported_models = list(llm_cfg.get("supported_local_models") or [])
        active_model = llm_cfg.get("model")
        if active_model and active_model not in supported_models:
            supported_models.insert(0, active_model)

        incidents = store.list_incidents()
        active = [i for i in incidents if i.status not in (IncidentStatus.RESOLVED, IncidentStatus.DISMISSED)]
        return {
            "reasoning_adapter": agent_cfg.reasoning_adapter,
            "llm_model": active_model,
            "llm_provider": llm_cfg.get("provider"),
            "supported_local_models": supported_models,
            "autonomy_default": agent_cfg.autonomy_default.value,
            "per_action_autonomy": {k: v.value for k, v in agent_cfg.per_action_autonomy.items()},
            "kill_switch": agent_cfg.kill_switch,
            "budgets": serialize_domain(agent_cfg.budgets),
            "approvals": serialize_domain(agent_cfg.approvals),
            "active_incidents": len(active),
            "total_incidents": len(incidents),
            "timestamp": _now_iso(container),
        }

    @api.post("/admin/reset")
    def post_admin_reset(
        request: Request,
        seed: bool = Query(default=False),
        body: Optional[AdminResetRequest] = None,
    ) -> Dict[str, Any]:
        """Wipe stored incidents/audit/outbox/idempotency state and optionally seed clean scenarios."""
        actor, role, _ = resolve_actor(request)
        require_permission(role, "kill_switch", human_only=True)

        container = _get_container(request)
        store = _get_store(container)
        cfg_mgr = _get_config_manager(container)

        if hasattr(store, "reset_all"):
            store.reset_all()
        elif hasattr(store, "engine"):
            from sqlalchemy import text

            with store.engine.begin() as conn:
                for table in (
                    "operator_corrections",
                    "error_budget_state",
                    "idempotency_records",
                    "outbox_messages",
                    "audit_events",
                    "incidents",
                ):
                    try:
                        conn.execute(text(f"DELETE FROM {table}"))
                    except Exception:
                        pass

        # Ensure global kill switch is cleared on demo reset
        if cfg_mgr is not None and hasattr(cfg_mgr, "update_autonomy"):
            cfg_mgr.update_autonomy(kill_switch=False)

        effective_seed = body.seed if (body and body.seed is not None) else seed
        custom_scenarios = body.scenarios if (body and body.scenarios) else None
        # Narrative default seed: A (AWAITING_APPROVAL), E (RESOLVED), F (Safety-Blocked), P (NEEDS_REVIEW), Q (Injection)
        seed_plan: List[Tuple[str, str, bool]] = (
            [(s, "corrected", False) for s in custom_scenarios]
            if custom_scenarios
            else [
                ("A", "corrected", False),
                ("E", "corrected", True),
                ("F", "corrected", False),
                ("P", "advanced", False),
                ("Q", "advanced", False),
            ]
        )
        seeded_incidents: List[Dict[str, Any]] = []

        if effective_seed:
            target_service = _default_service(container)
            pipeline = _get_pipeline(container)
            for scen_id, scen_ds, mark_resolved in seed_plan:
                if hasattr(container, "run_scenario"):
                    inc = container.run_scenario(
                        scenario_id=scen_id,
                        dataset=scen_ds,
                        service=target_service,
                        actor="auto-agent",
                    )
                else:
                    if hasattr(container, "load_scenario"):
                        container.load_scenario(scen_id, dataset=scen_ds)
                    else:
                        telemetry = _get_metrics_port(container)
                        if telemetry is not None and hasattr(telemetry, "load_scenario"):
                            telemetry.load_scenario(scen_id, dataset=scen_ds)
                    slo_cfg = cfg_mgr.get_slo(target_service) if cfg_mgr else None
                    inc = pipeline.detect_and_process(
                        service=target_service,
                        slo_config=slo_cfg,
                        scenario=scen_id,
                        actor="auto-agent",
                    )
                if mark_resolved and inc.status != IncidentStatus.RESOLVED:
                    try:
                        if inc.active_plan:
                            pipeline.record_approval(
                                incident_id=inc.id,
                                actor=actor,
                                decision="approve",
                                plan_id=inc.active_plan.id,
                                reason="Baseline demo incident approved",
                                role=role,
                            )
                            if inc.active_plan.actions:
                                act = inc.active_plan.actions[0]
                                try:
                                    pipeline.execute_action(
                                        incident_id=inc.id,
                                        plan_id=inc.active_plan.id,
                                        action_id=act.id,
                                        actor=actor,
                                        idempotency_key=act.idempotency_key,
                                        role=role,
                                    )
                                except Exception:
                                    pass
                        pipeline.record_verification(
                            incident_id=inc.id,
                            actor=actor,
                            cause_removed=True,
                            symptom_resolved=True,
                            notes="Verified baseline recovery during demo seed.",
                        )
                        inc = pipeline.close_incident(
                            incident_id=inc.id,
                            actor=actor,
                            summary="Resolved baseline incident for demo walkthrough.",
                            is_human=True,
                        )
                    except Exception:
                        pass
                seeded_incidents.append(
                    {
                        "scenario_id": scen_id,
                        "incident_id": inc.id,
                        "severity": inc.severity.value,
                        "status": inc.status.value,
                    }
                )

        _emit_sse(
            request,
            "demo_reset",
            {"actor": actor, "seeded": bool(effective_seed), "count": len(seeded_incidents)},
        )
        return {
            "reset": True,
            "seeded": bool(effective_seed),
            "seeded_incidents": seeded_incidents,
            "actor": actor,
            "timestamp": _now_iso(container),
        }

    @api.put("/agent/autonomy")
    def put_agent_autonomy(
        request: Request, body: AutonomyUpdateRequest
    ) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "update_autonomy", human_only=True)

        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")

        updated = cfg_mgr.update_autonomy(
            default_level=body.default,
            per_action=body.per_action,
        )
        store.append_audit_event(
            AuditEvent(
                id=f"EVT-{uuid.uuid4().hex[:10]}",
                entity_id="platform-agent",
                incident_id="platform-agent",
                event_type=AuditEventType.AUTONOMY_CHANGED,
                timestamp=_now_iso(container),
                actor=actor,
                summary=(
                    f"Autonomy updated: default={updated.autonomy_default.value}"
                    + (f" ({body.reason})" if body.reason else "")
                ),
                details={
                    "default": updated.autonomy_default.value,
                    "per_action": {k: v.value for k, v in updated.per_action_autonomy.items()},
                    "reason": body.reason,
                },
            )
        )
        _emit_sse(
            request,
            "autonomy_changed",
            {"default": updated.autonomy_default.value, "actor": actor},
        )
        return {
            "autonomy_default": updated.autonomy_default.value,
            "per_action_autonomy": {k: v.value for k, v in updated.per_action_autonomy.items()},
            "kill_switch": updated.kill_switch,
        }

    @api.post("/agent/kill-switch")
    def post_kill_switch(request: Request, body: KillSwitchRequest) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request, body_actor=body.actor)
        require_permission(role, "kill_switch", human_only=True)

        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        if cfg_mgr is None:
            raise DomainError(ErrorCode.SERVICE_UNAVAILABLE, "Config manager unavailable.")

        updated = cfg_mgr.update_autonomy(kill_switch=body.active)
        if hasattr(store, "set_runtime_state"):
            ts = store.set_runtime_state("kill_switch", {"active": bool(body.active)})
            seen = getattr(container, "_shared_state_ts", None)
            if isinstance(seen, dict):
                seen["kill_switch"] = ts
        store.append_audit_event(
            AuditEvent(
                id=f"EVT-{uuid.uuid4().hex[:10]}",
                entity_id="platform-agent",
                incident_id="platform-agent",
                event_type=AuditEventType.KILL_SWITCH_ACTIVATED,
                timestamp=_now_iso(container),
                actor=actor,
                summary=(
                    f"Kill switch {'ACTIVATED (all autonomy dropped to L0)' if body.active else 'DEACTIVATED'}"
                    + (f": {body.reason}" if body.reason else "")
                ),
                details={"active": body.active, "reason": body.reason},
            )
        )
        _emit_sse(
            request,
            "kill_switch_changed",
            {"active": body.active, "actor": actor, "reason": body.reason},
        )
        return {
            "kill_switch": updated.kill_switch,
            "effective_autonomy": (
                AutonomyLevel.L0.value if updated.kill_switch else updated.autonomy_default.value
            ),
            "actor": actor,
        }

    @api.get("/alerts")
    def get_alerts(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        alerts = _compute_alerts(container)
        firing_count = sum(1 for a in alerts if a["firing"])
        return {
            "firing_count": firing_count,
            "alerts": alerts,
        }

    @api.get("/calibration")
    def get_calibration(request: Request) -> Dict[str, Any]:
        container = _get_container(request)
        return _compute_calibration(container)

    @api.get("/incidents/{incident_id}/pir", response_model=None)
    def get_incident_pir(
        request: Request,
        incident_id: str,
        format: str = Query(default="json"),
    ) -> Any:
        container = _get_container(request)
        store = _get_store(container)
        inc = store.get_incident(incident_id)
        if inc is None:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Incident '{incident_id}' not found.",
                detail="Cannot generate PIR for an unknown incident ID.",
            )

        pir = _build_pir(inc)
        pir["provenance"] = _telemetry_provenance(container)

        # Enrich with R14 operator corrections if available
        if hasattr(store, "list_operator_corrections"):
            try:
                corrections = list(store.list_operator_corrections())
                pir["operator_corrections"] = corrections
                if corrections:
                    extra_lines = ["", "## Operator Corrections (R14 Learning)"]
                    for corr in corrections[:10]:
                        extra_lines.append(f"- {json.dumps(corr)}")
                    pir["markdown"] = pir["markdown"] + "\n" + "\n".join(extra_lines)
            except Exception:
                pir["operator_corrections"] = []

        # Allow adapter/container custom PIR formatter override if provided
        for target in (container, getattr(container, "telemetry", None)):
            if target is not None and hasattr(target, "format_pir_markdown"):
                try:
                    custom_md = target.format_pir_markdown(
                        inc, operator_corrections=pir.get("operator_corrections", [])
                    )
                    if isinstance(custom_md, str) and custom_md.strip():
                        pir["markdown"] = custom_md
                    break
                except Exception:
                    pass

        fmt = format.strip().lower()
        if fmt not in ("json", "markdown"):
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                f"Unsupported PIR format '{format}'.",
                detail="Allowed values: json, markdown.",
            )

        if fmt == "markdown":
            return PlainTextResponse(
                content=pir["markdown"],
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="pir-{incident_id}.md"'},
            )
        return pir

    @api.get("/pipeline/health")
    def get_pipeline_health(request: Request) -> Dict[str, Any]:
        """Live OTel/Prometheus/Loki/Tempo reachability, fault diagnostics & worker heartbeat."""
        container = _get_container(request)
        return _build_pipeline_health(container)

    @api.get("/events")
    async def stream_events(request: Request) -> StreamingResponse:
        """Server-Sent Events (SSE) stream for live UI updates."""
        broker: _LocalEventBroker = request.app.state.event_broker
        queue = broker.subscribe()

        async def event_generator() -> AsyncIterator[str]:
            try:
                hello = {
                    "type": "connected",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "data": {"service": "cha-bagan-ops-ai"},
                }
                yield f"event: connected\ndata: {json.dumps(hello)}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                        ev_type = msg.get("type", "message")
                        yield f"event: {ev_type}\ndata: {json.dumps(msg)}\n\n"
                    except asyncio.TimeoutError:
                        hb = {"timestamp": datetime.now(timezone.utc).isoformat()}
                        yield f"event: heartbeat\ndata: {json.dumps(hb)}\n\n"
            finally:
                broker.unsubscribe(queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # -----------------------------------------------------------------------
    # 3. Health, Readiness & Prometheus Metrics (R13)
    # -----------------------------------------------------------------------

    @api.get("/healthz")
    def healthz() -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        return {
            "status": "ok",
            "service": "cha-bagan-ops-ai",
            "timestamp": now,
            "timestamp_bst": format_bst(now),
        }

    @api.get("/readyz")
    def readyz(request: Request) -> JSONResponse:
        now = datetime.now(timezone.utc).isoformat()
        db_ok = False
        db_detail = "ok"
        telemetry_ok = True
        telemetry_detail = "ok"
        worker_info: Dict[str, Any] = {"status": "unknown"}

        try:
            container = _get_container(request)
            store = _get_store(container)
            if hasattr(store, "ping"):
                db_ok = bool(store.ping())
            else:
                store.list_incidents()
                db_ok = True

            worker_state = store.get_error_budget_state("__worker_heartbeat__") or {}
            worker_info = {
                "last_heartbeat": worker_state.get("last_heartbeat"),
                "pending_outbox": worker_state.get("pending_outbox", 0),
            }

            metrics_port = _get_metrics_port(container)
            if metrics_port is not None and hasattr(metrics_port, "health_check"):
                try:
                    t_status = metrics_port.health_check()
                    telemetry_ok = bool(t_status.get("ok", True))
                    telemetry_detail = str(t_status.get("detail", "ok"))
                except Exception as t_exc:
                    telemetry_ok = False
                    telemetry_detail = str(t_exc)
        except Exception as exc:
            db_ok = False
            db_detail = str(exc)

        if not db_ok:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "database": {"ok": False, "detail": db_detail},
                    "telemetry": {"ok": telemetry_ok, "detail": telemetry_detail},
                    "worker": worker_info,
                    "timestamp": now,
                },
            )

        overall = "ready" if telemetry_ok else "degraded"
        return JSONResponse(
            status_code=200,
            content={
                "status": overall,
                "database": {"ok": True, "detail": db_detail},
                "telemetry": {"ok": telemetry_ok, "detail": telemetry_detail},
                "worker": worker_info,
                "timestamp": now,
            },
        )

    @api.get("/metrics")
    def prometheus_metrics(request: Request) -> PlainTextResponse:
        container = _get_container(request)
        body = _render_prometheus_metrics(request, container)
        return PlainTextResponse(
            content=body,
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    # -----------------------------------------------------------------------
    # 3b. Live Target Service Mesh Bridge (`TARGET_MESH_URL`, e.g. :9100)
    # -----------------------------------------------------------------------
    _ALLOWED_LIVE_FAULTS = {"connection-pool", "canary-fail", "latency"}

    def _target_mesh_url() -> str:
        return os.environ.get("TARGET_MESH_URL", "http://127.0.0.1:9100").rstrip("/")

    @api.get("/mesh/live/state")
    def get_live_mesh_state() -> Dict[str, Any]:
        target_url = _target_mesh_url()
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(f"{target_url}/mesh/state")
                if resp.status_code == 200:
                    data = resp.json()
                    data["connected"] = True
                    data["target_url"] = target_url
                    return data
        except Exception as exc:
            return {"connected": False, "target_url": target_url, "detail": str(exc)}
        return {"connected": False, "target_url": target_url, "detail": "unreachable"}

    @api.post("/mesh/live/chaos/{fault}")
    def trigger_live_mesh_chaos(fault: str, request: Request) -> Dict[str, Any]:
        _actor, role, _is_human = resolve_actor(request)
        require_permission(role, "execute", human_only=True)
        if fault not in _ALLOWED_LIVE_FAULTS:
            raise HTTPException(
                status_code=400,
                detail={"error": "INVALID_FAULT", "message": f"Allowed faults: {sorted(_ALLOWED_LIVE_FAULTS)}"},
            )
        target_url = _target_mesh_url()
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(f"{target_url}/mesh/chaos/{fault}")
                resp.raise_for_status()
                return {"ok": True, "fault": fault, "target_url": target_url, "result": resp.json()}
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail={"error": "TARGET_MESH_UNREACHABLE", "message": str(exc)},
            ) from exc

    @api.post("/mesh/live/rollback")
    def execute_live_mesh_rollback(request: Request) -> Dict[str, Any]:
        _actor, role, _is_human = resolve_actor(request)
        require_permission(role, "execute", human_only=True)
        container = _get_container(request)
        if container.config_manager.get_agent_config().kill_switch:
            return JSONResponse(
                status_code=409,
                content={
                    "error": "KILL_SWITCH_ACTIVE",
                    "message": "Global kill switch is active (L0); live mesh rollback blocked.",
                    "detail": "Deactivate kill switch before executing live rollback.",
                },
            )
        target_url = _target_mesh_url()
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(f"{target_url}/mesh/rollback")
                resp.raise_for_status()
                return {"ok": True, "action": "live_mesh_rollback", "target_url": target_url, "result": resp.json()}
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail={"error": "TARGET_MESH_UNREACHABLE", "message": str(exc)},
            ) from exc

    # -----------------------------------------------------------------------
    # 3c. Operator views: audit log, changes, logs, per-service charts
    # -----------------------------------------------------------------------

    @api.post("/assistant/chat")
    def assistant_chat(request: Request, body: Dict[str, Any]) -> Dict[str, Any]:
        """Read-only Q&A over the platform's data, with cited sources. It cannot take actions."""
        from app.adapters.assistant import build_assistant

        actor, role, _ = resolve_actor(request)
        require_permission(role, "read")
        question = str((body or {}).get("question", "")).strip()
        if not question or len(question) > 1000:
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Ask a question of 1 to 1000 characters.")
        container = _get_container(request)
        incident_id = str((body or {}).get("incident_id") or "").strip().upper() or None
        if incident_id and _get_store(container).get_incident(incident_id) is None:
            raise DomainError(ErrorCode.NOT_FOUND, f"Incident '{incident_id}' not found.")
        thread_id = _chat_thread_id(actor, incident_id)
        store = _get_store(container)
        history = store.list_chat_messages(thread_id, limit=12) if hasattr(store, "list_chat_messages") else []
        assistant = build_assistant(container)
        result = (
            assistant.ask(question, incident_id=incident_id, history=history)
            if assistant is not None
            else {"answer": "Assistant unavailable.", "sources": []}
        )
        if hasattr(store, "append_chat_message"):
            store.append_chat_message(thread_id, "user", question, actor=actor, incident_id=incident_id or "")
            store.append_chat_message(
                thread_id,
                "assistant",
                str(result.get("answer", "")),
                actor=f"assistant:{result.get('model') or result.get('mode')}",
                incident_id=incident_id or "",
                meta={k: result.get(k) for k in ("sources", "mode", "model", "duration_ms", "rejected_citations", "grounded")},
            )
        if hasattr(container, "record_activity"):
            container.record_activity(
                {
                    "at": datetime.now(timezone.utc).isoformat(),
                    "kind": "assistant_answer",
                    "actor": f"assistant:{result.get('model') or result.get('mode')}",
                    "text": f"Q: {question[:120]} -> {len(result.get('sources', []))} sources, mode {result.get('mode')}",
                }
            )
        return {"question": question, "thread_id": thread_id, "incident_id": incident_id, **result}

    def _chat_thread_id(actor: str, incident_id: Optional[str]) -> str:
        # An incident's research thread is shared by everyone working it; the general chat is per operator.
        return f"incident:{incident_id}" if incident_id else f"user:{actor}"

    @api.get("/assistant/history")
    def assistant_history(request: Request, incident_id: Optional[str] = None) -> Dict[str, Any]:
        """Saved assistant conversation: the operator's own thread, or an incident's shared research thread."""
        actor, role, _ = resolve_actor(request)
        require_permission(role, "read")
        store = _get_store(_get_container(request))
        thread_id = _chat_thread_id(actor, (incident_id or "").strip().upper() or None)
        messages = store.list_chat_messages(thread_id) if hasattr(store, "list_chat_messages") else []
        return {"thread_id": thread_id, "messages": messages}

    @api.delete("/assistant/history")
    def assistant_history_clear(request: Request, incident_id: Optional[str] = None) -> Dict[str, Any]:
        actor, role, _ = resolve_actor(request)
        require_permission(role, "read")
        store = _get_store(_get_container(request))
        thread_id = _chat_thread_id(actor, (incident_id or "").strip().upper() or None)
        removed = store.clear_chat_thread(thread_id) if hasattr(store, "clear_chat_thread") else 0
        return {"thread_id": thread_id, "removed": removed}

    def _service_catalog(container: Any) -> Dict[str, Dict[str, Any]]:
        """Service ownership from the service catalogue (fixtures), whatever the telemetry mode."""
        catalog: Dict[str, Dict[str, Any]] = {}
        fixture = getattr(container, "fixture_telemetry", None)
        for svc in (fixture.get_services() if fixture is not None else []):
            catalog[svc.id] = {"id": svc.id, "owner": svc.owner, "edge_path": svc.edge_path}
        return catalog

    @api.get("/ownership")
    def get_ownership(request: Request) -> Dict[str, Any]:
        """Which team owns which service."""
        catalog = _service_catalog(_get_container(request))
        teams: Dict[str, List[str]] = {}
        for svc in catalog.values():
            teams.setdefault(svc["owner"] or "unowned", []).append(svc["id"])
        return {"services": list(catalog.values()), "teams": teams}

    @api.get("/error-budget")
    def get_error_budget(request: Request) -> Dict[str, Any]:
        """Per service with an SLO: remaining 30-day error budget and the incidents consuming it."""
        container = _get_container(request)
        cfg_mgr = _get_config_manager(container)
        store = _get_store(container)
        catalog = _service_catalog(container)
        slos = cfg_mgr.get_all_slos() if hasattr(cfg_mgr, "get_all_slos") else {}
        incidents = store.list_incidents()
        out = []
        for name, slo in slos.items():
            state = store.get_error_budget_state(name) or {}
            consumed = float(state.get("consumed_fraction", 0.0) or 0.0)
            consumers = []
            # The SLO evaluation records the service's running total; an incident's own share is the
            # increase over the previous incident on the same service.
            previous = 0.0
            own = sorted(
                (i for i in incidents if i.service == name and i.slo_evaluation is not None),
                key=lambda i: i.created_at,
            )
            for inc in own:
                running = float(inc.slo_evaluation.error_budget_consumed_fraction)
                share = max(0.0, running - previous)
                previous = max(previous, running)
                consumers.append(
                    {
                        "id": inc.id,
                        "title": inc.title,
                        "severity": inc.severity.value,
                        "status": inc.status.value,
                        "scenario": inc.scenario,
                        "created_at": inc.created_at,
                        "burn_rate": round(inc.slo_evaluation.burn_rate, 2),
                        "budget_consumed_fraction": round(share, 6),
                        "share_of_budget_used": round(share / consumed, 4) if consumed > 0 else 0.0,
                    }
                )
            consumers.sort(key=lambda c: c["budget_consumed_fraction"], reverse=True)
            out.append(
                {
                    "service": name,
                    "owner": catalog.get(name, {}).get("owner", ""),
                    "objective": slo.objective,
                    "window_days": slo.window_days,
                    "budgeting_method": getattr(slo, "budgeting_method", "occurrences"),
                    "consumed_fraction": round(consumed, 6),
                    "remaining_fraction": round(max(0.0, 1.0 - consumed), 6),
                    "updated_at": state.get("updated_at"),
                    "open_incidents": sum(1 for c in consumers if c["status"] not in ("RESOLVED", "DISMISSED")),
                    "consumers": consumers[:20],
                }
            )
        return {"services": out, "provenance": "measured"}

    @api.get("/agent/activity")
    def get_agent_activity(
        request: Request,
        after: int = Query(default=0, ge=0),
        limit: int = Query(default=200, ge=1, le=400),
    ) -> Dict[str, Any]:
        """Live agent activity: stages, recorded steps, model calls, watcher checks (newest last)."""
        container = _get_container(request)
        items = container.activity_since(after, limit) if hasattr(container, "activity_since") else []
        return {"items": items, "last_seq": items[-1]["seq"] if items else after}

    def _require_signed_in(request: Request) -> Tuple[str, str]:
        actor, role, _ = resolve_actor(request)
        if role == ANONYMOUS_ROLE:
            raise HTTPException(status_code=401, detail="Sign in to read the audit log.")
        return actor, role

    @api.get("/audit-log")
    def get_audit_log(
        request: Request,
        limit: int = Query(default=200, ge=1, le=1000),
        before_seq: Optional[int] = Query(default=None, ge=1),
        category: Optional[str] = Query(default=None),
        actor: Optional[str] = Query(default=None),
        outcome: Optional[str] = Query(default=None),
        event_type: Optional[str] = Query(default=None),
        incident_id: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=200),
    ) -> Dict[str, Any]:
        """The tamper-evident audit ledger, newest first: requests, decisions, model calls, settings."""
        _require_signed_in(request)
        store = _get_store(_get_container(request))
        if not hasattr(store, "list_ledger"):
            return {"events": [], "count": 0, "next_before_seq": None}
        entries = store.list_ledger(
            limit=limit, before_seq=before_seq, category=category, actor=actor, outcome=outcome,
            incident_id=incident_id, action=event_type, q=q,
        )
        for e in entries:  # fields the earlier UI expects
            e["event_type"] = e["action"]
            e["timestamp"] = e["recorded_at"]
            e["entity_id"] = e["incident_id"] or e["category"]
        return {
            "events": entries,
            "count": len(entries),
            "next_before_seq": entries[-1]["seq"] if len(entries) == limit else None,
        }

    @api.get("/audit-log/verify")
    def verify_audit_log(request: Request) -> Dict[str, Any]:
        """Recompute the SHA-256 hash chain over every ledger entry and report the first break, if any."""
        _require_signed_in(request)
        store = _get_store(_get_container(request))
        result = store.verify_ledger() if hasattr(store, "verify_ledger") else {"ok": False, "reason": "no ledger"}
        result["verified_at"] = datetime.now(timezone.utc).isoformat()
        return result

    @api.get("/audit-log/stats")
    def audit_log_stats(request: Request) -> Dict[str, Any]:
        _require_signed_in(request)
        store = _get_store(_get_container(request))
        return store.ledger_stats() if hasattr(store, "ledger_stats") else {"total": 0}

    @api.get("/audit-log/export")
    def export_audit_log(request: Request) -> StreamingResponse:
        """The whole ledger as NDJSON, oldest first, with hashes, so it can be verified offline."""
        actor, _ = _require_signed_in(request)
        store = _get_store(_get_container(request))
        from app.adapters.storage import _ledger_row_to_dict

        def _lines() -> Any:
            for row in store.iter_ledger():
                yield json.dumps(_ledger_row_to_dict(row), default=str) + "\n"

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return StreamingResponse(
            _lines(),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f'attachment; filename="chabagan-audit-{stamp}.ndjson"',
                     "X-Exported-By": actor},
        )

    @api.get("/changes")
    def get_changes(request: Request) -> Dict[str, Any]:
        """Mesh config change history, GitOps controller syncs, and config-repo pull requests."""
        container = _get_container(request)
        mesh = getattr(container, "mesh_telemetry", None)
        state = mesh._gitops_get("/gitops/state") if mesh is not None else {}
        changes = mesh._gitops_get("/gitops/changes") if mesh is not None else {}
        prs: List[Dict[str, Any]] = []
        prs_error: Optional[str] = None
        gitops = getattr(container, "_remediation_adapters", {}).get("gitops")
        if gitops is not None and hasattr(gitops, "list_pull_requests"):
            try:
                prs = gitops.list_pull_requests()
            except Exception as exc:  # token missing or GitHub unreachable
                prs_error = str(exc)
        return {
            "controller": {k: state.get(k) for k in ("controller", "repo", "branch", "path", "self_heal", "interval_seconds", "synced_revision", "synced_commit", "desired", "last_sync_at", "last_error")} if state else None,
            "sync_history": (state or {}).get("history", []),
            "changes": (changes or {}).get("changes", []),
            "pull_requests": prs,
            "pull_requests_error": prs_error,
        }

    @api.get("/logs")
    def get_logs(
        request: Request,
        service: Optional[str] = Query(default=None),
        level: Optional[str] = Query(default=None),
        q: Optional[str] = Query(default=None, max_length=200),
        trace_id: Optional[str] = Query(default=None, max_length=64),
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> Dict[str, Any]:
        """Search service logs in Loki (live stack)."""
        container = _get_container(request)
        mesh = getattr(container, "mesh_telemetry", None) or getattr(container, "live_telemetry", None)
        if mesh is None:
            return {"logs": [], "count": 0}
        lines = mesh.query_logs(service=service or None, trace_id=trace_id or None, level=level or None)
        if q:
            needle = q.lower()
            lines = [ln for ln in lines if needle in ln.message.lower()]
        lines = sorted(lines, key=lambda ln: ln.timestamp, reverse=True)[:limit]
        return {"logs": [serialize_domain(ln) for ln in lines], "count": len(lines)}

    @api.get("/services/{service}/series")
    def get_service_series(
        request: Request,
        service: str,
        minutes: int = Query(default=60, ge=5, le=360),
    ) -> Dict[str, Any]:
        """Live request rate, error rate and latency for one service (Prometheus)."""
        import re as _re

        if not _re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,62}", service):
            raise DomainError(ErrorCode.VALIDATION_ERROR, "Invalid service name.")
        container = _get_container(request)
        mesh = getattr(container, "mesh_telemetry", None)
        if mesh is None:
            return {"service": service, "points": []}
        end = int(time.time()) // 60 * 60
        start = end - minutes * 60
        sel = f'istio_requests_total{{reporter="destination",destination_service="{service}"'
        queries = {
            "rps": f"sum(rate({sel}}}[1m]))",
            "error_rate": f'sum(rate({sel},response_code=~"5.."}}[1m])) / sum(rate({sel}}}[1m]))',
            "latency_ms": f'max(kolapata_service_latency_ms{{service="{service}"}})',
        }
        series: Dict[str, Dict[int, float]] = {}
        for key, query in queries.items():
            try:
                payload = mesh._http_get_json(
                    f"{mesh.prometheus_url}/api/v1/query_range",
                    params={"query": query, "start": start, "end": end, "step": "60s"},
                )
                result = (payload.get("data") or {}).get("result") or []
                series[key] = {int(float(t)): float(v) for t, v in (result[0]["values"] if result else [])}
            except Exception:
                series[key] = {}
        points = []
        def _val(k: str, ts: int) -> Optional[float]:
            v = series[k].get(ts)
            return None if v is None or math.isnan(v) else round(v, 4)

        for t in range(start, end + 1, 60):
            points.append({"t": t, "rps": _val("rps", t), "error_rate": _val("error_rate", t), "latency_ms": _val("latency_ms", t)})
        return {"service": service, "minutes": minutes, "points": points}

    # -----------------------------------------------------------------------
    # 4. Static Svelte UI Serving (`app/ui/dist/` when built)
    # -----------------------------------------------------------------------

    if UI_DIST_DIR.exists() and (UI_DIST_DIR / "index.html").exists():
        assets_dir = UI_DIST_DIR / "assets"
        if assets_dir.exists():
            api.mount("/assets", StaticFiles(directory=str(assets_dir)), name="ui-assets")

        @api.get("/", include_in_schema=False)
        def serve_ui_root() -> FileResponse:
            return FileResponse(str(UI_DIST_DIR / "index.html"))

        @api.get("/{full_path:path}", include_in_schema=False)
        def serve_ui_spa(full_path: str) -> FileResponse:
            ui_root = UI_DIST_DIR.resolve()
            candidate = (ui_root / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(ui_root):
                return FileResponse(str(candidate))
            return FileResponse(str(ui_root / "index.html"))

    return api


# Module-level ASGI app for `uvicorn app.api.app:app`
app = create_app()
