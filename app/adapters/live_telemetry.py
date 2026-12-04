"""Live HTTP telemetry adapters for Prometheus, Loki, and Tempo (R7/R9/R13).

Each outbound backend is wrapped in `ResilientExecutor` (Circuit Breaker +
Bulkhead + Retry Budget) with bounded query load, exemplar/trace_id join
reporting, and graceful degraded-mode fallback when a backend is unreachable.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

import httpx

from app.adapters.fixture_telemetry import DEFAULT_SERVICES, FixtureTelemetryAdapter
from app.adapters.resilience import ResilientExecutor
from app.adapters.timeseries import (
    extract_timeseries_from_counters,
    extract_timeseries_from_observations,
)
from app.core.models import (
    ChangeRecord,
    CounterSeries,
    LogLine,
    MetricSeries,
    RequestObservation,
    ServiceInfo,
    SloConfig,
    TraceSpan,
)


class LiveStackTelemetryAdapter:
    """Live Prometheus, Loki, Tempo, and OTel Collector adapter with degraded fallback."""

    def __init__(
        self,
        prometheus_url: str = "http://localhost:9090",
        loki_url: str = "http://localhost:3100",
        tempo_url: str = "http://localhost:3200",
        otel_collector_url: str = "http://localhost:8889/metrics",
        timeout_seconds: float = 5.0,
        max_log_lines: int = 200,
        max_traces: int = 50,
        resilience_config: Optional[Dict[str, Any]] = None,
        fallback_adapter: Optional[FixtureTelemetryAdapter] = None,
    ) -> None:
        self.prometheus_url = prometheus_url.rstrip("/")
        self.loki_url = loki_url.rstrip("/")
        self.tempo_url = tempo_url.rstrip("/")
        self.otel_collector_url = otel_collector_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_log_lines = max_log_lines
        self.max_traces = max_traces
        self._fallback = fallback_adapter

        rcfg = dict(resilience_config or {})
        res_kwargs = {
            "failure_threshold": int(rcfg.get("failure_threshold", 3)),
            "recovery_timeout_seconds": float(rcfg.get("recovery_timeout_seconds", 20.0)),
            "max_concurrent": int(rcfg.get("max_concurrent", 6)),
            "acquire_timeout_seconds": float(rcfg.get("acquire_timeout_seconds", 0.5)),
            "max_attempts": int(rcfg.get("max_attempts", 2)),
            "max_retries_per_window": int(rcfg.get("max_retries_per_window", 10)),
            "retry_window_seconds": float(rcfg.get("retry_window_seconds", 60.0)),
            "base_backoff_seconds": float(rcfg.get("base_backoff_seconds", 0.1)),
        }
        self._prom_exec = ResilientExecutor("prometheus", **res_kwargs)
        self._loki_exec = ResilientExecutor("loki", **res_kwargs)
        self._tempo_exec = ResilientExecutor("tempo", **res_kwargs)
        self._otel_exec = ResilientExecutor("otel_collector", **res_kwargs)

        self._lock = threading.Lock()
        self._degraded: Dict[str, str] = {}
        self._last_exemplar_joins: List[Dict[str, Any]] = []

    def _mark_degraded(self, backend: str, reason: str) -> None:
        with self._lock:
            self._degraded[backend] = reason

    def _mark_healthy(self, backend: str) -> None:
        with self._lock:
            self._degraded.pop(backend, None)

    def _http_get_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            return resp.json()

    def check_readiness(self) -> Dict[str, Any]:
        """Probe Prometheus, Loki, Tempo, and OTel Collector health endpoints for `/readyz`."""
        status: Dict[str, Any] = {}
        otel_probe_url = (
            self.otel_collector_url
            if self.otel_collector_url.count("/") >= 3
            else f"{self.otel_collector_url}/metrics"
        )
        probes = [
            ("prometheus", f"{self.prometheus_url}/-/ready", self._prom_exec),
            ("loki", f"{self.loki_url}/ready", self._loki_exec),
            ("tempo", f"{self.tempo_url}/ready", self._tempo_exec),
            ("otel_collector", otel_probe_url, self._otel_exec),
        ]
        for name, url, executor in probes:
            def _probe(target: str = url) -> bool:
                with httpx.Client(timeout=min(2.0, self.timeout_seconds)) as client:
                    r = client.get(target)
                    r.raise_for_status()
                    return True

            ok = executor.call(_probe, fallback=lambda exc: False)
            if ok:
                self._mark_healthy(name)
            else:
                self._mark_degraded(name, "readiness probe failed")
            status[name] = {"healthy": ok, "resilience": executor.get_stats()}
        return status

    def diagnose_pipeline_health(self, lookback_minutes: int = 15) -> Dict[str, Any]:
        """Diagnose live OTel/Prometheus/Loki/Tempo pipeline health & telemetry faults (R7/R9/R13).

        Checks reachability of all 4 backends and detects:
        - `collector_unreachable` (degraded-mode recovery without double-counting)
        - `broken_traceparent` / orphan spans in Tempo
        - `split_tail_sampler` (error logs with trace_ids missing from Tempo)
        - `dropped_exemplars` (5xx metrics present with zero Prometheus exemplars)
        Never raises when any backend or the Collector is offline.
        """
        checked_at = datetime.now(timezone.utc).isoformat()
        backends = self.check_readiness()
        faults: List[Dict[str, Any]] = []

        prom_ok = bool(backends["prometheus"]["healthy"])
        loki_ok = bool(backends["loki"]["healthy"])
        tempo_ok = bool(backends["tempo"]["healthy"])
        otel_ok = bool(backends["otel_collector"]["healthy"])

        if not otel_ok:
            faults.append(
                {
                    "type": "collector_unreachable",
                    "severity": "SEV-2",
                    "summary": "OTel Collector health endpoint unreachable; operating in degraded mode with fallback telemetry and no double-counting.",
                    "backend": "otel_collector",
                }
            )

        for bname, is_ok in (("prometheus", prom_ok), ("loki", loki_ok), ("tempo", tempo_ok)):
            if not is_ok:
                faults.append(
                    {
                        "type": f"{bname}_unreachable",
                        "severity": "SEV-2",
                        "summary": f"{bname.capitalize()} backend is unreachable; circuit-protected fallback active.",
                        "backend": bname,
                    }
                )

        exemplars: List[Dict[str, Any]] = []
        if prom_ok:
            exemplars = self.query_exemplar_joins(lookback_minutes=lookback_minutes)
            err_series = self.get_metric_series(name="istio_requests_total")
            has_5xx = any(
                str(m.labels.get("response_code", "")).startswith("5") and m.value > 0
                for m in err_series
            )
            if has_5xx and not exemplars:
                faults.append(
                    {
                        "type": "dropped_exemplars",
                        "severity": "SEV-3",
                        "summary": "Prometheus has non-zero 5xx request series but zero attached exemplars (metric-to-trace join degraded).",
                        "backend": "prometheus",
                    }
                )

        tempo_trace_ids: set[str] = set()
        orphan_count = 0
        if tempo_ok:
            spans = self.query_spans()
            tempo_trace_ids = {s.trace_id for s in spans if s.trace_id}
            span_ids = {s.span_id for s in spans if s.span_id}
            for sp in spans:
                if sp.parent_span_id and sp.parent_span_id not in span_ids:
                    orphan_count += 1
            if orphan_count > 0:
                faults.append(
                    {
                        "type": "broken_traceparent",
                        "severity": "SEV-2",
                        "summary": f"Detected {orphan_count} orphan span(s) whose parent_span_id is missing (broken traceparent propagation).",
                        "backend": "tempo",
                        "orphan_spans": orphan_count,
                    }
                )

        if loki_ok and tempo_ok:
            logs = self.query_logs(level="error") + self.query_logs(level="warn")
            log_trace_ids = {l.trace_id for l in logs if l.trace_id}
            missing_traces = log_trace_ids - tempo_trace_ids
            if log_trace_ids and missing_traces:
                faults.append(
                    {
                        "type": "split_tail_sampler",
                        "severity": "SEV-2",
                        "summary": (
                            f"{len(missing_traces)}/{len(log_trace_ids)} error-log trace_id(s) "
                            "are missing from Tempo (possible split tail-sampler drop)."
                        ),
                        "backend": "tempo",
                        "missing_trace_count": len(missing_traces),
                    }
                )

        degraded_mode = not (prom_ok and loki_ok and tempo_ok and otel_ok)
        return {
            "healthy": not degraded_mode and len(faults) == 0,
            "degraded_mode": degraded_mode,
            "backends": backends,
            "faults": faults,
            "exemplar_join_count": len(exemplars),
            "checked_at": checked_at,
            "provenance": "measured",
        }

    def extract_timeseries(
        self,
        slo_config: SloConfig,
        service: Optional[str] = None,
        max_points: int = 120,
    ) -> Dict[str, Any]:
        """Extract chart time-series from live Prometheus counters (or fallback observations)."""
        svc = service or slo_config.service
        counters = self.get_counter_series(name="istio_requests_total")
        if counters:
            is_degraded = "prometheus" in self._degraded
            return extract_timeseries_from_counters(
                counters=counters,
                slo_config=slo_config,
                service=svc,
                max_points=max_points,
                provenance="simulated" if is_degraded else "measured",
            )
        if self._fallback is not None:
            obs = self._fallback.get_request_observations(svc)
            return extract_timeseries_from_observations(obs, slo_config, provenance="simulated")
        return extract_timeseries_from_observations([], slo_config, provenance="measured")

    def query_exemplar_joins(
        self,
        metric_query: str = 'istio_requests_total{response_code="503"}',
        lookback_minutes: int = 15,
    ) -> List[Dict[str, Any]]:
        """Query Prometheus exemplars to join metrics directly to Tempo trace_ids."""
        now = int(time.time())
        start = now - lookback_minutes * 60

        def _fetch() -> List[Dict[str, Any]]:
            payload = self._http_get_json(
                f"{self.prometheus_url}/api/v1/query_exemplars",
                params={"query": metric_query, "start": start, "end": now},
            )
            self._mark_healthy("prometheus")
            joins: List[Dict[str, Any]] = []
            for series in payload.get("data") or []:
                for ex in series.get("exemplars") or []:
                    labels = ex.get("labels") or {}
                    trace_id = labels.get("trace_id") or labels.get("traceID")
                    if trace_id:
                        joins.append(
                            {
                                "trace_id": str(trace_id),
                                "value": ex.get("value"),
                                "timestamp": ex.get("timestamp"),
                                "series_labels": series.get("seriesLabels") or {},
                            }
                        )
            return joins

        def _fb(exc: Exception) -> List[Dict[str, Any]]:
            self._mark_degraded("prometheus", f"exemplars unavailable: {exc}")
            return []

        joins = self._prom_exec.call(_fetch, fallback=_fb)
        with self._lock:
            self._last_exemplar_joins = joins
        return joins

    # --- MetricsQueryPort ---

    def get_request_observations(
        self,
        service: str,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
    ) -> List[RequestObservation]:
        # Live Prometheus exposes aggregated counters/series, not raw per-request rows;
        # fall back to fixture observations if configured.
        if self._fallback is not None:
            return self._fallback.get_request_observations(service, window_start, window_end)
        return []

    def get_metric_series(
        self,
        service: Optional[str] = None,
        name: Optional[str] = None,
    ) -> List[MetricSeries]:
        metric_name = name or "istio_requests_total"
        selector = f'{metric_name}{{destination_service="{service}"}}' if service else metric_name
        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(minutes=15)

        def _fetch() -> List[MetricSeries]:
            payload = self._http_get_json(
                f"{self.prometheus_url}/api/v1/query_range",
                params={
                    "query": selector,
                    "start": int(start_dt.timestamp()),
                    "end": int(end_dt.timestamp()),
                    "step": "60s",
                },
            )
            self._mark_healthy("prometheus")
            series_out: List[MetricSeries] = []
            for idx, item in enumerate((payload.get("data") or {}).get("result") or [], start=1):
                labels = {str(k): str(v) for k, v in (item.get("metric") or {}).items()}
                values = item.get("values") or []
                last_val = float(values[-1][1]) if values else 0.0
                series_out.append(
                    MetricSeries(
                        id=f"PROM-{idx:04d}",
                        name=labels.get("__name__", metric_name),
                        labels=labels,
                        window_start=start_dt.isoformat(),
                        window_end=end_dt.isoformat(),
                        value=last_val,
                    )
                )
            return series_out

        def _fb(exc: Exception) -> List[MetricSeries]:
            self._mark_degraded("prometheus", f"query_range failed: {exc}")
            if self._fallback is not None:
                return self._fallback.get_metric_series(service=service, name=name)
            return []

        return self._prom_exec.call(_fetch, fallback=_fb)

    def get_counter_series(
        self,
        name: Optional[str] = None,
    ) -> List[CounterSeries]:
        metric_name = name or "istio_requests_total"
        end_dt = datetime.now(timezone.utc)
        start_dt = end_dt - timedelta(hours=1)

        def _fetch() -> List[CounterSeries]:
            payload = self._http_get_json(
                f"{self.prometheus_url}/api/v1/query_range",
                params={
                    "query": metric_name,
                    "start": int(start_dt.timestamp()),
                    "end": int(end_dt.timestamp()),
                    "step": "60s",
                },
            )
            self._mark_healthy("prometheus")
            out: List[CounterSeries] = []
            for item in (payload.get("data") or {}).get("result") or []:
                labels = {str(k): str(v) for k, v in (item.get("metric") or {}).items()}
                vals = tuple(float(pair[1]) for pair in (item.get("values") or []))
                out.append(
                    CounterSeries(
                        name=labels.get("__name__", metric_name),
                        labels=labels,
                        values=vals,
                        series_type="counter",
                        step_seconds=60,
                    )
                )
            return out

        def _fb(exc: Exception) -> List[CounterSeries]:
            self._mark_degraded("prometheus", f"counter query failed: {exc}")
            if self._fallback is not None:
                return self._fallback.get_counter_series(name=name)
            return []

        return self._prom_exec.call(_fetch, fallback=_fb)

    def get_services(self) -> List[ServiceInfo]:
        if self._fallback is not None:
            return self._fallback.get_services()
        return list(DEFAULT_SERVICES)

    def get_context(self) -> Dict[str, Any]:
        base = self._fallback.get_context() if self._fallback is not None else {}
        with self._lock:
            degraded = dict(self._degraded)
            exemplars = list(self._last_exemplar_joins)
        return {
            **base,
            "telemetry_mode": "live_stack",
            "degraded_mode": bool(degraded),
            "degraded_backends": degraded,
            "exemplar_joins": exemplars,
            "resilience": {
                "prometheus": self._prom_exec.get_stats(),
                "loki": self._loki_exec.get_stats(),
                "tempo": self._tempo_exec.get_stats(),
            },
        }

    # --- LogQueryPort ---

    def query_logs(
        self,
        service: Optional[str] = None,
        trace_id: Optional[str] = None,
        level: Optional[str] = None,
    ) -> List[LogLine]:
        selector = f'{{service_name="{service}"}}' if service else '{service_name=~".+"}'
        if trace_id:
            selector += f' |= "{trace_id}"'
        end_ns = int(time.time() * 1e9)
        start_ns = end_ns - int(3600 * 1e9)

        def _fetch() -> List[LogLine]:
            payload = self._http_get_json(
                f"{self.loki_url}/loki/api/v1/query_range",
                params={
                    "query": selector,
                    "start": start_ns,
                    "end": end_ns,
                    "limit": self.max_log_lines,
                },
            )
            self._mark_healthy("loki")
            lines: List[LogLine] = []
            seq = 0
            for stream in (payload.get("data") or {}).get("result") or []:
                s_labels = stream.get("stream") or {}
                svc = str(s_labels.get("service_name", service or "unknown"))
                lvl = str(s_labels.get("level", level or "info")).lower()
                for ts_ns, msg in stream.get("values") or []:
                    seq += 1
                    ts_iso = datetime.fromtimestamp(int(ts_ns) / 1e9, tz=timezone.utc).isoformat()
                    lines.append(
                        LogLine(
                            id=f"LOKI-{seq:04d}",
                            timestamp=ts_iso,
                            service=svc,
                            level=lvl,
                            message=str(msg),
                            trace_id=s_labels.get("trace_id") or trace_id,
                            response_flags=s_labels.get("response_flags"),
                            upstream_cluster=s_labels.get("upstream_cluster"),
                        )
                    )
            return lines

        def _fb(exc: Exception) -> List[LogLine]:
            self._mark_degraded("loki", f"Loki unreachable: {exc}")
            if self._fallback is not None:
                return self._fallback.query_logs(service=service, trace_id=trace_id, level=level)
            return []

        return self._loki_exec.call(_fetch, fallback=_fb)

    # --- TraceQueryPort ---

    def query_spans(
        self,
        trace_id: Optional[str] = None,
        service: Optional[str] = None,
    ) -> List[TraceSpan]:
        def _fetch() -> List[TraceSpan]:
            params: Dict[str, Any] = {"limit": self.max_traces}
            if service:
                params["q"] = f'{{ resource.service.name="{service}" }}'
            url = (
                f"{self.tempo_url}/api/traces/{trace_id}"
                if trace_id
                else f"{self.tempo_url}/api/search"
            )
            payload = self._http_get_json(url, params=None if trace_id else params)
            self._mark_healthy("tempo")
            spans: List[TraceSpan] = []
            if trace_id:
                seq = 0
                for batch in payload.get("batches") or []:
                    for ss in batch.get("scopeSpans") or []:
                        for sp in ss.get("spans") or []:
                            seq += 1
                            spans.append(
                                TraceSpan(
                                    id=f"TEMPO-{seq:04d}",
                                    trace_id=str(sp.get("traceId", trace_id)),
                                    span_id=str(sp.get("spanId", f"sp-{seq}")),
                                    parent_span_id=sp.get("parentSpanId") or None,
                                    service=service or "unknown",
                                    span_kind=str(sp.get("kind", "INTERNAL")),
                                    status_code="ERROR" if (sp.get("status") or {}).get("code") == 2 else "OK",
                                    attributes={"name": sp.get("name", "")},
                                )
                            )
            else:
                for idx, tr in enumerate(payload.get("traces") or [], start=1):
                    spans.append(
                        TraceSpan(
                            id=f"TEMPO-{idx:04d}",
                            trace_id=str(tr.get("traceID", "")),
                            span_id=f"root-{idx}",
                            parent_span_id=None,
                            service=str(tr.get("rootServiceName", service or "unknown")),
                            span_kind="SERVER",
                            status_code="OK",
                            attributes={
                                "rootTraceName": tr.get("rootTraceName", ""),
                                "durationMs": tr.get("durationMs", 0),
                            },
                        )
                    )
            return spans

        def _fb(exc: Exception) -> List[TraceSpan]:
            self._mark_degraded("tempo", f"Tempo unreachable: {exc}")
            if self._fallback is not None:
                return self._fallback.query_spans(trace_id=trace_id, service=service)
            return []

        return self._tempo_exec.call(_fetch, fallback=_fb)

    # --- ChangeEventPort ---

    def list_changes(
        self,
        sources: Optional[Sequence[str]] = None,
        path: Optional[str] = None,
        object_name: Optional[str] = None,
    ) -> List[ChangeRecord]:
        if self._fallback is not None:
            return self._fallback.list_changes(sources=sources, path=path, object_name=object_name)
        return []

    def get_revision(self, revision_id: str) -> Optional[ChangeRecord]:
        if self._fallback is not None:
            return self._fallback.get_revision(revision_id)
        return None
