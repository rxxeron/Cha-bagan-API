"""Configuration loader and runtime manager for CHA-BAGAN OPS AI.

Loads `app/config/slo.yaml`, `agent.yaml`, and `adapters.yaml` plus `.env`
into pure domain dataclasses (`SloConfig`, `AgentConfig`) and adapter
configuration dicts (resilience, stack endpoints, LLM settings, GitOps).
Supports runtime updates for live SLO recomputation (R1) and live adapter
swapping (Section 19) without code changes (US-012B / FR-21).
"""

from __future__ import annotations

import os
import re
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from app.core.models import (
    AgentBudgets,
    AgentConfig,
    ApprovalPolicy,
    AutonomyLevel,
    BurnRateWindow,
    ControllerInfo,
    DomainError,
    ErrorCode,
    ExclusionRule,
    SafetyConfig,
    SloConfig,
    VerificationPolicy,
)

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
REPO_ROOT = Path(__file__).resolve().parent.parent.parent

_DURATION_RE = re.compile(r"^\s*(\d+)\s*([smhdw])\s*$", re.IGNORECASE)


def parse_duration_minutes(expr: str) -> int:
    """Parse duration strings like '5m', '1h', '1d', '3d' into integer minutes."""
    if isinstance(expr, (int, float)):
        return max(1, int(expr))
    match = _DURATION_RE.match(str(expr))
    if not match:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            f"Invalid duration expression: {expr!r}",
        )
    value = int(match.group(1))
    unit = match.group(2).lower()
    if unit == "s":
        return max(1, value // 60)
    if unit == "m":
        return value
    if unit == "h":
        return value * 60
    if unit == "d":
        return value * 1440
    if unit == "w":
        return value * 10080
    return value


def _load_dotenv(env_path: Optional[Path] = None) -> Dict[str, str]:
    """Read key=value pairs from .env without mutating os.environ."""
    path = env_path or (REPO_ROOT / ".env")
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    except OSError:
        return values
    return values


def _env_or_dotenv(key: str, dotenv: Dict[str, str], default: Optional[str] = None) -> Optional[str]:
    return os.environ.get(key) or dotenv.get(key) or default


def _env_int(key: str, dotenv: Dict[str, str], default: int) -> int:
    raw = _env_or_dotenv(key, dotenv)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(key: str, dotenv: Dict[str, str], default: float) -> float:
    raw = _env_or_dotenv(key, dotenv)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


_ALLOWED_CONFIG_FILENAMES = frozenset({"slo.yaml", "agent.yaml", "adapters.yaml"})


def _read_yaml(path: Path, allowed_root: Optional[Path] = None) -> Dict[str, Any]:
    resolved = path.resolve()
    if resolved.name not in _ALLOWED_CONFIG_FILENAMES:
        raise ValueError(f"Unsupported config file name: {resolved.name}")
    root = (allowed_root or path.parent).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"Config path escapes allowed root: {resolved}")
    if not resolved.is_file():
        return {}
    data = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _build_exclusions(raw_exclusions: List[Dict[str, Any]]) -> Tuple[ExclusionRule, ...]:
    rules: List[ExclusionRule] = []
    for item in raw_exclusions:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        rules.append(
            ExclusionRule(
                id=str(item["id"]),
                enabled=bool(item.get("enabled", True)),
                match=dict(item.get("match") or {}),
                description=str(item.get("description", "")),
            )
        )
    return tuple(rules)


def _build_burn_rate_ladder(raw_ladder: List[Dict[str, Any]]) -> Tuple[BurnRateWindow, ...]:
    windows: List[BurnRateWindow] = []
    for item in raw_ladder:
        if not isinstance(item, dict):
            continue
        long_str = str(item.get("long", item.get("long_window", "1h")))
        short_str = str(item.get("short", item.get("short_window", "5m")))
        windows.append(
            BurnRateWindow(
                tier=int(item.get("tier", len(windows) + 1)),
                long_window=long_str,
                short_window=short_str,
                factor=float(item.get("factor", 14.4)),
                action=str(item.get("action", "page")),
                long_minutes=int(item.get("long_minutes", parse_duration_minutes(long_str))),
                short_minutes=int(item.get("short_minutes", parse_duration_minutes(short_str))),
            )
        )
    return tuple(sorted(windows, key=lambda w: w.tier))


