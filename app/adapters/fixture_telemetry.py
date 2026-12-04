"""Fixture-backed telemetry & change-event adapter (Anti-Corruption Layer).

Implements:
- MetricsQueryPort
- LogQueryPort
- TraceQueryPort
- ChangeEventPort

Supports Part I (`fixtures/corrected` default + `fixtures/` original),
Part II 72h advanced (`fixtures/advanced/scenario-<I..Q>.json`),
Part II variants (`fixtures/advanced/variants/<name>.json`), and
Scenario R metadata (`fixtures/agentic/llm-faults.json`).
Reuses `starter/load_fixture.py` via importlib.
"""

from __future__ import annotations

import importlib.util
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.adapters.timeseries import (
    extract_timeseries_from_counters,
    extract_timeseries_from_observations,
)
from app.core.models import (
    ChangeRecord,
    CounterSeries,
    DomainError,
    ErrorCode,
    LogLine,
    MetricSeries,
    RequestObservation,
    ServiceInfo,
    SloConfig,
    TraceSpan,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_FIXTURES_DIR = REPO_ROOT / "fixtures"
STARTER_LOADER_PATH = REPO_ROOT / "starter" / "load_fixture.py"

DEFAULT_SERVICES: Tuple[ServiceInfo, ...] = ()

_SPAN_KIND_MAP = {
    0: "UNSPECIFIED",
    1: "INTERNAL",
    2: "SERVER",
    3: "CLIENT",
    4: "PRODUCER",
    5: "CONSUMER",
}

_STATUS_CODE_MAP = {
    0: "UNSET",
    1: "OK",
    2: "ERROR",
}


def _load_starter_module() -> Any:
    """Load `starter/load_fixture.py` dynamically via importlib."""
    if not STARTER_LOADER_PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location("starter_load_fixture", STARTER_LOADER_PATH)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extract_otlp_attr_value(val: Dict[str, Any]) -> Any:
    if not isinstance(val, dict):
        return val
    if "stringValue" in val:
        return val["stringValue"]
    if "intValue" in val:
        try:
            return int(val["intValue"])
        except (TypeError, ValueError):
            return val["intValue"]
    if "doubleValue" in val:
        try:
            return float(val["doubleValue"])
        except (TypeError, ValueError):
            return val["doubleValue"]
    if "boolValue" in val:
        return bool(val["boolValue"])
    if "arrayValue" in val:
        return [_extract_otlp_attr_value(v) for v in val["arrayValue"].get("values", [])]
    return val


def _extract_otlp_attrs(attrs: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for item in attrs or []:
        key = item.get("key")
        if key:
            out[str(key)] = _extract_otlp_attr_value(item.get("value", {}))
    return out


def _unix_nano_to_iso(ns_raw: Any) -> str:
    try:
        ns = int(ns_raw)
        return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return datetime.now(timezone.utc).isoformat()


def _infer_object_from_path(path: str) -> Tuple[str, str]:
    """Infer Kubernetes object_kind and object_name from a GitOps manifest path."""
    if not path:
        return ("", "")
    lower = path.lower()
    stem = Path(path).stem
    if "destinationrule" in lower:
        return ("DestinationRule", stem)
    if "virtualservice" in lower:
        return ("VirtualService", stem)
    if "envoyfilter" in lower:
        return ("EnvoyFilter", stem)
    if "deployment" in lower:
        return ("Deployment", stem)
    if "configmap" in lower:
        return ("ConfigMap", stem)
    if "gateway" in lower:
        return ("Gateway", stem)
    return ("Manifest", stem)


def list_scenarios(fixtures_dir: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    """Return metadata for all available scenarios (A-H, I-Q, R, and Part II variants)."""
    fdir = Path(fixtures_dir) if fixtures_dir else DEFAULT_FIXTURES_DIR
    scenarios: List[Dict[str, Any]] = []

    part1_index = fdir / "index.json"
    if part1_index.exists():
        data = json.loads(part1_index.read_text(encoding="utf-8"))
        for item in data.get("scenarios", []):
            sid = str(item["id"])
            corrected_exists = (fdir / "corrected" / f"scenario-{sid}.compact.json").exists()
            scenarios.append(
                {
                    "id": sid,
                    "title": item.get("title", f"Scenario {sid}"),
                    "part": "part1",
                    "dataset": "corrected" if corrected_exists else "original",
                    "datasets_available": (
                        ["corrected", "original"] if corrected_exists else ["original"]
                    ),
                    "requirements": item.get("requirements", []),
                    "counts": item.get("counts", {}),
                }
            )

    adv_index = fdir / "advanced" / "index.json"
    if adv_index.exists():
        data = json.loads(adv_index.read_text(encoding="utf-8"))
        for item in data.get("scenarios", []):
            sid = str(item["id"])
            scenarios.append(
                {
                    "id": sid,
                    "title": item.get("title", f"Scenario {sid}"),
                    "part": "part2",
                    "dataset": "advanced",
                    "datasets_available": ["advanced"],
                    "requirements": ["R8", "R9", "R10", "R11", "R16"] if sid == "Q" else ["R8", "R9", "R10", "R11"],
                    "counts": item.get("counts", {}),
                }
            )
        for item in data.get("variants", []):
            vid = str(item["id"])
            scenarios.append(
                {
                    "id": vid,
                    "title": item.get("title", vid),
                    "part": "variant",
                    "dataset": "variant",
                    "datasets_available": ["variant"],
                    "requirements": [item.get("requirement", "R10")],
                    "counts": item.get("counts", {}),
                }
            )

    faults_file = fdir / "agentic" / "llm-faults.json"
    if faults_file.exists():
        faults_data = json.loads(faults_file.read_text(encoding="utf-8"))
        scenarios.append(
            {
                "id": "R",
                "title": "Faulty model output (Scenario R guardrails)",
                "part": "agentic",
                "dataset": "corrected",
                "datasets_available": ["corrected", "original"],
                "requirements": ["R16"],
                "counts": {"llm_faults": len(faults_data.get("outputs", []))},
            }
        )

    return scenarios


class FixtureTelemetryAdapter:
    """Driven adapter implementing Metrics, Logs, Traces, and ChangeEvent ports from fixtures/."""

    def __init__(
        self,
        fixtures_dir: Optional[Path | str] = None,
        default_scenario: Optional[str] = None,
        default_dataset: str = "corrected",
    ) -> None:
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else DEFAULT_FIXTURES_DIR
        self._starter = _load_starter_module()
        self._lock = threading.RLock()
        self._cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._discovered_services: List[ServiceInfo] = self._discover_default_services()
        initial_sid = default_scenario or self._discover_first_scenario()
        self._active_key: Tuple[str, str] = (initial_sid, default_dataset)
        self.load_scenario(initial_sid, dataset=default_dataset)

    def _discover_default_services(self) -> List[ServiceInfo]:
        """Discover the service directory dynamically from available fixture metadata."""
        for folder in (self.fixtures_dir / "corrected", self.fixtures_dir):
            if not folder.exists():
                continue
            for path in sorted(folder.glob("scenario-*.compact.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    svcs = (raw.get("context") or {}).get("services") or []
                    if svcs:
                        return [
                            ServiceInfo(
                                id=str(s["id"]),
                                owner=str(s.get("owner", "TEAM-PLATFORM")),
                                edge_path=bool(s.get("edge_path", False)),
                                measured_at=str(s.get("measured_at", "edge")),
                                dependencies=tuple(s.get("dependencies", [])),
                            )
                            for s in svcs
                            if isinstance(s, dict) and s.get("id")
                        ]
                except (OSError, ValueError):
                    continue
        return []

    def _discover_first_scenario(self) -> str:
        all_scenarios = list_scenarios(self.fixtures_dir)
        if all_scenarios:
            return str(all_scenarios[0]["id"])
        return "default"

    @property
    def active_scenario(self) -> str:
        with self._lock:
            return self._active_key[0]

    @property
    def active_dataset(self) -> str:
        with self._lock:
            return self._active_key[1]

    def _resolve_dataset(self, scenario_id: str, dataset: Optional[str]) -> Tuple[str, str]:
        sid = scenario_id.strip()
        if sid.startswith("corrected/"):
            return sid.split("/", 1)[1], "corrected"
        if sid.startswith("original/"):
            return sid.split("/", 1)[1], "original"
        if sid.startswith("advanced/"):
            return sid.split("/", 1)[1], "advanced"
        if sid.startswith("variants/") or sid.startswith("variant/"):
            return sid.split("/", 1)[1], "variant"

        # Agentic fault-replay scenarios reuse their declared base scenario from llm-faults.json
        faults_file = self.fixtures_dir / "agentic" / "llm-faults.json"
        if sid.upper() == "R" and faults_file.exists():
            base_sid = self._discover_first_scenario()
            try:
                fdata = json.loads(faults_file.read_text(encoding="utf-8"))
                applies = str(fdata.get("applies_to_scenario", "")).split()[0].strip()
                if applies:
                    base_sid = applies
            except (OSError, ValueError):
                pass
            return base_sid, (dataset if dataset in ("corrected", "original") else "corrected")

        if dataset in ("corrected", "original", "advanced", "variant"):
            return sid, dataset

        # Auto-detect dataset from scenario ID
        if (self.fixtures_dir / "advanced" / "variants" / f"{sid}.json").exists():
            return sid, "variant"
        if (self.fixtures_dir / "advanced" / f"scenario-{sid.upper()}.json").exists():
            return sid.upper(), "advanced"
        if (self.fixtures_dir / "corrected" / f"scenario-{sid.upper()}.compact.json").exists():
            return sid.upper(), "corrected"
        if (self.fixtures_dir / f"scenario-{sid.upper()}.compact.json").exists():
            return sid.upper(), "original"

        raise DomainError(
            ErrorCode.NOT_FOUND,
            f"Scenario '{scenario_id}' not found in fixtures directory",
            context={"scenario": scenario_id, "dataset": dataset},
        )

    def load_scenario(
        self,
        scenario_id: str,
        dataset: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Load and activate a scenario; returns parsed normalized bundle."""
        sid, resolved_ds = self._resolve_dataset(scenario_id, dataset)
        cache_key = (sid, resolved_ds)

        with self._lock:
            if cache_key not in self._cache:
                self._cache[cache_key] = self._parse_fixture(sid, resolved_ds)
            self._active_key = cache_key
            return self._cache[cache_key]

    def _active_bundle(self) -> Dict[str, Any]:
        with self._lock:
            return self._cache[self._active_key]

    def _read_raw_fixture(self, sid: str, dataset: str) -> Dict[str, Any]:
        use_starter = (
            self._starter is not None
            and self.fixtures_dir.resolve() == DEFAULT_FIXTURES_DIR.resolve()
        )
        try:
            if dataset == "advanced":
                if use_starter:
                    return self._starter.load_advanced(sid)
                return json.loads(
                    (self.fixtures_dir / "advanced" / f"scenario-{sid}.json").read_text(
                        encoding="utf-8"
                    )
                )
            if dataset == "variant":
                if use_starter:
                    return self._starter.load_variant(sid)
                return json.loads(
                    (self.fixtures_dir / "advanced" / "variants" / f"{sid}.json").read_text(
                        encoding="utf-8"
                    )
                )
            corrected = dataset == "corrected"
            if use_starter:
                return self._starter.load_scenario(sid, corrected=corrected)
            folder = self.fixtures_dir / "corrected" if corrected else self.fixtures_dir
            data = json.loads(
                (folder / f"scenario-{sid}.compact.json").read_text(encoding="utf-8")
            )
            start = datetime.fromisoformat(data["window"]["start"])
            columns = data["request_observations"]["columns"]
            data["requests"] = [
                {
                    **dict(zip(columns, row)),
                    "id": f"REQ-{n:05d}",
                    "timestamp": (start + timedelta(seconds=row[0])).isoformat(),
                }
                for n, row in enumerate(data["request_observations"]["rows"], start=1)
            ]
            return data
        except FileNotFoundError as exc:
            raise DomainError(
                ErrorCode.NOT_FOUND,
                f"Fixture file not found for scenario '{sid}' (dataset={dataset})",
            ) from exc

    def _parse_fixture(self, sid: str, dataset: str) -> Dict[str, Any]:
        raw = self._read_raw_fixture(sid, dataset)
        if dataset in ("advanced", "variant"):
            return self._normalize_part2(raw, sid, dataset)
        return self._normalize_part1(raw, sid, dataset)

    def _normalize_part1(self, raw: Dict[str, Any], sid: str, dataset: str) -> Dict[str, Any]:
        window = raw.get("window") or {}
        start_dt = datetime.fromisoformat(window["start"])

        # Fast path: expand rows directly into RequestObservation
        req_block = raw.get("request_observations") or {}
        cols = req_block.get("columns") or []
        col_idx = {name: i for i, name in enumerate(cols)}
        rows = req_block.get("rows") or []

        ts_i = col_idx.get("timestamp", 0)
        route_i = col_idx.get("route", 1)
        svc_i = col_idx.get("service", 2)
        out_i = col_idx.get("outcome", 3)
        att_i = col_idx.get("attempt_number", 4)
        can_i = col_idx.get("is_canary", 5)
        mesh_i = col_idx.get("mesh_rejected", 6)
        lat_i = col_idx.get("latency_ms", 7)
        merch_i = col_idx.get("merchant_id")
        code_i = col_idx.get("response_code")
        flags_i = col_idx.get("response_flags")
        rep_i = col_idx.get("reporter")

        start_epoch = start_dt.timestamp()
        observations: List[RequestObservation] = []
        for idx, row in enumerate(rows, start=1):
            offset_sec = float(row[ts_i]) if ts_i < len(row) else 0.0
            observations.append(
                RequestObservation(
                    id=f"REQ-{idx:05d}",
                    timestamp=start_epoch + offset_sec,
                    route=str(row[route_i]) if route_i < len(row) else "/",
                    service=str(row[svc_i]) if svc_i < len(row) else "unknown",
                    outcome=str(row[out_i]) if out_i < len(row) else "success",
                    attempt_number=int(row[att_i]) if att_i < len(row) else 1,
                    is_canary=bool(row[can_i]) if can_i < len(row) else False,
                    mesh_rejected=bool(row[mesh_i]) if mesh_i < len(row) else False,
                    latency_ms=float(row[lat_i]) if lat_i < len(row) else 0.0,
                    merchant_id=str(row[merch_i]) if merch_i is not None and row[merch_i] else None,
                    response_code=int(row[code_i]) if code_i is not None and row[code_i] is not None else None,
                    response_flags=str(row[flags_i]) if flags_i is not None and row[flags_i] else "-",
                    reporter=str(row[rep_i]) if rep_i is not None and row[rep_i] else "destination",
                )
            )

        metrics: List[MetricSeries] = [
            MetricSeries(
                id=str(m["id"]),
                name=str(m["name"]),
                labels={str(k): str(v) for k, v in (m.get("labels") or {}).items()},
                window_start=str(m.get("window_start", window.get("start", ""))),
                window_end=str(m.get("window_end", window.get("end", ""))),
                value=float(m["value"]),
            )
            for m in (raw.get("metric_series") or [])
        ]

        logs: List[LogLine] = [
            LogLine(
                id=str(l["id"]),
                timestamp=str(l.get("timestamp", "")),
                service=str(l.get("service", "")),
                level=str(l.get("level", "info")),
                message=str(l.get("message", "")),
                trace_id=l.get("trace_id"),
                response_flags=l.get("response_flags"),
                upstream_cluster=l.get("upstream_cluster"),
                request_id=l.get("request_id"),
                reporter=l.get("reporter"),
            )
            for l in (raw.get("log_lines") or [])
        ]

        spans: List[TraceSpan] = [
            TraceSpan(
                id=str(s["id"]),
                trace_id=str(s["trace_id"]),
                span_id=str(s["span_id"]),
                parent_span_id=s.get("parent_span_id"),
                service=str(s.get("service", "")),
                span_kind=str(s.get("span_kind", "INTERNAL")),
                status_code=str(s.get("status_code", "UNSET")),
                attributes=dict(s.get("attributes") or {}),
            )
            for s in (raw.get("trace_spans") or [])
        ]

        changes: List[ChangeRecord] = [
            ChangeRecord(
                id=str(c.get("id", f"CFG-{i:03d}")),
                source="git",
                timestamp=str(c.get("committed_at", c.get("timestamp", ""))),
                author=str(c.get("author", "")),
                repository=str(c.get("repository", "")),
                path=str(c.get("path", "")),
                object_kind=str(c.get("object_kind", "")),
                object_name=str(c.get("object_name", "")),
                field=str(c.get("field", "")),
                previous_value=str(c.get("previous_value", "")),
                current_value=str(c.get("current_value", "")),
                commit_sha=str(c.get("commit_sha", "")),
                message=str(c.get("message", "")),
                is_emergency=bool(c.get("is_emergency", False)),
                raw=dict(c),
            )
            for i, c in enumerate(raw.get("config_revisions") or [], start=1)
        ]

        raw_ctx = dict(raw.get("context") or {})
        services: List[ServiceInfo] = []
        for s in raw_ctx.get("services") or []:
            services.append(
                ServiceInfo(
                    id=str(s["id"]),
                    owner=str(s.get("owner", "TEAM-PLATFORM")),
                    edge_path=bool(s.get("edge_path", False)),
                    measured_at=str(s.get("measured_at", "edge")),
                    dependencies=tuple(s.get("dependencies", [])),
                    metadata={
                        k: v
                        for k, v in s.items()
                        if k not in ("id", "owner", "edge_path", "measured_at", "dependencies")
                    },
                )
            )
        if not services:
            services = list(self._discovered_services)

        context: Dict[str, Any] = {
            **raw_ctx,
            "scenario": sid,
            "title": raw.get("title", f"Scenario {sid}"),
            "dataset": dataset,
            "reading_mode": "corrected" if dataset == "corrected" else "part1",
            "window": window,
            "corrections": raw.get("corrections") or [],
            "errata": raw.get("errata") or [],
        }

        return {
            "observations": observations,
            "metrics": metrics,
            "counters": [],
            "logs": logs,
            "spans": spans,
            "changes": changes,
            "services": services,
            "context": context,
        }

    def _normalize_part2(self, raw: Dict[str, Any], sid: str, dataset: str) -> Dict[str, Any]:
        window = raw.get("window") or {}
        step_seconds = int(window.get("step_seconds", 60))

        counters: List[CounterSeries] = []
        metrics: List[MetricSeries] = []
        for idx, c in enumerate(raw.get("counters") or [], start=1):
            vals = tuple(None if v is None else float(v) for v in (c.get("values") or []))
            labels = {str(k): str(v) for k, v in (c.get("labels") or {}).items()}
            stype = str(c.get("type", "counter"))
            counters.append(
                CounterSeries(
                    name=str(c["name"]),
                    labels=labels,
                    values=vals,
                    series_type=stype,
                    step_seconds=step_seconds,
                )
            )
            # Compute a recent 5-minute delta (or last gauge value) as a MetricSeries summary
            non_null = [v for v in vals if v is not None]
            if non_null:
                if stype == "gauge":
                    summary_val = non_null[-1]
                else:
                    recent = [v for v in vals[-6:] if v is not None]
                    if len(recent) >= 2:
                        delta = recent[-1] - recent[0]
                        summary_val = delta if delta >= 0 else recent[-1]
                    else:
                        summary_val = 0.0
                metrics.append(
                    MetricSeries(
                        id=f"MET-{sid}-{idx:03d}",
                        name=str(c["name"]),
                        labels=labels,
                        window_start=str(window.get("start", "")),
                        window_end=str(window.get("end", "")),
                        value=float(summary_val),
                    )
                )

        # Parse OTLP traces -> TraceSpan
        spans: List[TraceSpan] = []
        otlp = raw.get("otlp") or {}
        span_seq = 0
        for rs in (otlp.get("traces") or {}).get("resourceSpans", []):
            res_attrs = _extract_otlp_attrs((rs.get("resource") or {}).get("attributes"))
            svc_name = str(res_attrs.get("service.name", "unknown"))
            for ss in rs.get("scopeSpans", []):
                for sp in ss.get("spans", []):
                    span_seq += 1
                    attrs = _extract_otlp_attrs(sp.get("attributes"))
                    if sp.get("name"):
                        attrs.setdefault("span.name", sp["name"])
                    if sp.get("startTimeUnixNano") and sp.get("endTimeUnixNano"):
                        try:
                            dur_ms = (
                                int(sp["endTimeUnixNano"]) - int(sp["startTimeUnixNano"])
                            ) / 1e6
                            attrs.setdefault("duration_ms", round(dur_ms, 2))
                        except (TypeError, ValueError):
                            pass
                    kind_raw = sp.get("kind", 0)
                    span_kind = (
                        _SPAN_KIND_MAP.get(int(kind_raw), str(kind_raw))
                        if isinstance(kind_raw, int)
                        else str(kind_raw)
                    )
                    status_raw = (sp.get("status") or {}).get("code", 0)
                    status_code = (
                        _STATUS_CODE_MAP.get(int(status_raw), str(status_raw))
                        if isinstance(status_raw, int)
                        else str(status_raw)
                    )
                    parent_id = sp.get("parentSpanId") or None
                    spans.append(
                        TraceSpan(
                            id=f"SPN-{sid}-{span_seq:03d}",
                            trace_id=str(sp.get("traceId", "")),
                            span_id=str(sp.get("spanId", "")),
                            parent_span_id=parent_id,
                            service=svc_name,
                            span_kind=span_kind,
                            status_code=status_code,
                            attributes=attrs,
                        )
                    )

        # Parse OTLP logs -> LogLine
        logs: List[LogLine] = []
        log_seq = 0
        for rl in (otlp.get("logs") or {}).get("resourceLogs", []):
            res_attrs = _extract_otlp_attrs((rl.get("resource") or {}).get("attributes"))
            svc_name = str(res_attrs.get("service.name", "unknown"))
            for sl in rl.get("scopeLogs", []):
                for lr in sl.get("logRecords", []):
                    log_seq += 1
                    attrs = _extract_otlp_attrs(lr.get("attributes"))
                    body = lr.get("body") or {}
                    msg = (
                        str(body.get("stringValue"))
                        if isinstance(body, dict) and "stringValue" in body
                        else str(body)
                    )
                    logs.append(
                        LogLine(
                            id=f"LOG-{sid}-{log_seq:03d}",
                            timestamp=_unix_nano_to_iso(lr.get("timeUnixNano")),
                            service=svc_name,
                            level=str(lr.get("severityText", "INFO")).lower(),
                            message=msg,
                            trace_id=lr.get("traceId") or None,
                            response_flags=attrs.get("response_flags") or attrs.get("envoy.response_flags"),
                            upstream_cluster=attrs.get("upstream_cluster"),
                            request_id=attrs.get("request_id"),
                            reporter=attrs.get("reporter"),
                        )
                    )

        # Parse 4-source change_events -> ChangeRecord
        changes: List[ChangeRecord] = []
        for idx, ev in enumerate(raw.get("change_events") or [], start=1):
            source = str(ev.get("source", "git"))
            path = str(ev.get("path", ""))
            inferred_kind, inferred_name = _infer_object_from_path(path)
            obj_kind = str(ev.get("object_kind") or inferred_kind)
            obj_name = str(ev.get("object_name") or inferred_name)
            if not obj_name and ev.get("resource"):
                parts = str(ev["resource"]).split("/", 1)
                if len(parts) == 2:
                    obj_kind = obj_kind or parts[0]
                    obj_name = parts[1]
                else:
                    obj_name = parts[0]
            if not obj_name and ev.get("flag"):
                obj_kind = "FeatureFlag"
                obj_name = str(ev["flag"])
            if not obj_name and ev.get("app"):
                obj_kind = obj_kind or "Application"
                obj_name = str(ev["app"])

            rec_id = str(
                ev.get("id")
                or ev.get("change_record")
                or (f"GIT-{ev['sha'][:7]}" if ev.get("sha") else f"CHG-{sid}-{idx:03d}")
            )
            changes.append(
                ChangeRecord(
                    id=rec_id,
                    source=source,
                    timestamp=str(ev.get("at", ev.get("timestamp", ""))),
                    author=str(ev.get("author", ev.get("user", ev.get("actor", "")))),
                    repository=str(ev.get("repo", ev.get("repository", ""))),
                    path=path,
                    object_kind=obj_kind,
                    object_name=obj_name,
                    field=str(ev.get("field", "")),
                    previous_value=str(ev.get("previous", ev.get("previous_value", ""))),
                    current_value=str(ev.get("current", ev.get("current_value", ""))),
                    commit_sha=str(ev.get("sha", ev.get("commit_sha", ev.get("revision", "")))),
                    message=str(ev.get("message", ev.get("reason", ""))),
                    is_emergency=bool(ev.get("is_emergency", False)),
                    merged_by=str(ev.get("merged_by", "")),
                    signed=ev.get("signed") if "signed" in ev else None,
                    squash=bool(ev.get("squash", False)),
                    change_record_id=str(ev.get("change_record", "")),
                    controller=str(ev.get("controller", "")),
                    event=str(ev.get("event", "")),
                    verb=str(ev.get("verb", "")),
                    resource=str(ev.get("resource", "")),
                    flag_key=str(ev.get("flag", "")),
                    raw=dict(ev),
                )
            )

        raw_ctx = dict(raw.get("context") or {})
        context: Dict[str, Any] = {
            **raw_ctx,
            "scenario": sid,
            "title": raw.get("title", f"Scenario {sid}"),
            "dataset": dataset,
            "reading_mode": "advanced",
            "window": window,
            "notes": raw.get("notes") or [],
        }

        return {
            "observations": [],
            "metrics": metrics,
            "counters": counters,
            "logs": logs,
            "spans": spans,
            "changes": changes,
            "services": list(self._discovered_services),
            "context": context,
        }

    # --- MetricsQueryPort ---

    def get_request_observations(
        self,
        service: str,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
    ) -> List[RequestObservation]:
        obs = self._active_bundle()["observations"]
        start_ts = datetime.fromisoformat(window_start).timestamp() if window_start else None
        end_ts = datetime.fromisoformat(window_end).timestamp() if window_end else None

        result: List[RequestObservation] = []
        for item in obs:
            if service and item.service != service:
                continue
            if start_ts is not None and item.timestamp < start_ts:
                continue
            if end_ts is not None and item.timestamp > end_ts:
                continue
            result.append(item)
        return result

    def get_metric_series(
        self,
        service: Optional[str] = None,
        name: Optional[str] = None,
    ) -> List[MetricSeries]:
        metrics = self._active_bundle()["metrics"]
        result: List[MetricSeries] = []
        for m in metrics:
            if name and m.name != name:
                continue
            if service:
                svc_label = m.labels.get("service") or m.labels.get("destination_service")
                if svc_label and svc_label != service:
                    continue
            result.append(m)
        return result

    def get_counter_series(
        self,
        name: Optional[str] = None,
    ) -> List[CounterSeries]:
        counters = self._active_bundle()["counters"]
        if not name:
            return list(counters)
        return [c for c in counters if c.name == name]

    def get_services(self) -> List[ServiceInfo]:
        return list(self._active_bundle()["services"])

    def get_context(self) -> Dict[str, Any]:
        return dict(self._active_bundle()["context"])

    def extract_timeseries(
        self,
        slo_config: SloConfig,
        service: Optional[str] = None,
        max_points: int = 120,
    ) -> Dict[str, Any]:
        """Extract chart time-series (5m observations or 72h counters) for the active fixture."""
        bundle = self._active_bundle()
        svc = service or slo_config.service
        counters = bundle.get("counters") or []
        if counters:
            return extract_timeseries_from_counters(
                counters=counters,
                slo_config=slo_config,
                window=bundle.get("context", {}).get("window"),
                service=svc,
                max_points=max_points,
                provenance="simulated",
            )
        obs = [o for o in (bundle.get("observations") or []) if not svc or o.service == svc]
        return extract_timeseries_from_observations(obs, slo_config, provenance="simulated")

    # --- LogQueryPort ---

    def query_logs(
        self,
        service: Optional[str] = None,
        trace_id: Optional[str] = None,
        level: Optional[str] = None,
    ) -> List[LogLine]:
        logs = self._active_bundle()["logs"]
        result: List[LogLine] = []
        for line in logs:
            if service and line.service != service:
                continue
            if trace_id and line.trace_id != trace_id:
                continue
            if level and line.level.lower() != level.lower():
                continue
            result.append(line)
        return result

    # --- TraceQueryPort ---

    def query_spans(
        self,
        trace_id: Optional[str] = None,
        service: Optional[str] = None,
    ) -> List[TraceSpan]:
        spans = self._active_bundle()["spans"]
        result: List[TraceSpan] = []
        for sp in spans:
            if trace_id and sp.trace_id != trace_id:
                continue
            if service and sp.service != service:
                continue
            result.append(sp)
        return result

    # --- ChangeEventPort ---

    def list_changes(
        self,
        sources: Optional[Sequence[str]] = None,
        path: Optional[str] = None,
        object_name: Optional[str] = None,
    ) -> List[ChangeRecord]:
        changes = self._active_bundle()["changes"]
        allowed_sources = set(sources) if sources else None
        result: List[ChangeRecord] = []
        for ch in changes:
            if allowed_sources is not None and ch.source not in allowed_sources:
                continue
            if path and path not in ch.path:
                continue
            if object_name and object_name.lower() not in ch.object_name.lower():
                continue
            result.append(ch)
        return result

    def get_revision(self, revision_id: str) -> Optional[ChangeRecord]:
        for ch in self._active_bundle()["changes"]:
            if ch.id == revision_id or ch.commit_sha == revision_id:
                return ch
        return None
