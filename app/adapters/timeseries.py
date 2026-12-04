"""Time-series extraction helper for CHA-BAGAN OPS AI charts (5m and 72h).

Extracts error rate, burn rate, latency p99, scrape-gap indices, and
config-driven burn-rate thresholds (zero hardcoded thresholds) from either
Part I `RequestObservation` rows or Part II 72h `CounterSeries` arrays.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from app.core.models import CounterSeries, RequestObservation, SloConfig


def _percentile(values: Sequence[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(math.ceil(pct * len(ordered))) - 1))
    return round(float(ordered[idx]), 2)


def _histogram_p99_from_buckets(bucket_deltas: Dict[float, float], pct: float = 0.99) -> Optional[float]:
    """Compute approximate p99 latency in ms from cumulative Prometheus histogram bucket deltas."""
    if not bucket_deltas:
        return None
    finite_le = sorted(le for le in bucket_deltas if math.isfinite(le))
    inf_total = bucket_deltas.get(float("inf"), 0.0)
    total = max(inf_total, max(bucket_deltas.values(), default=0.0))
    if total <= 0:
        return None
    target = total * pct
    prev_le = 0.0
    prev_count = 0.0
    for le in finite_le:
        count = bucket_deltas[le]
        if count >= target:
            span = max(count - prev_count, 1e-9)
            frac = max(0.0, min(1.0, (target - prev_count) / span))
            return round(prev_le + frac * (le - prev_le), 2)
        prev_le = le
        prev_count = count
    # Exceeded highest finite bucket
    return round(finite_le[-1] * 1.25, 2) if finite_le else None


def _thresholds_from_config(slo_config: SloConfig) -> List[Dict[str, Any]]:
    return [
        {
            "tier": b.tier,
            "factor": b.factor,
            "long_window": b.long_window,
            "short_window": b.short_window,
            "action": b.action,
        }
        for b in slo_config.burn_rate_ladder
    ]


def extract_timeseries_from_observations(
    observations: Sequence[RequestObservation],
    slo_config: SloConfig,
    bucket_seconds: int = 10,
    provenance: str = "simulated",
) -> Dict[str, Any]:
    """Build time-series chart payload from Part I per-request observations."""
    thresholds = _thresholds_from_config(slo_config)
    if not observations:
        return {
            "service": slo_config.service,
            "window_mode": "5m",
            "timestamps": [],
            "error_rate": [],
            "burn_rate": [],
            "latency_p99_ms": [],
            "scrape_gap_indices": [],
            "thresholds": thresholds,
            "provenance": provenance,
        }

    # Apply enabled exclusion rules so chart reflects user-visible SLI
    excluded_rules = [r for r in slo_config.exclusions if r.enabled]

    def _is_excluded(obs: RequestObservation) -> bool:
        for rule in excluded_rules:
            match = rule.match or {}
            if match.get("is_canary") is True and obs.is_canary:
                return True
            if match.get("mesh_rejected") is True and obs.mesh_rejected:
                return True
            if "attempt_number_gt" in match and obs.attempt_number > int(match["attempt_number_gt"]):
                return True
        return False

    min_ts = min(o.timestamp for o in observations)
    max_ts = max(o.timestamp for o in observations)
    bucket_sec = max(1, int(bucket_seconds))
    num_buckets = max(1, int((max_ts - min_ts) // bucket_sec) + 1)

    totals = [0] * num_buckets
    errors = [0] * num_buckets
    latencies: List[List[float]] = [[] for _ in range(num_buckets)]

    for obs in observations:
        if _is_excluded(obs):
            continue
        idx = min(num_buckets - 1, max(0, int((obs.timestamp - min_ts) // bucket_sec)))
        totals[idx] += 1
        if obs.outcome == "error":
            errors[idx] += 1
        if obs.latency_ms > 0:
            latencies[idx].append(obs.latency_ms)

    eb = slo_config.error_budget_fraction
    timestamps: List[str] = []
    err_rates: List[float] = []
    burn_rates: List[float] = []
    p99s: List[Optional[float]] = []

    for i in range(num_buckets):
        ts = datetime.fromtimestamp(min_ts + i * bucket_sec, tz=timezone.utc).isoformat()
        er = (errors[i] / totals[i]) if totals[i] > 0 else 0.0
        timestamps.append(ts)
        err_rates.append(round(er, 6))
        burn_rates.append(round(er / eb, 3))
        p99s.append(_percentile(latencies[i], slo_config.latency_percentile))

    return {
        "service": slo_config.service,
        "window_mode": "5m",
        "timestamps": timestamps,
        "error_rate": err_rates,
        "burn_rate": burn_rates,
        "latency_p99_ms": p99s,
        "scrape_gap_indices": [],
        "thresholds": thresholds,
        "provenance": provenance,
    }


def extract_timeseries_from_counters(
    counters: Sequence[CounterSeries],
    slo_config: SloConfig,
    window: Optional[Dict[str, Any]] = None,
    service: Optional[str] = None,
    max_points: int = 120,
    provenance: str = "simulated",
) -> Dict[str, Any]:
    """Build downsampled 72h time-series chart payload from Part II `CounterSeries`."""
    thresholds = _thresholds_from_config(slo_config)
    svc = service or slo_config.service
    if not counters:
        return {
            "service": svc,
            "window_mode": "72h",
            "timestamps": [],
            "error_rate": [],
            "burn_rate": [],
            "latency_p99_ms": [],
            "scrape_gap_indices": [],
            "thresholds": thresholds,
            "provenance": provenance,
        }

    req_series = [
        c
        for c in counters
        if c.name == "istio_requests_total"
        and (not c.labels.get("destination_service") or c.labels.get("destination_service") == svc)
        and c.labels.get("reporter", "destination") in ("destination", "waypoint")
    ]
    if not req_series:
        req_series = [c for c in counters if c.name == "istio_requests_total"]

    hist_series = [
        c for c in counters if c.name == "istio_request_duration_milliseconds_bucket"
    ]

    n_points = max((len(c.values) for c in req_series), default=0)
    if n_points == 0:
        return {
            "service": svc,
            "window_mode": "72h",
            "timestamps": [],
            "error_rate": [],
            "burn_rate": [],
            "latency_p99_ms": [],
            "scrape_gap_indices": [],
            "thresholds": thresholds,
            "provenance": provenance,
        }

    step_sec = int((window or {}).get("step_seconds", req_series[0].step_seconds or 60))
    start_str = (window or {}).get("start")
    if start_str:
        start_dt = datetime.fromisoformat(str(start_str).replace("Z", "+00:00")).astimezone(timezone.utc)
    else:
        start_dt = datetime.now(timezone.utc) - timedelta(seconds=n_points * step_sec)

    # Compute per-minute counter deltas handling resets (curr < prev -> curr) and None scrape gaps
    per_min_total = [0.0] * n_points
    per_min_err = [0.0] * n_points
    gap_flags = [False] * n_points

    for c in req_series:
        code = str(c.labels.get("response_code", "200"))
        is_err = code.startswith("5")
        prev: Optional[float] = None
        for i, val in enumerate(c.values):
            if val is None:
                gap_flags[i] = True
                prev = None
                continue
            delta = 0.0 if prev is None else (val - prev if val >= prev else val)
            prev = val
            per_min_total[i] += delta
            if is_err:
                per_min_err[i] += delta

    # Per-minute histogram deltas for p99 latency
    hist_deltas: List[Dict[float, float]] = [{} for _ in range(n_points)]
    for c in hist_series:
        le_raw = c.labels.get("le")
        if le_raw is None:
            continue
        le_val = float("inf") if str(le_raw) == "+Inf" else float(le_raw)
        prev = None
        for i, val in enumerate(c.values):
            if val is None:
                prev = None
                continue
            delta = 0.0 if prev is None else (val - prev if val >= prev else val)
            prev = val
            hist_deltas[i][le_val] = hist_deltas[i].get(le_val, 0.0) + delta

    # Downsample cleanly into <= max_points buckets while preserving peaks and scrape gaps
    stride = max(1, math.ceil(n_points / max(1, max_points)))
    eb = slo_config.error_budget_fraction
    timestamps: List[str] = []
    err_rates: List[float] = []
    burn_rates: List[float] = []
    p99s: List[Optional[float]] = []
    scrape_gap_indices: List[int] = []

    for out_idx, start_i in enumerate(range(0, n_points, stride)):
        end_i = min(n_points, start_i + stride)
        ts = (start_dt + timedelta(seconds=start_i * step_sec)).isoformat()
        timestamps.append(ts)

        if any(gap_flags[start_i:end_i]):
            scrape_gap_indices.append(out_idx)

        tot = sum(per_min_total[start_i:end_i])
        err = sum(per_min_err[start_i:end_i])
        er = (err / tot) if tot > 0 else 0.0
        err_rates.append(round(er, 6))
        burn_rates.append(round(er / eb, 3))

        agg_hist: Dict[float, float] = {}
        for j in range(start_i, end_i):
            for le_val, dval in hist_deltas[j].items():
                agg_hist[le_val] = agg_hist.get(le_val, 0.0) + dval
        p99s.append(_histogram_p99_from_buckets(agg_hist, slo_config.latency_percentile))

    return {
        "service": svc,
        "window_mode": "72h",
        "timestamps": timestamps,
        "error_rate": err_rates,
        "burn_rate": burn_rates,
        "latency_p99_ms": p99s,
        "scrape_gap_indices": scrape_gap_indices,
        "thresholds": thresholds,
        "provenance": provenance,
    }