def _build_safety_config(raw_safety: Dict[str, Any]) -> SafetyConfig:
    controllers: List[ControllerInfo] = []
    for ctrl in raw_safety.get("self_heal_controllers", []) or []:
        if not isinstance(ctrl, dict):
            continue
        controllers.append(
            ControllerInfo(
                name=str(ctrl.get("name", "gitops-controller")),
                path=str(ctrl.get("path", "")),
                app=str(ctrl.get("app", "")),
                self_heal=bool(ctrl.get("self_heal", False)),
                auto_sync=bool(ctrl.get("auto_sync", True)),
                interval_seconds=int(ctrl.get("interval_seconds", 180)),
                revert_within_seconds=(
                    int(ctrl["revert_within_seconds"])
                    if ctrl.get("revert_within_seconds") is not None
                    else None
                ),
            )
        )
    return SafetyConfig(
        human_change_hold_minutes=int(raw_safety.get("human_change_hold_minutes", 30)),
        emergency_pattern=str(raw_safety.get("emergency_pattern", r"^EMERGENCY-")),
        fleet_cascade_min_services=int(raw_safety.get("fleet_cascade_min_services", 5)),
        self_heal_controllers=tuple(controllers),
    )


def load_all_slo_configs(config_dir: Optional[Path | str] = None) -> Dict[str, SloConfig]:
    """Load all service SLO configurations from `slo.yaml`."""
    cdir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    raw = _read_yaml(cdir / "slo.yaml")
    services_raw = raw.get("services") or {}
    exclusions = _build_exclusions(raw.get("exclusions") or [])
    ladder = _build_burn_rate_ladder(raw.get("burn_rate_ladder") or [])
    safety = _build_safety_config(raw.get("safety") or {})
    tz = raw.get("timezone") or {}
    tz_store = str(tz.get("store", "UTC"))
    tz_display = str(tz.get("display", "+06:00"))

    result: Dict[str, SloConfig] = {}
    if not services_raw:
        default_svc = os.environ.get("DEFAULT_SERVICE", "default-service")
        services_raw = {default_svc: {}}
    for svc_name, svc_cfg in services_raw.items():
        svc_cfg = svc_cfg or {}
        svc_exclusions = (
            _build_exclusions(svc_cfg["exclusions"])
            if "exclusions" in svc_cfg
            else exclusions
        )
        svc_ladder = (
            _build_burn_rate_ladder(svc_cfg["burn_rate_ladder"])
            if "burn_rate_ladder" in svc_cfg
            else ladder
        )
        result[svc_name] = SloConfig(
            service=svc_name,
            objective=float(svc_cfg.get("objective", 0.999)),
            window_days=int(svc_cfg.get("window_days", 30)),
            measured_at=str(svc_cfg.get("measured_at", "edge")),
            edge_path=bool(svc_cfg.get("edge_path", True)),
            budgeting_method=str(svc_cfg.get("budgeting_method", "occurrences")),
            exclusions=svc_exclusions,
            burn_rate_ladder=svc_ladder,
            latency_objective_ms=float(svc_cfg.get("latency_objective_ms", 300.0)),
            latency_percentile=float(svc_cfg.get("latency_percentile", 0.99)),
            min_requests_for_page=int(svc_cfg.get("min_requests_for_page", 20)),
            canary_dominance_ratio=float(svc_cfg.get("canary_dominance_ratio", 2.0)),
            headline_window_minutes=int(svc_cfg.get("headline_window_minutes", 5)),
            latency_window_minutes=int(svc_cfg.get("latency_window_minutes", 15)),
            merchant_window_minutes=int(svc_cfg.get("merchant_window_minutes", 120)),
            default_requests_per_second=float(svc_cfg.get("default_requests_per_second", 100.0)),
            safety=safety,
            timezone_store=tz_store,
            timezone_display=tz_display,
        )
    return result


