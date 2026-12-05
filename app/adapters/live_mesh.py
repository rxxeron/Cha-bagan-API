"""Live mesh telemetry adapter: real Prometheus/Loki/Tempo data plus real Git change history.

Selected with `telemetry: mesh`. Unlike `telemetry: live`, it never mixes in fixture data:
every counter, log, span and change record comes from the running mesh, the observability
stack and the GitOps controller. When a backend is down the port returns nothing and the
pipeline reports the gap (missing evidence) instead of silently using fixtures.

Anti-corruption layer duties kept here, at the boundary:
- vendor metric names are normalised (the Collector's Prometheus exporter appends `_total`
  to Envoy counters; the domain uses Envoy's own names);
- series returned by `query_range` are aligned to one minute grid, with `None` marking a gap,
  so the core's counter arithmetic sees equal-length series;
- the controller's commit history is translated into `ChangeRecord`s.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

import httpx

from app.adapters.live_telemetry import LiveStackTelemetryAdapter
from app.core.models import ChangeRecord, CounterSeries, RequestObservation, ServiceInfo

_ENVOY_TOTAL = re.compile(r"^(envoy_cluster_[a-z_]+?)_total$")
_DROP_LABELS = {"job", "instance", "exported_job", "exported_instance", "service_name", "service_namespace"}


class LiveMeshTelemetryAdapter(LiveStackTelemetryAdapter):
    """Telemetry from the real mesh; change events from the GitOps controller."""

    def __init__(
        self,
        *args: Any,
        gitops_state_url: str = "",
        lookback_minutes: int = 60,
        counter_query: str = '{__name__=~"istio_requests_total|envoy_cluster_.*"}',
        emergency_pattern: str = r"^EMERGENCY-",
        **kwargs: Any,
    ) -> None:
        kwargs["fallback_adapter"] = None
        super().__init__(*args, **kwargs)
        self.gitops_state_url = gitops_state_url.rstrip("/")
        self.gitops_base_url = self.gitops_state_url.rsplit("/gitops/", 1)[0] if self.gitops_state_url else ""
        self.lookback_minutes = lookback_minutes
        self.counter_query = counter_query
        self._emergency = re.compile(emergency_pattern, re.IGNORECASE)

    @property
    def adapter_name(self) -> str:
        return "mesh"

    # --- MetricsQueryPort -------------------------------------------------------
    def get_request_observations(
        self,
        service: str,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
    ) -> List[RequestObservation]:
        # Prometheus holds aggregated counters, not per-request rows.
        return []

    def get_counter_series(self, name: Optional[str] = None) -> List[CounterSeries]:
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        start = end - timedelta(minutes=self.lookback_minutes)
        step = 60
        grid = list(range(int(start.timestamp()), int(end.timestamp()) + 1, step))
        query = f'{{__name__="{name}"}}' if name else self.counter_query

        def _fetch() -> List[CounterSeries]:
            payload = self._http_get_json(
                f"{self.prometheus_url}/api/v1/query_range",
                params={"query": query, "start": grid[0], "end": grid[-1], "step": f"{step}s"},
            )
            self._mark_healthy("prometheus")
            out: List[CounterSeries] = []
            for item in (payload.get("data") or {}).get("result") or []:
                raw = {str(k): str(v) for k, v in (item.get("metric") or {}).items()}
                metric = raw.pop("__name__", name or "")
                m = _ENVOY_TOTAL.match(metric)
                if m:
                    metric = m.group(1)
                labels = {k: v for k, v in raw.items() if k not in _DROP_LABELS}
                by_ts = {int(float(ts)): float(val) for ts, val in (item.get("values") or [])}
                values = tuple(by_ts.get(ts) for ts in grid)
                out.append(CounterSeries(name=metric, labels=labels, values=values, series_type="counter", step_seconds=step))
            return out

        def _fb(exc: Exception) -> List[CounterSeries]:
            self._mark_degraded("prometheus", f"counter query failed: {exc}")
            return []

        return self._prom_exec.call(_fetch, fallback=_fb)

    def get_services(self) -> List[ServiceInfo]:
        names: List[str] = []

        def _fetch() -> List[str]:
            payload = self._http_get_json(f"{self.prometheus_url}/api/v1/label/destination_service/values")
            return [str(v) for v in payload.get("data") or []]

        names = self._prom_exec.call(_fetch, fallback=lambda _exc: [])
        return [ServiceInfo(id=n, owner="", edge_path=False) for n in names]

    def get_context(self) -> Dict[str, Any]:
        base = super().get_context()
        base["telemetry_mode"] = "live_mesh"
        state = self._gitops_get("/gitops/state")
        if state:
            base["controllers"] = [
                {
                    "name": state.get("controller", "gitops"),
                    "app": "mesh",
                    "path": str(state.get("path", "")).rsplit("/", 1)[0],
                    "auto_sync": True,
                    "self_heal": bool(state.get("self_heal")),
                    "interval_seconds": state.get("interval_seconds"),
                }
            ]
            base["gitops_synced_revision"] = state.get("synced_revision")
        return base

    # --- ChangeEventPort ----------------------------------------------------------
    def _gitops_get(self, path: str) -> Dict[str, Any]:
        if not self.gitops_base_url:
            return {}
        try:
            with httpx.Client(timeout=max(self.timeout_seconds, 20.0)) as client:
                resp = client.get(f"{self.gitops_base_url}{path}")
                resp.raise_for_status()
                self._mark_healthy("gitops")
                return resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            self._mark_degraded("gitops", f"{path} failed: {exc}")
            return {}

    def list_changes(
        self,
        sources: Optional[Sequence[str]] = None,
        path: Optional[str] = None,
        object_name: Optional[str] = None,
    ) -> List[ChangeRecord]:
        payload = self._gitops_get("/gitops/changes")
        repo = str(payload.get("repo", ""))
        records: List[ChangeRecord] = []
        # The controller lists commits newest first. Only the latest change to an object's field
        # can explain its current value; older ones were superseded (e.g. a bad change, its fix,
        # then the same bad change again) and must not be offered as the cause.
        seen_fields: set = set()
        for item in payload.get("changes") or []:
            field_key = (item.get("object_kind"), item.get("object_name"), item.get("field"))
            if field_key in seen_fields:
                continue
            seen_fields.add(field_key)
            rec = ChangeRecord(
                id=f"{str(item.get('sha', ''))[:7]}:{item.get('object_name', '')}:{item.get('field', '')}",
                source="git",
                timestamp=str(item.get("committed_at", "")),
                author=str(item.get("author_email", "")),
                repository=repo,
                path=str(item.get("path", "")),
                object_kind=str(item.get("object_kind", "")),
                object_name=str(item.get("object_name", "")),
                field=str(item.get("field", "")),
                previous_value=str(item.get("previous_value", "")),
                current_value=str(item.get("current_value", "")),
                commit_sha=str(item.get("sha", ""))[:7],
                message=str(item.get("message", "")),
                is_emergency=bool(self._emergency.search(str(item.get("message", "")))),
                merged_by=str(item.get("committer_email", "")),
                raw=dict(item),
            )
            if sources and rec.source not in sources:
                continue
            if path and path not in rec.path:
                continue
            if object_name and object_name != rec.object_name:
                continue
            records.append(rec)
        return records

    def get_revision(self, revision_id: str) -> Optional[ChangeRecord]:
        for rec in self.list_changes():
            if rec.commit_sha and (revision_id.startswith(rec.commit_sha) or rec.commit_sha.startswith(revision_id)):
                return rec
        return None
