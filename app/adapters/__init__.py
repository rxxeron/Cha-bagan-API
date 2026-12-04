"""Hexagonal driven adapters and runtime composition root for CHA-BAGAN OPS AI."""

from __future__ import annotations

import threading
from dataclasses import asdict
from pathlib import Path
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from app.adapters import audit_sink
from app.adapters.config_loader import (
    ConfigManager,
    DEFAULT_CONFIG_DIR,
    load_adapters_config,
    load_agent_config,
    load_all_slo_configs,
    load_slo_config,
    parse_duration_minutes,
)
from app.adapters.fixture_telemetry import (
    DEFAULT_FIXTURES_DIR,
    DEFAULT_SERVICES,
    FixtureTelemetryAdapter,
    list_scenarios,
)
from app.adapters.live_mesh import LiveMeshTelemetryAdapter
from app.adapters.live_telemetry import LiveStackTelemetryAdapter
from app.adapters.notifications import (
    BST_TZ,
    EventBusNotificationAdapter,
    FixedClock,
    SystemClock,
    format_bst,
)
from app.adapters.pir import format_pir_markdown
from app.adapters.reasoning import (
    DeterministicRulesReasoningAdapter,
    FaultReplayReasoningAdapter,
    OllamaLLMReasoningAdapter,
)
from app.adapters.github_gitops import GitHubPullRequestRemediationAdapter
from app.adapters.remediation import (
    GitPRRemediationAdapter,
    SimulatedClusterRemediationAdapter,
)
from app.adapters.resilience import (
    Bulkhead,
    BulkheadRejectedError,
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    ResilientExecutor,
    RetryBudget,
)
from app.adapters.storage import SQLAlchemyAuditStore
from app.adapters.timeseries import (
    extract_timeseries_from_counters,
    extract_timeseries_from_observations,
)
from app.core.models import AuditEvent, Incident, SloConfig
from app.core.pipeline import DomainEventBus, IncidentPipeline
from app.core.ports import ClockPort