def load_slo_config(
    config_dir: Optional[Path | str] = None,
    service: Optional[str] = None,
) -> SloConfig:
    """Load a single service's `SloConfig` from `slo.yaml`."""
    configs = load_all_slo_configs(config_dir)
    if service and service in configs:
        return configs[service]
    return next(iter(configs.values()))


def _parse_autonomy(value: Any, default: AutonomyLevel = AutonomyLevel.L1) -> AutonomyLevel:
    if isinstance(value, AutonomyLevel):
        return value
    if value is None:
        return default
    try:
        return AutonomyLevel(str(value).upper())
    except ValueError as exc:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            f"Invalid autonomy level: {value!r} (expected L0, L1, L2, or L3)",
        ) from exc


def load_agent_config(config_dir: Optional[Path | str] = None) -> AgentConfig:
    """Load `AgentConfig` from `agent.yaml`."""
    cdir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    raw = _read_yaml(cdir / "agent.yaml")
    dotenv = _load_dotenv()

    reasoning_raw = raw.get("reasoning") or {}
    autonomy_raw = raw.get("autonomy") or {}
    tools_raw = raw.get("tools") or {}
    budgets_raw = raw.get("budgets") or {}
    approvals_raw = raw.get("approvals") or {}
    guardrails_raw = raw.get("guardrails") or {}
    pi_patterns = {
        str(k): str(v)
        for k, v in (guardrails_raw.get("prompt_injection_patterns") or {}).items()
    }

    per_action: Dict[str, AutonomyLevel] = {}
    for act_name, lvl in (autonomy_raw.get("per_action") or {}).items():
        per_action[str(act_name)] = _parse_autonomy(lvl)

    adapter_name = _env_or_dotenv(
        "REASONING_ADAPTER",
        dotenv,
        str(reasoning_raw.get("adapter", "rules")),
    )

    return AgentConfig(
        reasoning_adapter=str(adapter_name or "rules"),
        autonomy_default=_parse_autonomy(autonomy_raw.get("default"), AutonomyLevel.L1),
        per_action_autonomy=per_action,
        kill_switch=bool(autonomy_raw.get("kill_switch", False)),
        allowed_read_tools=tuple(
            tools_raw.get(
                "read",
                ["query_metrics", "query_logs", "get_trace", "list_changes", "get_revision"],
            )
        ),
        allowed_propose_tools=tuple(
            tools_raw.get("propose", ["propose_attribution", "propose_plan", "ask_operator"])
        ),
        allowed_write_tools=tuple(
            tools_raw.get("write", ["open_revert_pr", "apply_simulated_action"])
        ),
        budgets=AgentBudgets(
            max_agent_steps=int(budgets_raw.get("max_agent_steps", 12)),
            max_tool_calls=int(budgets_raw.get("max_tool_calls", 30)),
            max_tokens=int(budgets_raw.get("max_tokens", 60000)),
            max_wall_clock_seconds=int(budgets_raw.get("max_wall_clock_seconds", 300)),
            max_identical_plans=int(budgets_raw.get("max_identical_plans", 2)),
            max_actions_per_hour=int(budgets_raw.get("max_actions_per_hour", 3)),
        ),
        approvals=ApprovalPolicy(
            timeout_minutes=int(approvals_raw.get("timeout_minutes", 10)),
            on_timeout=str(approvals_raw.get("on_timeout", "escalate")),
        ),
        prompt_injection_patterns=pi_patterns,
        verification=_parse_verification_policy(raw.get("verification") or {}),
    )


def _parse_verification_policy(raw: Dict[str, Any]) -> VerificationPolicy:
    signals: Dict[str, Tuple[Dict[str, Any], ...]] = {}
    for mech, items in (raw.get("cause_signals") or {}).items():
        parsed = []
        for item in items or []:
            if not isinstance(item, dict) or not item.get("metric"):
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"verification.cause_signals.{mech}: each entry needs a 'metric'",
                )
            parsed.append(
                {
                    "metric": str(item["metric"]),
                    "labels": {str(k): str(v) for k, v in (item.get("labels") or {}).items()},
                }
            )
        signals[str(mech)] = tuple(parsed)
    return VerificationPolicy(
        hold_minutes=int(raw.get("hold_minutes", 15)),
        symptom_max_burn_rate=float(raw.get("symptom_max_burn_rate", 1.0)),
        cause_signals=signals,
        symptom_persists_action=str(raw.get("symptom_persists_action", "open_load_shed_pr")),
        symptom_persists_ladder_level=str(raw.get("symptom_persists_ladder_level", "circuit_break")),
    )


