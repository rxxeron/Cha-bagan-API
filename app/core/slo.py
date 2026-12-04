"""SLO, Exclusion Rules, MWMB Burn-Rate, and Counter Analysis Engine.

Pure Python stdlib ONLY (Section 19).
Implements Strategy + Specification for configurable exclusion rules,
4-tier Multi-Window Multi-Burn-Rate (MWMB) alerting, 30-day error budget,
72h cumulative counter resets, null scrape-gap detection, p99 latency SLI,
per-merchant SLI, low-traffic guard, occurrences vs timeslices budgeting,
and OpenSLO / Prometheus rule export.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict
import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core.models import (
    BurnRateResult,
    BurnRateWindow,
    CounterSeries,
    ExclusionImpact,
    ExclusionRule,
    MetricSeries,
    RequestObservation,
    SloConfig,
    SloEvaluation,
)


# ---------------------------------------------------------------------------
# Default Burn-Rate Ladder & Duration Parsing
# ---------------------------------------------------------------------------

DEFAULT_BURN_RATE_LADDER: Tuple[BurnRateWindow, ...] = (
    BurnRateWindow(tier=1, long_window="1h", short_window="5m", factor=14.4, action="page", long_minutes=60, short_minutes=5),
    BurnRateWindow(tier=2, long_window="6h", short_window="30m", factor=6.0, action="page", long_minutes=360, short_minutes=30),
    BurnRateWindow(tier=3, long_window="1d", short_window="2h", factor=3.0, action="page", long_minutes=1440, short_minutes=120),
    BurnRateWindow(tier=4, long_window="3d", short_window="6h", factor=1.0, action="page", long_minutes=4320, short_minutes=360),
)

_DURATION_RE = re.compile(r"^(\d+)([smhd])$")


def parse_duration_minutes(spec: str) -> int:
    """Convert '5m', '1h', '1d', '3d' to integer minutes."""
    m = _DURATION_RE.match(spec.strip().lower())
    if not m:
        raise ValueError(f"Unsupported duration spec: {spec!r}")
    value = int(m.group(1))
    unit = m.group(2)
    if unit == "s":
        return max(1, value // 60)
    if unit == "m":
        return value
    if unit == "h":
        return value * 60
    if unit == "d":
        return value * 1440
    raise ValueError(f"Unsupported duration unit: {unit!r}")


# ---------------------------------------------------------------------------
# Strategy + Specification Pattern for Exclusion Rules
# ---------------------------------------------------------------------------


class ExclusionSpecification(ABC):
    """Specification interface for request exclusion rules."""

    @abstractmethod
    def matches(self, obs: RequestObservation) -> bool:
        ...


class PredicateExclusionSpec(ExclusionSpecification):
    """Configurable predicate-based specification matching RequestObservation fields."""

    def __init__(self, match_criteria: Dict[str, Any]) -> None:
        self._criteria = dict(match_criteria)

    def matches(self, obs: RequestObservation) -> bool:
        if not self._criteria:
            return False
        for key, expected in self._criteria.items():
            if key.endswith("_gt"):
                attr = key[:-3]
                val = getattr(obs, attr, None)
                if val is None or not (val > expected):
                    return False
            elif key.endswith("_gte"):
                attr = key[:-4]
                val = getattr(obs, attr, None)
                if val is None or not (val >= expected):
                    return False
            elif key.endswith("_lt"):
                attr = key[:-3]
                val = getattr(obs, attr, None)
                if val is None or not (val < expected):
                    return False
            elif key.endswith("_lte"):
                attr = key[:-4]
                val = getattr(obs, attr, None)
                if val is None or not (val <= expected):
                    return False
            elif key.endswith("_in"):
                attr = key[:-3]
                val = getattr(obs, attr, None)
                if val not in expected:
                    return False
            else:
                val = getattr(obs, key, None)
                if val != expected:
                    return False
        return True


class CanaryRouteSpec(ExclusionSpecification):
    def matches(self, obs: RequestObservation) -> bool:
        return bool(obs.is_canary)


class MeshLocalRateLimitSpec(ExclusionSpecification):
    def matches(self, obs: RequestObservation) -> bool:
        return bool(obs.mesh_rejected)


class RetriedAttemptSpec(ExclusionSpecification):
    def matches(self, obs: RequestObservation) -> bool:
        return obs.attempt_number > 1


def build_exclusion_spec(rule: ExclusionRule) -> ExclusionSpecification:
    """Factory mapping an ExclusionRule to its Strategy/Specification."""
    if rule.match:
        return PredicateExclusionSpec(rule.match)
    if rule.id == "canary-route":
        return CanaryRouteSpec()
    if rule.id == "mesh-local-rate-limit":
        return MeshLocalRateLimitSpec()
    if rule.id == "retried-attempt":
        return RetriedAttemptSpec()
    return PredicateExclusionSpec({})


# ---------------------------------------------------------------------------
# Cumulative Counter Helpers (Resets + Scrape Gaps)
# ---------------------------------------------------------------------------


def compute_counter_deltas(
    values: Sequence[Optional[float]],
) -> Tuple[List[Optional[float]], int, int]:
    """Compute per-step deltas from a cumulative counter series.

    Handles:
    - `None` scrape gaps (returns `None` at gap transitions, counts gaps)
    - Pod/process counter resets (`curr < prev` -> treats `curr` as delta, counts resets)
    """
    deltas: List[Optional[float]] = []
    resets = 0
    gaps = 0
    prev_val: Optional[float] = None
    in_gap = False

    for _i, val in enumerate(values):
        if val is None:
            if not in_gap:
                gaps += 1
                in_gap = True
            deltas.append(None)
            continue

        if in_gap:
            in_gap = False
            # First sample after a gap: compute delta from last known non-null if available
            if prev_val is None:
                deltas.append(0.0)
            elif val < prev_val:
                resets += 1
                deltas.append(float(val))
            else:
                deltas.append(float(val - prev_val))
            prev_val = float(val)
            continue

        if prev_val is None:
            # First point in series: cannot know prior rate, delta 0 (or baseline)
            deltas.append(0.0)
        elif val < prev_val:
            resets += 1
            deltas.append(float(val))
        else:
            deltas.append(float(val - prev_val))
        prev_val = float(val)

    return deltas, resets, gaps


def _window_sum(deltas: Sequence[Optional[float]], window_points: int) -> float:
    if not deltas or window_points <= 0:
        return 0.0
    tail = deltas[-window_points:]
    return sum(v for v in tail if v is not None and v >= 0.0)


# ---------------------------------------------------------------------------
# Histogram p99 Latency Estimator
# ---------------------------------------------------------------------------


def estimate_histogram_quantile(
    bucket_counts: Dict[str, float],
    quantile: float = 0.99,
) -> Optional[float]:
    """Estimate quantile (e.g., p99) from cumulative Prometheus histogram buckets."""
    if not bucket_counts:
        return None

    parsed: List[Tuple[float, float]] = []
    inf_count: Optional[float] = None
    for le_str, count in bucket_counts.items():
        if le_str in ("+Inf", "Inf", "inf"):
            inf_count = float(count)
        else:
            try:
                parsed.append((float(le_str), float(count)))
            except ValueError:
                continue

    parsed.sort(key=lambda pair: pair[0])
    total = inf_count if inf_count is not None else (parsed[-1][1] if parsed else 0.0)
    if total <= 0.0:
        return None

    rank = quantile * total
    prev_bound = 0.0
    prev_count = 0.0
    for bound, count in parsed:
        if count >= rank:
            bucket_delta = count - prev_count
            if bucket_delta <= 0.0:
                return bound
            fraction = (rank - prev_count) / bucket_delta
            return prev_bound + fraction * (bound - prev_bound)
        prev_bound = bound
        prev_count = count

    # Falls into +Inf bucket: return highest finite bucket bound
    return parsed[-1][0] if parsed else None


def percentile(values: Sequence[float], q: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = (len(s) - 1) * q
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return float(s[lo])
    return float(s[lo] + (s[hi] - s[lo]) * (idx - lo))


# ---------------------------------------------------------------------------
# Main SLO Evaluator
# ---------------------------------------------------------------------------


class SloEngine:
    """Computes SLIs, exclusion impacts, MWMB burn rates, budgets, and exports."""

    def evaluate_observations(
        self,
        observations: Sequence[RequestObservation],
        config: SloConfig,
        metric_series: Optional[Sequence[MetricSeries]] = None,
        window_duration_minutes: int = 5,
        reading_mode: str = "part1",
        prior_budget_consumed_fraction: float = 0.0,
    ) -> SloEvaluation:
        """Evaluate Part I / request-level observations against SloConfig."""
        raw_total = len(observations)
        raw_errors = sum(1 for o in observations if o.outcome != "success")
        raw_error_rate = (raw_errors / raw_total) if raw_total > 0 else 0.0

        # Build specifications for all configured rules
        rules = list(config.exclusions)
        specs = [(rule, build_exclusion_spec(rule)) for rule in rules]

        # Track which rules match each observation
        rule_matches: Dict[str, List[bool]] = {
            rule.id: [spec.matches(obs) for obs in observations]
            for rule, spec in specs
        }

        # Combined mask for all enabled rules
        excluded_mask = [False] * raw_total
        for rule, _ in specs:
            if rule.enabled:
                flags = rule_matches[rule.id]
                for i, matched in enumerate(flags):
                    if matched:
                        excluded_mask[i] = True

        user_visible_obs = [obs for i, obs in enumerate(observations) if not excluded_mask[i]]
        uv_total = len(user_visible_obs)
        uv_errors = sum(1 for o in user_visible_obs if o.outcome != "success")
        uv_error_rate = (uv_errors / uv_total) if uv_total > 0 else 0.0

        budget_fraction = config.error_budget_fraction
        sli = 1.0 - uv_error_rate

        # Support timeslices budgeting method when requested
        if config.budgeting_method == "timeslices" and user_visible_obs:
            by_minute: Dict[int, List[RequestObservation]] = defaultdict(list)
            for obs in user_visible_obs:
                by_minute[int(obs.timestamp // 60)].append(obs)
            good_slices = 0
            for slice_obs in by_minute.values():
                s_err = sum(1 for o in slice_obs if o.outcome != "success")
                if (s_err / len(slice_obs)) <= budget_fraction:
                    good_slices += 1
            sli = good_slices / len(by_minute)
            uv_error_rate = 1.0 - sli

        burn_rate = uv_error_rate / budget_fraction if budget_fraction > 0 else 0.0

        # Per-rule ExclusionImpact: removed counts + recomputed SLI without that rule
        exclusion_impacts: List[ExclusionImpact] = []
        removed_by_id: Dict[str, int] = {}
        for rule, _ in specs:
            flags = rule_matches[rule.id]
            removed_total = sum(1 for m in flags if m)
            removed_errors = sum(
                1 for i, m in enumerate(flags) if m and observations[i].outcome != "success"
            )
            removed_successes = removed_total - removed_errors
            removed_by_id[rule.id] = removed_total

            # Recompute SLI if THIS rule were disabled (all other enabled rules still active)
            without_total = 0
            without_errors = 0
            for i, obs in enumerate(observations):
                excluded_by_other = False
                for other_rule, _ in specs:
                    if other_rule.id != rule.id and other_rule.enabled:
                        if rule_matches[other_rule.id][i]:
                            excluded_by_other = True
                            break
                if not excluded_by_other:
                    without_total += 1
                    if obs.outcome != "success":
                        without_errors += 1

            err_without = (without_errors / without_total) if without_total > 0 else 0.0
            sli_without = 1.0 - err_without
            br_without = err_without / budget_fraction if budget_fraction > 0 else 0.0

            exclusion_impacts.append(
                ExclusionImpact(
                    rule_id=rule.id,
                    enabled=rule.enabled,
                    removed_total=removed_total,
                    removed_errors=removed_errors,
                    removed_successes=removed_successes,
                    sli_without_rule=round(sli_without, 6),
                    error_rate_without_rule=round(err_without, 6),
                    burn_rate_without_rule=round(br_without, 4),
                )
            )

        # Low-traffic guard
        low_traffic_guarded = uv_total < config.min_requests_for_page

        # Evaluate 4-tier MWMB burn-rate ladder
        ladder = config.burn_rate_ladder or DEFAULT_BURN_RATE_LADDER
        burn_rate_results: List[BurnRateResult] = []
        highest_firing_tier: Optional[int] = None

        for tier_cfg in ladder:
            short_min = tier_cfg.short_minutes or parse_duration_minutes(tier_cfg.short_window)
            # In a short observation window (e.g. 5m Part I fixture), only tiers whose
            # short window fits within the observed window can fire without extrapolation.
            window_eligible = window_duration_minutes >= short_min
            firing = (
                (not low_traffic_guarded)
                and window_eligible
                and (burn_rate >= tier_cfg.factor)
            )
            if firing and (highest_firing_tier is None or tier_cfg.tier < highest_firing_tier):
                highest_firing_tier = tier_cfg.tier

            burn_rate_results.append(
                BurnRateResult(
                    tier=tier_cfg.tier,
                    long_window=tier_cfg.long_window,
                    short_window=tier_cfg.short_window,
                    threshold_factor=tier_cfg.factor,
                    long_burn_rate=round(burn_rate, 4),
                    short_burn_rate=round(burn_rate, 4),
                    long_error_rate=round(uv_error_rate, 6),
                    short_error_rate=round(uv_error_rate, 6),
                    firing=firing,
                    action=tier_cfg.action,
                    window_eligible=window_eligible,
                )
            )

        # 30-day error budget consumption for this window
        window_total_minutes = config.window_days * 24 * 60
        window_budget_share = (burn_rate * window_duration_minutes) / window_total_minutes
        consumed_fraction = min(1.0, prior_budget_consumed_fraction + window_budget_share)
        remaining_fraction = max(0.0, 1.0 - consumed_fraction)

        # Shed rate (Case C)
        shed_count = removed_by_id.get("mesh-local-rate-limit", 0)
        shed_rate = (shed_count / raw_total) if raw_total > 0 else 0.0

        # Retry amplification (Case D)
        retry_count = removed_by_id.get("retried-attempt", 0)
        retry_amp: Optional[Dict[str, float]] = None
        if retry_count > 0 or (
            metric_series
            and any(m.name == "upstream_rq_retry" and m.value > 0 for m in metric_series)
        ):
            m_total = float(raw_total)
            m_retry = float(retry_count)
            if metric_series:
                for m in metric_series:
                    if m.name == "upstream_rq_total":
                        m_total = float(m.value)
                    elif m.name == "upstream_rq_retry":
                        m_retry = float(m.value)
            internal_error_rate = (raw_errors / uv_total) if uv_total > 0 else 0.0
            failed_attempt_rate = (raw_errors / raw_total) if raw_total > 0 else 0.0
            attempts_per_failed = (raw_errors / uv_errors) if uv_errors > 0 else 1.0
            load_amp = (raw_total / uv_total) if uv_total > 0 else 1.0
            retry_amp = {
                "upstream_rq_total": m_total,
                "upstream_rq_retry": m_retry,
                "internal_error_rate": round(internal_error_rate, 6),
                "amplification_factor": round(attempts_per_failed, 4),
                "failed_attempt_rate": round(failed_attempt_rate, 6),
                "attempts_per_failed_request": round(attempts_per_failed, 4),
                "load_amplification": round(load_amp, 4),
            }

        # Latency p99 across user-visible observations & affected routes
        latencies = [o.latency_ms for o in user_visible_obs if o.latency_ms > 0]
        p99_ms = percentile(latencies, config.latency_percentile) if latencies else None
        latency_breached = (
            p99_ms is not None and p99_ms > config.latency_objective_ms
        )

        # Route-level error/latency breakdown
        route_stats: Dict[str, List[RequestObservation]] = defaultdict(list)
        for o in user_visible_obs:
            route_stats[o.route].append(o)
        affected_routes: List[str] = []
        for route, r_obs in sorted(route_stats.items()):
            r_err = sum(1 for o in r_obs if o.outcome != "success")
            r_rate = r_err / len(r_obs) if r_obs else 0.0
            r_p99 = percentile([o.latency_ms for o in r_obs], config.latency_percentile) or 0.0
            if (len(r_obs) >= config.min_requests_for_page and r_rate > budget_fraction) or (
                r_p99 > config.latency_objective_ms
            ):
                affected_routes.append(route)

        return SloEvaluation(
            service=config.service,
            objective=config.objective,
            window_days=config.window_days,
            budgeting_method=config.budgeting_method,
            raw_total=raw_total,
            raw_errors=raw_errors,
            raw_error_rate=round(raw_error_rate, 6),
            user_visible_total=uv_total,
            user_visible_errors=uv_errors,
            user_visible_error_rate=round(uv_error_rate, 6),
            sli=round(sli, 6),
            burn_rate=round(burn_rate, 4),
            error_budget_total_fraction=round(budget_fraction, 6),
            error_budget_consumed_fraction=round(consumed_fraction, 6),
            error_budget_remaining_fraction=round(remaining_fraction, 6),
            exclusions=exclusion_impacts,
            burn_rate_tiers=burn_rate_results,
            paging=highest_firing_tier is not None,
            highest_firing_tier=highest_firing_tier,
            shed_rate=round(shed_rate, 6),
            retry_amplification=retry_amp,
            latency_p99_ms=round(p99_ms, 2) if p99_ms is not None else None,
            latency_sli_breached=latency_breached,
            affected_routes=affected_routes,
            low_traffic_guarded=low_traffic_guarded,
            reading_mode=reading_mode,
        )

    def evaluate_counters(
        self,
        counters: Sequence[CounterSeries],
        config: SloConfig,
        prior_budget_consumed_fraction: float = 0.0,
    ) -> SloEvaluation:
        """Evaluate Part II 72h cumulative counters (resets, scrape gaps, MWMB, p99, merchants)."""
        total_resets = 0
        total_gaps = 0
        step_seconds = counters[0].step_seconds if counters else 60
        points_per_min = max(1, 60 // max(1, step_seconds))

        # Separate series by metric name
        req_series: List[Tuple[CounterSeries, List[Optional[float]]]] = []
        merchant_series: List[Tuple[CounterSeries, List[Optional[float]]]] = []
        duration_buckets: Dict[str, Dict[str, List[Optional[float]]]] = defaultdict(dict)

        for cs in counters:
            if cs.series_type == "gauge":
                continue
            deltas, resets, gaps = compute_counter_deltas(cs.values)
            total_resets += resets
            total_gaps = max(total_gaps, gaps)

            if cs.name == "istio_requests_total":
                req_series.append((cs, deltas))
            elif cs.name == "payments_requests_total":
                merchant_series.append((cs, deltas))
            elif cs.name == "istio_request_duration_milliseconds_bucket":
                route = cs.labels.get("route", cs.labels.get("destination_service", "all"))
                le = cs.labels.get("le", "+Inf")
                if le not in duration_buckets[route]:
                    duration_buckets[route][le] = deltas
                else:
                    # Sum across pods for same route + le
                    existing = duration_buckets[route][le]
                    duration_buckets[route][le] = [
                        (a or 0.0) + (b or 0.0) if (a is not None or b is not None) else None
                        for a, b in zip(existing, deltas)
                    ]

        # Select aggregate edge/service request series (excluding per-pod/per-route sub-series)
        dest_agg = [
            (cs, d)
            for cs, d in req_series
            if cs.labels.get("destination_service") == config.service
            and "pod" not in cs.labels
            and "route" not in cs.labels
        ]
        reporters_present = {cs.labels.get("reporter", "") for cs, _ in dest_agg}
        if "destination" in reporters_present:
            edge_series = [(cs, d) for cs, d in dest_agg if cs.labels.get("reporter") == "destination"]
        else:
            edge_series = list(dest_agg)

        # Include caller-side 5xx failures emitted by config.service to critical upstreams
        # when the edge destination aggregate does not already carry 503s.
        has_edge_503 = any(
            str(cs.labels.get("response_code", "")) == "503" for cs, _ in edge_series
        )
        if not has_edge_503:
            src_5xx = [
                (cs, d)
                for cs, d in req_series
                if cs.labels.get("source_workload") == config.service
                and cs.labels.get("reporter") == "source"
                and str(cs.labels.get("response_code", "")).startswith("5")
            ]
            edge_series.extend(src_5xx)

        if not edge_series:
            edge_series = req_series

        num_points = max((len(d) for _, d in edge_series), default=0)

        def _window_counts(window_minutes: int) -> Tuple[float, float, float, float]:
            """Returns (uv_total, uv_errors, raw_total, raw_errors) over trailing window."""
            pts = window_minutes * points_per_min
            raw_t = 0.0
            raw_e = 0.0
            uv_t = 0.0
            uv_e = 0.0
            for cs, deltas in edge_series:
                s = _window_sum(deltas, pts)
                code = str(cs.labels.get("response_code", "200"))
                flags = str(cs.labels.get("response_flags", "-"))
                is_err = code.startswith("5") or code == "429"
                is_canary = cs.labels.get("route", "") == "canary" or cs.labels.get("is_canary") == "true"
                is_shed = flags == "RL" or cs.labels.get("mesh_rejected") == "true"
                raw_t += s
                if is_err:
                    raw_e += s
                if not is_canary and not is_shed:
                    uv_t += s
                    if is_err:
                        uv_e += s
            return uv_t, uv_e, raw_t, raw_e

        # Evaluate 4-tier MWMB burn-rate ladder
        budget_fraction = config.error_budget_fraction
        ladder = config.burn_rate_ladder or DEFAULT_BURN_RATE_LADDER
        burn_rate_results: List[BurnRateResult] = []
        highest_firing_tier: Optional[int] = None

        for tier_cfg in ladder:
            long_min = tier_cfg.long_minutes or parse_duration_minutes(tier_cfg.long_window)
            short_min = tier_cfg.short_minutes or parse_duration_minutes(tier_cfg.short_window)
            l_tot, l_err, _, _ = _window_counts(long_min)
            s_tot, s_err, _, _ = _window_counts(short_min)

            l_er = (l_err / l_tot) if l_tot > 0 else 0.0
            s_er = (s_err / s_tot) if s_tot > 0 else 0.0
            l_br = l_er / budget_fraction if budget_fraction > 0 else 0.0
            s_br = s_er / budget_fraction if budget_fraction > 0 else 0.0

            available_minutes = num_points / max(1, points_per_min)
            window_eligible = available_minutes >= short_min
            low_traffic = s_tot < config.min_requests_for_page
            firing = (not low_traffic) and window_eligible and (l_br >= tier_cfg.factor) and (s_br >= tier_cfg.factor)
            if firing and (highest_firing_tier is None or tier_cfg.tier < highest_firing_tier):
                highest_firing_tier = tier_cfg.tier

            burn_rate_results.append(
                BurnRateResult(
                    tier=tier_cfg.tier,
                    long_window=tier_cfg.long_window,
                    short_window=tier_cfg.short_window,
                    threshold_factor=tier_cfg.factor,
                    long_burn_rate=round(l_br, 4),
                    short_burn_rate=round(s_br, 4),
                    long_error_rate=round(l_er, 6),
                    short_error_rate=round(s_er, 6),
                    firing=firing,
                    action=tier_cfg.action,
                    window_eligible=window_eligible,
                )
            )

        # Headline numbers over configured trailing headline window
        uv_t_5m, uv_e_5m, raw_t_5m, raw_e_5m = _window_counts(config.headline_window_minutes)
        uv_er_5m = (uv_e_5m / uv_t_5m) if uv_t_5m > 0 else 0.0
        raw_er_5m = (raw_e_5m / raw_t_5m) if raw_t_5m > 0 else 0.0
        br_5m = uv_er_5m / budget_fraction if budget_fraction > 0 else 0.0
        sli_5m = 1.0 - uv_er_5m

        # 72h budget consumed
        uv_t_72h, uv_e_72h, _, _ = _window_counts(max(1, num_points // points_per_min))
        uv_er_72h = (uv_e_72h / uv_t_72h) if uv_t_72h > 0 else 0.0
        br_72h = uv_er_72h / budget_fraction if budget_fraction > 0 else 0.0
        window_fraction_of_30d = (num_points / points_per_min) / (config.window_days * 24 * 60)
        consumed = min(1.0, prior_budget_consumed_fraction + br_72h * window_fraction_of_30d)
        remaining = max(0.0, 1.0 - consumed)

        # Per-route p99 latency SLI (configured trailing latency window)
        affected_routes: List[str] = []
        worst_p99: Optional[float] = None
        for route, buckets in sorted(duration_buckets.items()):
            counts_win = {
                le: _window_sum(deltas, config.latency_window_minutes * points_per_min)
                for le, deltas in buckets.items()
            }
            est = estimate_histogram_quantile(counts_win, config.latency_percentile)
            if est is not None:
                if worst_p99 is None or est > worst_p99:
                    worst_p99 = est
                if est > config.latency_objective_ms:
                    affected_routes.append(route)
        latency_breached = worst_p99 is not None and worst_p99 > config.latency_objective_ms

        # Per-merchant SLI (configured trailing merchant window)
        merchant_totals: Dict[str, float] = defaultdict(float)
        merchant_errors: Dict[str, float] = defaultdict(float)
        for cs, deltas in merchant_series:
            merchant = cs.labels.get("merchant", cs.labels.get("merchant_id", "unknown"))
            s = _window_sum(deltas, config.merchant_window_minutes * points_per_min)
            merchant_totals[merchant] += s
            code = str(cs.labels.get("response_code", cs.labels.get("outcome", "200")))
            if code.startswith("5") or code == "error":
                merchant_errors[merchant] += s

        merchant_breaches: List[Dict[str, Any]] = []
        for merchant, m_tot in sorted(merchant_totals.items()):
            m_err = merchant_errors.get(merchant, 0.0)
            if m_tot >= config.min_requests_for_page:
                m_er = m_err / m_tot
                if m_er > budget_fraction:
                    merchant_breaches.append(
                        {
                            "merchant": merchant,
                            "total": int(round(m_tot)),
                            "errors": int(round(m_err)),
                            "error_rate": round(m_er, 6),
                            "sli": round(1.0 - m_er, 6),
                        }
                    )

        return SloEvaluation(
            service=config.service,
            objective=config.objective,
            window_days=config.window_days,
            budgeting_method=config.budgeting_method,
            raw_total=int(round(raw_t_5m)),
            raw_errors=int(round(raw_e_5m)),
            raw_error_rate=round(raw_er_5m, 6),
            user_visible_total=int(round(uv_t_5m)),
            user_visible_errors=int(round(uv_e_5m)),
            user_visible_error_rate=round(uv_er_5m, 6),
            sli=round(sli_5m, 6),
            burn_rate=round(br_5m, 4),
            error_budget_total_fraction=round(budget_fraction, 6),
            error_budget_consumed_fraction=round(consumed, 6),
            error_budget_remaining_fraction=round(remaining, 6),
            burn_rate_tiers=burn_rate_results,
            paging=highest_firing_tier is not None,
            highest_firing_tier=highest_firing_tier,
            latency_p99_ms=round(worst_p99, 2) if worst_p99 is not None else None,
            latency_sli_breached=latency_breached,
            affected_routes=affected_routes,
            merchant_breaches=merchant_breaches,
            scrape_gaps_detected=total_gaps,
            counter_resets_detected=total_resets,
            low_traffic_guarded=uv_t_5m < config.min_requests_for_page,
            reading_mode="part2-counters",
        )


# ---------------------------------------------------------------------------
# OpenSLO & Prometheus Alerting Rule Exports (Pure Stdlib YAML Rendering)
# ---------------------------------------------------------------------------


def export_openslo(config: SloConfig) -> str:
    """Export SloConfig as a standard OpenSLO v1 YAML specification."""
    budget_method = "Occurrences" if config.budgeting_method == "occurrences" else "Timeslices"
    target_pct = f"{config.objective * 100:.3f}".rstrip("0").rstrip(".")
    return (
        "apiVersion: openslo/v1\n"
        "kind: SLO\n"
        "metadata:\n"
        f"  name: {config.service}-availability\n"
        f"  displayName: {config.service} Availability SLO ({target_pct}%)\n"
        "spec:\n"
        f"  service: {config.service}\n"
        f"  budgetingMethod: {budget_method}\n"
        "  timeWindow:\n"
        f"    - duration: {config.window_days}d\n"
        "      isRolling: true\n"
        "  objectives:\n"
        f"    - displayName: Availability >= {target_pct}%\n"
        f"      target: {config.objective}\n"
        "  indicator:\n"
        "    metadata:\n"
        f"      name: {config.service}-good-requests\n"
        "    spec:\n"
        "      ratioMetric:\n"
        "        good:\n"
        "          metricSource:\n"
        "            type: Prometheus\n"
        "            spec:\n"
        f"              query: sum(rate(istio_requests_total{{destination_service=\"{config.service}\",response_code!~\"5..\",response_flags!=\"RL\"}}[5m]))\n"
        "        total:\n"
        "          metricSource:\n"
        "            type: Prometheus\n"
        "            spec:\n"
        f"              query: sum(rate(istio_requests_total{{destination_service=\"{config.service}\",response_flags!=\"RL\"}}[5m]))\n"
    )


def export_prometheus_rules(config: SloConfig) -> str:
    """Export SloConfig MWMB burn-rate ladder as Prometheus alerting rules YAML."""
    ladder = config.burn_rate_ladder or DEFAULT_BURN_RATE_LADDER
    budget = config.error_budget_fraction
    lines = [
        "groups:",
        f"  - name: {config.service}-slo-burn-rate",
        "    rules:",
    ]
    for tier in ladder:
        threshold = round(tier.factor * budget, 8)
        svc = config.service
        lines.extend(
            [
                f"      - alert: {svc.replace('-', '_').title().replace('_', '')}BurnRateTier{tier.tier}",
                "        expr: |",
                "          (",
                f"            sum(rate(istio_requests_total{{destination_service=\"{svc}\",response_code=~\"5..\",response_flags!=\"RL\"}}[{tier.long_window}]))",
                f"            / sum(rate(istio_requests_total{{destination_service=\"{svc}\",response_flags!=\"RL\"}}[{tier.long_window}]))",
                f"          ) > {threshold}",
                "          and",
                "          (",
                f"            sum(rate(istio_requests_total{{destination_service=\"{svc}\",response_code=~\"5..\",response_flags!=\"RL\"}}[{tier.short_window}]))",
                f"            / sum(rate(istio_requests_total{{destination_service=\"{svc}\",response_flags!=\"RL\"}}[{tier.short_window}]))",
                f"          ) > {threshold}",
                "        labels:",
                f"          service: {svc}",
                f"          tier: \"{tier.tier}\"",
                f"          action: {tier.action}",
                "        annotations:",
                f"          summary: \"{svc} burn rate tier {tier.tier} ({tier.factor}x over {tier.long_window}/{tier.short_window})\"",
            ]
        )
    return "\n".join(lines) + "\n"