class RuntimeContainer:
    """Composition root holding all wired driven adapters and the core `IncidentPipeline`.

    Supports live config-only adapter swapping (`swap_adapters`) and live SLO updates
    without touching `app/core/` or restarting the process.
    """

    def __init__(
        self,
        config_manager: ConfigManager,
        db_url: Optional[str] = None,
        clock: Optional[ClockPort] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.config_manager = config_manager
        cfg = self.config_manager.get_adapters_config()
        paths = cfg["paths"]
        stack = cfg["stack"]
        resilience_cfg = cfg.get("resilience") or {}
        gitops_cfg = cfg.get("gitops") or {}

        resolved_db_url = (
            db_url
            or cfg.get("database_url")
            or f"sqlite:///{paths.get('sqlite_path', 'data/chabagan.db')}"
        )
        self.db_url = resolved_db_url
        self.clock: ClockPort = clock or SystemClock()
        self.store = SQLAlchemyAuditStore(resolved_db_url)
        self.notifications = EventBusNotificationAdapter()

        fixtures_path = Path(paths.get("fixtures_dir", "fixtures"))
        if not fixtures_path.is_absolute():
            fixtures_path = Path(__file__).resolve().parent.parent.parent / fixtures_path

        default_ds = (
            "corrected" if paths.get("reading_mode", "corrected") != "original" else "original"
        )
        self.fixture_telemetry = FixtureTelemetryAdapter(
            fixtures_dir=fixtures_path,
            default_scenario=None,
            default_dataset=default_ds,
        )
        self.live_telemetry = LiveStackTelemetryAdapter(
            prometheus_url=stack["prometheus_url"],
            loki_url=stack["loki_url"],
            tempo_url=stack["tempo_url"],
            otel_collector_url=stack.get("otel_collector_url", "http://localhost:8889/metrics"),
            timeout_seconds=float(stack.get("timeout_seconds", 5.0)),
            max_log_lines=int(stack.get("max_log_lines", 200)),
            max_traces=int(stack.get("max_traces", 50)),
            resilience_config=resilience_cfg,
            fallback_adapter=self.fixture_telemetry,
        )
        self.mesh_telemetry = LiveMeshTelemetryAdapter(
            prometheus_url=stack["prometheus_url"],
            loki_url=stack["loki_url"],
            tempo_url=stack["tempo_url"],
            otel_collector_url=stack.get("otel_collector_url", "http://localhost:8889/metrics"),
            timeout_seconds=float(stack.get("timeout_seconds", 5.0)),
            max_log_lines=int(stack.get("max_log_lines", 200)),
            max_traces=int(stack.get("max_traces", 50)),
            resilience_config=resilience_cfg,
            gitops_state_url=str((cfg.get("gitops") or {}).get("controller_state_url") or ""),
        )

        llm_cfg = cfg["llm"]
        self._reasoning_adapters: Dict[str, Any] = {
            "rules": DeterministicRulesReasoningAdapter(),
            "llm": OllamaLLMReasoningAdapter(
                endpoint=llm_cfg["endpoint"],
                model=llm_cfg["model"],
                api_key=llm_cfg.get("api_key", ""),
                provider=llm_cfg.get("provider", "ollama"),
                timeout_seconds=float(llm_cfg.get("timeout_seconds", 45.0)),
                temperature=float(llm_cfg.get("temperature", 0.0)),
                num_ctx=int(llm_cfg.get("num_ctx", 4096)),
                response_format=str(llm_cfg.get("format", "")),
                think=bool(llm_cfg.get("think", False)),
                use_system_prompt=bool(llm_cfg.get("use_system_prompt", True)),
                resilience_config=resilience_cfg,
            ),
            "fault": FaultReplayReasoningAdapter(),
        }
        repo_url = gitops_cfg.get("repo_base_url", "https://git.example.invalid/infra/mesh")
        self._remediation_adapters: Dict[str, Any] = {
            "simulated": SimulatedClusterRemediationAdapter(),
            "git_pr": GitPRRemediationAdapter(repo_base_url=repo_url),
            "gitops": GitHubPullRequestRemediationAdapter(
                repo=str(gitops_cfg.get("repo") or ""),
                manifest_path=str(gitops_cfg.get("manifest_path", "k8s/istio-mesh.yaml")),
                base_branch=str(gitops_cfg.get("base_branch", "main")),
                api_url=str(gitops_cfg.get("api_url", "https://api.github.com")),
                token_env=str(gitops_cfg.get("token_env", "GITHUB_TOKEN")),
                branch_prefix=str(gitops_cfg.get("branch_prefix", "chabagan")),
                controller_state_url=str(gitops_cfg.get("controller_state_url") or ""),
            ),
        }

        if hasattr(self.store, "append_ledger"):
            audit_sink.install(self.store.append_ledger)
        self.event_bus = DomainEventBus()
        self.event_bus.subscribe("*", self._forward_audit_event_to_sse)
        self.activity_feed: Deque[Dict[str, Any]] = deque(maxlen=400)
        self._activity_seq = 0
        self.event_bus.on_activity(self.record_activity)

        self.telemetry: Any = self.fixture_telemetry
        self.reasoning: Any = self._reasoning_adapters["rules"]
        self.remediation: Any = self._remediation_adapters["simulated"]
        self.pipeline: IncidentPipeline = self._build_pipeline()

    def record_activity(self, item: Dict[str, Any]) -> None:
        """Keep recent agent activity for the live view and forward it to SSE subscribers."""
        with self._lock:
            self._activity_seq += 1
            entry = {"seq": self._activity_seq, **item}
            self.activity_feed.append(entry)
        audit_sink.record(
            category="agent", action=str(item.get("kind") or "activity"), actor=str(item.get("actor") or "agent"),
            role="agent", outcome="error" if "fail" in str(item.get("kind", "")) else "success",
            incident_id=str(item.get("incident_id") or ""), duration_ms=int(item.get("duration_ms") or 0),
            summary=str(item.get("text") or item.get("kind") or "")[:1000], details=dict(item),
        )
        try:
            self.notifications.publish_event("agent_activity", entry)
        except Exception:
            pass

    def activity_since(self, after_seq: int = 0, limit: int = 200) -> List[Dict[str, Any]]:
        with self._lock:
            items = [i for i in self.activity_feed if i["seq"] > after_seq]
        return items[-limit:]

    def _forward_audit_event_to_sse(self, event: AuditEvent) -> None:
        self.notifications.publish_event("audit_event", asdict(event))

    def _build_pipeline(self) -> IncidentPipeline:
        cfg = self.config_manager.get_adapters_config()
        adapters = cfg["adapters"]
        tel_key = adapters.get("telemetry", "fixture").lower()
        reas_key = adapters.get("reasoning", "rules").lower()
        rem_key = adapters.get("remediation", "simulated").lower()

        if tel_key == "mesh":
            self.telemetry = self.mesh_telemetry
        elif tel_key in ("stack", "live"):
            self.telemetry = self.live_telemetry
        else:
            self.telemetry = self.fixture_telemetry
        self.reasoning = self._reasoning_adapters.get(reas_key, self._reasoning_adapters["rules"])
        self.remediation = self._remediation_adapters.get(
            rem_key, self._remediation_adapters["simulated"]
        )

        slo = self.config_manager.get_slo()
        agent_cfg = self.config_manager.get_agent_config()

        return IncidentPipeline(
            metrics_port=self.telemetry,
            logs_port=self.telemetry,
            traces_port=self.telemetry,
            changes_port=self.telemetry,
            remediation_port=self.remediation,
            reasoning_port=self.reasoning,
            notifications_port=self.notifications,
            store_port=self.store,
            clock_port=self.clock,
            safety_config=slo.safety,
            agent_config=agent_cfg,
            event_bus=self.event_bus,
        )

    def swap_adapters(
        self,
        updates: Dict[str, Any],
        persist: bool = False,
    ) -> Dict[str, Any]:
        """Swap active adapters at runtime and rewire `self.pipeline` cleanly."""
        with self._lock:
            updated_cfg = self.config_manager.update_adapters(updates, persist=persist)
            if ("llm" in updates and isinstance(updates["llm"], dict)) or "llm_model" in updates:
                llm_cfg = updated_cfg["llm"]
                self._reasoning_adapters["llm"] = OllamaLLMReasoningAdapter(
                    endpoint=llm_cfg["endpoint"],
                    model=llm_cfg["model"],
                    api_key=llm_cfg.get("api_key", ""),
                    provider=llm_cfg.get("provider", "ollama"),
                    timeout_seconds=float(llm_cfg.get("timeout_seconds", 45.0)),
                    temperature=float(llm_cfg.get("temperature", 0.0)),
                    num_ctx=int(llm_cfg.get("num_ctx", 4096)),
                    response_format=str(llm_cfg.get("format", "")),
                    think=bool(llm_cfg.get("think", False)),
                    use_system_prompt=bool(llm_cfg.get("use_system_prompt", True)),
                    resilience_config=updated_cfg.get("resilience") or {},
                )
            self.pipeline = self._build_pipeline()
            return updated_cfg

    def load_scenario(
        self,
        scenario_id: str,
        dataset: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Load a fixture scenario into the active `FixtureTelemetryAdapter`."""
        return self.fixture_telemetry.load_scenario(scenario_id, dataset=dataset)

    def diagnose_pipeline_health(self, lookback_minutes: int = 15) -> Dict[str, Any]:
        """Run live OTel/Prometheus/Loki/Tempo pipeline fault diagnostics (R7/R9/R13)."""
        return self.live_telemetry.diagnose_pipeline_health(lookback_minutes=lookback_minutes)

    def extract_timeseries(
        self,
        slo_config: Optional[SloConfig] = None,
        service: Optional[str] = None,
        max_points: int = 120,
    ) -> Dict[str, Any]:
        """Extract chart time-series from the currently active telemetry adapter."""
        slo = slo_config or self.config_manager.get_slo(service)
        return self.telemetry.extract_timeseries(slo, service=service, max_points=max_points)

    def format_pir(self, incident: Incident) -> Dict[str, Any]:
        """Generate structured + Markdown Post-Incident Review including R14 corrections."""
        slo = self.config_manager.get_slo(incident.service)
        corrections = self.store.list_operator_corrections(service=incident.service)
        return format_pir_markdown(incident, slo_config=slo, operator_corrections=corrections)


def build_runtime_container(
    config_dir: Optional[Path | str] = None,
    db_url: Optional[str] = None,
    clock: Optional[ClockPort] = None,
) -> RuntimeContainer:
    """Factory function constructing the full CHA-BAGAN OPS AI runtime container."""
    cm = ConfigManager(config_dir=config_dir)
    return RuntimeContainer(config_manager=cm, db_url=db_url, clock=clock)


__all__ = [
    "BST_TZ",
    "Bulkhead",
    "BulkheadRejectedError",
    "CircuitBreaker",
    "CircuitBreakerOpenError",
    "CircuitState",
    "ConfigManager",
    "DEFAULT_CONFIG_DIR",
    "DEFAULT_FIXTURES_DIR",
    "DEFAULT_SERVICES",
    "DeterministicRulesReasoningAdapter",
    "EventBusNotificationAdapter",
    "FaultReplayReasoningAdapter",
    "FixedClock",
    "FixtureTelemetryAdapter",
    "GitHubPullRequestRemediationAdapter",
    "GitPRRemediationAdapter",
    "LiveStackTelemetryAdapter",
    "OllamaLLMReasoningAdapter",
    "ResilientExecutor",
    "RetryBudget",
    "RuntimeContainer",
    "SQLAlchemyAuditStore",
    "SimulatedClusterRemediationAdapter",
    "SystemClock",
    "build_runtime_container",
    "extract_timeseries_from_counters",
    "extract_timeseries_from_observations",
    "format_bst",
    "format_pir_markdown",
    "list_scenarios",
    "load_adapters_config",
    "load_agent_config",
    "load_all_slo_configs",
    "load_slo_config",
    "parse_duration_minutes",
]