def load_adapters_config(config_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    """Load `adapters.yaml` + resilience/stack/LLM/GitOps settings from YAML and `.env`."""
    cdir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    raw_adapters = _read_yaml(cdir / "adapters.yaml")
    raw_agent = _read_yaml(cdir / "agent.yaml")
    dotenv = _load_dotenv()

    adapters = dict(raw_adapters.get("adapters") or {})
    adapters.setdefault("telemetry", "fixture")
    adapters.setdefault("reasoning", (raw_agent.get("reasoning") or {}).get("adapter", "rules"))
    adapters.setdefault("remediation", "simulated")
    adapters.setdefault("store", "sqlite")
    adapters.setdefault("notifications", "log")

    if _env_or_dotenv("TELEMETRY_ADAPTER", dotenv):
        adapters["telemetry"] = str(_env_or_dotenv("TELEMETRY_ADAPTER", dotenv))
    if _env_or_dotenv("REASONING_ADAPTER", dotenv):
        adapters["reasoning"] = str(_env_or_dotenv("REASONING_ADAPTER", dotenv))
    if _env_or_dotenv("REMEDIATION_ADAPTER", dotenv):
        adapters["remediation"] = str(_env_or_dotenv("REMEDIATION_ADAPTER", dotenv))

    paths = dict(raw_adapters.get("paths") or {})
    paths.setdefault("fixtures_dir", "fixtures")
    paths.setdefault("corrected_fixtures_dir", "fixtures/corrected")
    paths.setdefault("advanced_fixtures_dir", "fixtures/advanced")
    paths.setdefault("agentic_fixtures_dir", "fixtures/agentic")
    paths.setdefault("sqlite_path", "data/chabagan.db")
    paths.setdefault("reading_mode", "corrected")

    agent_llm_raw = dict((raw_agent.get("reasoning") or {}).get("llm") or {})
    adapter_llm_raw = dict(raw_adapters.get("llm") or {})
    llm_raw = {**agent_llm_raw, **adapter_llm_raw}
    llm = {
        "provider": _env_or_dotenv("LLM_PROVIDER", dotenv, str(llm_raw.get("provider", "ollama"))),
        "model": _env_or_dotenv("LLM_MODEL", dotenv, str(llm_raw.get("model", ""))),
        "endpoint": _env_or_dotenv(
            "LLM_ENDPOINT", dotenv, str(llm_raw.get("endpoint", "http://localhost:11434"))
        ),
        "api_key": _env_or_dotenv("LLM_API_KEY", dotenv, ""),
        "timeout_seconds": _env_float(
            "LLM_TIMEOUT_SECONDS", dotenv, float(llm_raw.get("timeout_seconds", 45.0))
        ),
        "temperature": _env_float(
            "LLM_TEMPERATURE", dotenv, float(llm_raw.get("temperature", 0.0))
        ),
        "num_ctx": _env_int(
            "LLM_NUM_CTX", dotenv, int(llm_raw.get("num_ctx", 4096))
        ),
        "format": _env_or_dotenv("LLM_FORMAT", dotenv, str(llm_raw.get("format", "json"))),
        "think": bool(llm_raw.get("think", False)),
        "use_system_prompt": bool(llm_raw.get("use_system_prompt", True)),
        "supported_local_models": list(llm_raw.get("supported_local_models") or []),
    }

    stack_raw = dict(raw_adapters.get("stack") or {})
    stack = {
        "prometheus_url": _env_or_dotenv(
            "PROMETHEUS_URL", dotenv, str(stack_raw.get("prometheus_url", "http://localhost:9090"))
        ),
        "loki_url": _env_or_dotenv(
            "LOKI_URL", dotenv, str(stack_raw.get("loki_url", "http://localhost:3100"))
        ),
        "tempo_url": _env_or_dotenv(
            "TEMPO_URL", dotenv, str(stack_raw.get("tempo_url", "http://localhost:3200"))
        ),
        "otel_collector_url": _env_or_dotenv(
            "OTEL_COLLECTOR_HEALTH_URL",
            dotenv,
            _env_or_dotenv(
                "OTEL_COLLECTOR_URL",
                dotenv,
                str(
                    stack_raw.get(
                        "otel_collector_health_url",
                        stack_raw.get("otel_collector_url", "http://localhost:8889/metrics"),
                    )
                ),
            ),
        ),
        "timeout_seconds": _env_float(
            "TELEMETRY_TIMEOUT_SECONDS", dotenv, float(stack_raw.get("timeout_seconds", 5.0))
        ),
        "max_log_lines": _env_int(
            "TELEMETRY_MAX_LOG_LINES", dotenv, int(stack_raw.get("max_log_lines", 200))
        ),
        "max_traces": _env_int(
            "TELEMETRY_MAX_TRACES", dotenv, int(stack_raw.get("max_traces", 50))
        ),
    }

    res_raw = dict(raw_adapters.get("resilience") or {})
    resilience = {
        "failure_threshold": _env_int(
            "RESILIENCE_FAILURE_THRESHOLD", dotenv, int(res_raw.get("failure_threshold", 3))
        ),
        "recovery_timeout_seconds": _env_float(
            "RESILIENCE_RECOVERY_SECONDS",
            dotenv,
            float(res_raw.get("recovery_timeout_seconds", 20.0)),
        ),
        "max_concurrent": _env_int(
            "RESILIENCE_MAX_CONCURRENT", dotenv, int(res_raw.get("max_concurrent", 6))
        ),
        "acquire_timeout_seconds": _env_float(
            "RESILIENCE_ACQUIRE_TIMEOUT_SECONDS",
            dotenv,
            float(res_raw.get("acquire_timeout_seconds", 0.5)),
        ),
        "max_attempts": _env_int(
            "RESILIENCE_MAX_ATTEMPTS", dotenv, int(res_raw.get("max_attempts", 2))
        ),
        "max_retries_per_window": _env_int(
            "RESILIENCE_MAX_RETRIES_PER_WINDOW",
            dotenv,
            int(res_raw.get("max_retries_per_window", 10)),
        ),
        "retry_window_seconds": _env_float(
            "RESILIENCE_RETRY_WINDOW_SECONDS",
            dotenv,
            float(res_raw.get("retry_window_seconds", 60.0)),
        ),
        "base_backoff_seconds": _env_float(
            "RESILIENCE_BASE_BACKOFF_SECONDS",
            dotenv,
            float(res_raw.get("base_backoff_seconds", 0.1)),
        ),
    }

    gitops_raw = dict(raw_adapters.get("gitops") or {})
    gitops = {
        "repo_base_url": _env_or_dotenv(
            "GITOPS_REPO_URL",
            dotenv,
            str(gitops_raw.get("repo_base_url", "https://git.example.invalid/infra/mesh")),
        ),
        "repo": _env_or_dotenv("GITOPS_REPO", dotenv, str(gitops_raw.get("repo", ""))),
        "manifest_path": str(gitops_raw.get("manifest_path", "k8s/istio-mesh.yaml")),
        "base_branch": str(gitops_raw.get("base_branch", "main")),
        "api_url": str(gitops_raw.get("api_url", "https://api.github.com")),
        "token_env": str(gitops_raw.get("token_env", "GITHUB_TOKEN")),
        "branch_prefix": str(gitops_raw.get("branch_prefix", "chabagan")),
        "controller_state_url": _env_or_dotenv(
            "GITOPS_CONTROLLER_STATE_URL", dotenv, str(gitops_raw.get("controller_state_url", ""))
        ),
    }

    return {
        "adapters": adapters,
        "paths": paths,
        "llm": llm,
        "stack": stack,
        "resilience": resilience,
        "gitops": gitops,
        "database_url": _env_or_dotenv("DATABASE_URL", dotenv),
    }


class ConfigManager:
    """Thread-safe runtime configuration manager supporting live SLO & adapter updates."""

    def __init__(self, config_dir: Optional[Path | str] = None) -> None:
        self.config_dir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
        self._lock = threading.RLock()
        self._slo_configs: Dict[str, SloConfig] = {}
        self._agent_config: AgentConfig = AgentConfig()
        self._adapters_config: Dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            self._slo_configs = load_all_slo_configs(self.config_dir)
            self._agent_config = load_agent_config(self.config_dir)
            self._adapters_config = load_adapters_config(self.config_dir)

    def get_default_service(self) -> str:
        with self._lock:
            return next(iter(self._slo_configs.keys()))

    def get_slo(self, service: Optional[str] = None) -> SloConfig:
        with self._lock:
            if service and service in self._slo_configs:
                return self._slo_configs[service]
            return next(iter(self._slo_configs.values()))

    def get_all_slos(self) -> Dict[str, SloConfig]:
        with self._lock:
            return dict(self._slo_configs)

    def get_agent_config(self) -> AgentConfig:
        with self._lock:
            return self._agent_config

    def get_adapters_config(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy(self._adapters_config)

    def update_slo(
        self,
        service: Optional[str] = None,
        updates: Optional[Dict[str, Any]] = None,
        persist: bool = False,
    ) -> SloConfig:
        """Apply live updates to a service's `SloConfig` without restarting."""
        updates = dict(updates or {})
        with self._lock:
            target_svc = service or self.get_default_service()
            current = self.get_slo(target_svc)

            objective = float(updates.get("objective", current.objective))
            if not (0.0 < objective < 1.0):
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"SLO objective must be strictly between 0 and 1, got {objective}",
                )

            window_days = int(updates.get("window_days", current.window_days))
            if window_days <= 0:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"window_days must be positive, got {window_days}",
                )

            budgeting_method = str(updates.get("budgeting_method", current.budgeting_method))
            if budgeting_method not in ("occurrences", "timeslices"):
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"Invalid budgeting_method: {budgeting_method!r}",
                )

            exclusions = (
                _build_exclusions(updates["exclusions"])
                if "exclusions" in updates and updates["exclusions"] is not None
                else current.exclusions
            )
            ladder = (
                _build_burn_rate_ladder(updates["burn_rate_ladder"])
                if "burn_rate_ladder" in updates and updates["burn_rate_ladder"] is not None
                else current.burn_rate_ladder
            )
            safety = (
                _build_safety_config(updates["safety"])
                if "safety" in updates and isinstance(updates["safety"], dict)
                else current.safety
            )

            updated = SloConfig(
                service=target_svc,
                objective=objective,
                window_days=window_days,
                measured_at=str(updates.get("measured_at", current.measured_at)),
                edge_path=bool(updates.get("edge_path", current.edge_path)),
                budgeting_method=budgeting_method,
                exclusions=exclusions,
                burn_rate_ladder=ladder,
                latency_objective_ms=float(
                    updates.get("latency_objective_ms", current.latency_objective_ms)
                ),
                latency_percentile=float(
                    updates.get("latency_percentile", current.latency_percentile)
                ),
                min_requests_for_page=int(
                    updates.get("min_requests_for_page", current.min_requests_for_page)
                ),
                canary_dominance_ratio=float(
                    updates.get("canary_dominance_ratio", current.canary_dominance_ratio)
                ),
                headline_window_minutes=int(
                    updates.get("headline_window_minutes", current.headline_window_minutes)
                ),
                latency_window_minutes=int(
                    updates.get("latency_window_minutes", current.latency_window_minutes)
                ),
                merchant_window_minutes=int(
                    updates.get("merchant_window_minutes", current.merchant_window_minutes)
                ),
                default_requests_per_second=float(
                    updates.get("default_requests_per_second", current.default_requests_per_second)
                ),
                safety=safety,
                timezone_store=str(updates.get("timezone_store", current.timezone_store)),
                timezone_display=str(updates.get("timezone_display", current.timezone_display)),
            )
            self._slo_configs[target_svc] = updated

            if persist:
                self._persist_slo_yaml(updated)
            return updated

    def update_adapters(
        self,
        updates: Dict[str, Any],
        persist: bool = False,
    ) -> Dict[str, Any]:
        """Swap active adapters (telemetry, reasoning, remediation, reading_mode) at runtime."""
        valid_values = {
            "telemetry": {"fixture", "stack", "live", "mesh"},
            "reasoning": {"rules", "llm", "fault"},
            "remediation": {"simulated", "git_pr", "gitops"},
            "store": {"sqlite", "postgres", "memory"},
            "notifications": {"log", "webhook", "event_bus"},
        }
        with self._lock:
            adapters = self._adapters_config["adapters"]
            paths = self._adapters_config["paths"]
            llm = self._adapters_config["llm"]

            for key, allowed in valid_values.items():
                if key in updates and updates[key] is not None:
                    val = str(updates[key]).lower()
                    if val not in allowed:
                        raise DomainError(
                            ErrorCode.VALIDATION_ERROR,
                            f"Unsupported {key} adapter {val!r}; allowed: {sorted(allowed)}",
                        )
                    adapters[key] = val
                    if key == "reasoning":
                        self._agent_config.reasoning_adapter = val

            if "reading_mode" in updates and updates["reading_mode"] is not None:
                rm = str(updates["reading_mode"]).lower()
                if rm not in ("part1", "original", "corrected"):
                    raise DomainError(
                        ErrorCode.VALIDATION_ERROR,
                        f"Unsupported reading_mode {rm!r}",
                    )
                paths["reading_mode"] = rm

            if "llm" in updates and isinstance(updates["llm"], dict):
                llm.update(updates["llm"])
            if "llm_model" in updates and updates["llm_model"]:
                llm["model"] = str(updates["llm_model"])

            if persist:
                self._persist_adapters_yaml()
            return deepcopy(self._adapters_config)

    def update_autonomy(
        self,
        default_level: Optional[str | AutonomyLevel] = None,
        per_action: Optional[Dict[str, str | AutonomyLevel]] = None,
        kill_switch: Optional[bool] = None,
    ) -> AgentConfig:
        """Update agent autonomy levels or kill-switch at runtime."""
        with self._lock:
            if default_level is not None:
                self._agent_config.autonomy_default = _parse_autonomy(default_level)
            if per_action is not None:
                for act, lvl in per_action.items():
                    self._agent_config.per_action_autonomy[str(act)] = _parse_autonomy(lvl)
            if kill_switch is not None:
                self._agent_config.kill_switch = bool(kill_switch)
            return self._agent_config

    def _persist_slo_yaml(self, slo: SloConfig) -> None:
        path = self.config_dir / "slo.yaml"
        raw = _read_yaml(path)
        raw.setdefault("services", {})
        raw["services"][slo.service] = {
            "edge_path": slo.edge_path,
            "measured_at": slo.measured_at,
            "objective": slo.objective,
            "window_days": slo.window_days,
            "budgeting_method": slo.budgeting_method,
            "latency_objective_ms": slo.latency_objective_ms,
            "latency_percentile": slo.latency_percentile,
            "min_requests_for_page": slo.min_requests_for_page,
        }
        raw["exclusions"] = [
            {
                "id": e.id,
                "enabled": e.enabled,
                "description": e.description,
                "match": dict(e.match),
            }
            for e in slo.exclusions
        ]
        raw["burn_rate_ladder"] = [
            {
                "tier": b.tier,
                "long": b.long_window,
                "short": b.short_window,
                "factor": b.factor,
                "action": b.action,
            }
            for b in slo.burn_rate_ladder
        ]
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    def _persist_adapters_yaml(self) -> None:
        path = self.config_dir / "adapters.yaml"
        raw = _read_yaml(path)
        raw["adapters"] = self._adapters_config["adapters"]
        raw["paths"] = self._adapters_config["paths"]
        if "llm" in self._adapters_config:
            llm_clean = {
                k: v for k, v in self._adapters_config["llm"].items() if k != "api_key"
            }
            raw["llm"] = llm_clean
        path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
