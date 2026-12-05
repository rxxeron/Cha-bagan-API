"""Root-Cause Attribution Engine for CHA-BAGAN OPS AI.

Pure Python stdlib ONLY (Section 19).
Implements:
- `response_flags x reporter` classifier (UO, UH, UT, UC, RL, upstream 5xx)
- 4-source change correlation (git, gitops, k8s_audit, feature_flag)
- Mechanism-based candidate ranking (not just recency)
- Ruled-out alternatives & discriminator naming
- Evidence-link validation
- Blind-spot abstention (NEEDS_REVIEW) when telemetry/history is missing
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.core.models import (
    Attribution,
    AttributionCandidate,
    ChangeRecord,
    CounterSeries,
    EvidenceRef,
    LogLine,
    MetricSeries,
    SloEvaluation,
    TraceSpan,
)


ALL_CHANGE_SOURCES: Tuple[str, ...] = ("git", "gitops", "k8s_audit", "feature_flag")


@dataclass(frozen=True)
class SignalClassification:
    """Result of classifying proxy response_flags x reporter signals."""

    mechanism: str
    # e.g., "mesh_connection_pool_overflow", "mesh_http2_active_overflow",
    # "mesh_no_healthy_upstream", "mesh_upstream_timeout", "mesh_upstream_reset",
    # "mesh_rate_limit", "upstream_application_5xx", "canary_failure",
    # "single_pod_crash", "latency_degradation", "insufficient_evidence"
    primary_flag: str
    reporter_pattern: str
    discriminator: str
    target_service: Optional[str] = None
    target_pod: Optional[str] = None
    waypoint: Optional[str] = None
    distinguishing_metrics: Tuple[str, ...] = ()
    missing_stats: Tuple[str, ...] = ()
    confidence: float = 0.0



def _is_app_deploy(ch: ChangeRecord) -> bool:
    """A change that ships a new application version rather than mesh configuration."""
    if ch.source not in ("git", "gitops"):
        return False
    raw_image = str(ch.raw.get("image", "")) if isinstance(ch.raw, dict) else ""
    return bool(
        raw_image
        or "image" in ch.field.lower()
        or "deploy" in ch.message.lower()
        or "app" in ch.repository.lower()
    )


def _describe_change(ch: ChangeRecord) -> str:
    """Human-readable label for a change event; never leaves an empty description."""
    ident = ch.commit_sha or ch.id
    raw = ch.raw if isinstance(ch.raw, dict) else {}
    detail = ch.message.strip()
    if not detail and raw.get("image"):
        detail = f"image {raw['image']}"
    if not detail and (raw.get("app") or ch.event):
        detail = " ".join(x for x in (str(raw.get("controller", ch.controller) or ""), "app", str(raw.get("app", "") or ""), ch.event or str(raw.get("event", ""))) if x).strip()
    if not detail and ch.field:
        detail = f"{ch.object_name or ch.path} {ch.field}".strip()
    if not detail and ch.flag_key:
        detail = f"flag {ch.flag_key}"
    return f"{ident} ({detail[:60]})" if detail else ident

def _parse_log_json(line: LogLine) -> Dict[str, Any]:
    try:
        parsed = json.loads(line.message)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    return {"msg": line.message}


class ResponseFlagClassifier:
    """Classifies failure mechanism from response_flags x reporter across logs, counters, metrics, and spans."""

    def classify(
        self,
        metrics: Sequence[MetricSeries],
        counters: Sequence[CounterSeries],
        logs: Sequence[LogLine],
        spans: Sequence[TraceSpan],
        slo_eval: Optional[SloEvaluation] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> SignalClassification:
        ctx = context or {}
        flag_reporter_counts: Counter[Tuple[str, str]] = Counter()
        upstream_targets: Counter[str] = Counter()
        crashed_pods: Counter[str] = Counter()
        dest_5xx: Counter[str] = Counter()  # server-side 5xx per destination, over the window
        overflow_logs = 0
        controller_contention_logs = 0
        timeout_logs = 0
        reset_logs = 0
        app_5xx_logs = 0
        waypoint_name: Optional[str] = None

        # 1. Inspect logs
        for line in logs:
            payload = _parse_log_json(line)
            msg = str(payload.get("msg", "")).lower()
            reason = str(payload.get("reason", "")).lower()
            combined_text = f"{msg} {reason}"
            flag = line.response_flags or str(payload.get("response_flags", "")) or ""
            reporter = line.reporter or str(payload.get("reporter", "")) or "source"
            upstream = str(
                payload.get("upstream")
                or payload.get("upstream_service")
                or line.upstream_cluster
                or ""
            )
            if upstream:
                # Extract service name from Envoy cluster string (outbound|<port>||<service>.<ns>.svc.cluster.local)
                m = re.search(r"\|\|([a-z0-9\-]+)", upstream)
                upstream_targets[m.group(1) if m else upstream] += 1
            obj_ref = str(payload.get("object", "") or payload.get("target", "") or line.message)
            m_dr = re.search(r"destinationrule/([a-z0-9\-]+)", obj_ref, re.I)
            if m_dr:
                upstream_targets[m_dr.group(1).lower()] += 5

            pod_name = str(payload.get("pod", "")).strip()
            if pod_name and any(
                kw in combined_text
                for kw in ("crashloopbackoff", "oomkilled", "oom", "crash", "back-off", "restarting failed container", "evicted")
            ):
                crashed_pods[pod_name] += 10
                reset_logs += 1
                flag_reporter_counts[("UC", reporter)] += 1
                continue

            if any(
                kw in combined_text
                for kw in ("self-heal", "live state differs", "out-of-band", "maxconnections", "http1maxpendingrequests")
            ):
                controller_contention_logs += 1

            if "overflow" in combined_text or flag == "UO":
                overflow_logs += 1
                flag_reporter_counts[("UO", reporter)] += 1
            elif "no healthy upstream" in combined_text or flag == "UH":
                flag_reporter_counts[("UH", reporter)] += 1
            elif "timeout" in combined_text or "deadline" in combined_text or flag == "UT":
                timeout_logs += 1
                flag_reporter_counts[("UT", reporter)] += 1
            elif "reset" in combined_text or "oom" in combined_text or "crash" in combined_text or flag == "UC":
                reset_logs += 1
                flag_reporter_counts[("UC", reporter)] += 1
                if pod_name:
                    crashed_pods[pod_name] += 1
            elif flag == "RL" or "rate limit" in combined_text or "local_rate_limit" in combined_text:
                flag_reporter_counts[("RL", reporter)] += 1
            elif payload.get("code") in (500, 502, 503, 504) or "db pool" in combined_text or "database" in combined_text:
                app_5xx_logs += 1
                flag_reporter_counts[("5xx", reporter)] += 1

        # 2. Inspect 72h counters for response_flags x reporter
        envoy_metrics_present: Set[str] = set()
        envoy_metric_nonzero: Dict[str, float] = {}
        for cs in counters:
            if cs.name.startswith("envoy_cluster_"):
                envoy_metrics_present.add(cs.name)
                vals = [v for v in cs.values if v is not None]
                if vals:
                    delta = (vals[-1] - vals[0]) if cs.series_type == "counter" else max(vals)
                    if delta > 0:
                        envoy_metric_nonzero[cs.name] = max(envoy_metric_nonzero.get(cs.name, 0.0), float(delta))
                        # Envoy cluster stats name their upstream in the cluster label
                        # ("outbound|port||<svc>.<ns>..."); weigh it like the Part I metric path does.
                        cluster = cs.labels.get("cluster", "")
                        if cluster and "overflow" in cs.name:
                            m = re.search(r"\|\|([a-z0-9\-]+)", cluster)
                            if m:
                                upstream_targets[m.group(1)] += 10
            if cs.name == "istio_requests_total":
                code = str(cs.labels.get("response_code", "200"))
                if code.startswith("5") or code == "429":
                    flags = str(cs.labels.get("response_flags", "-"))
                    reporter = str(cs.labels.get("reporter", "destination"))
                    vals = [v for v in cs.values if v is not None]
                    if len(vals) >= 2 and (vals[-1] - vals[0]) > 0:
                        flag_key = flags if flags not in ("", "-") else "5xx"
                        flag_reporter_counts[(flag_key, reporter)] += int(vals[-1] - vals[0])
                        dest = cs.labels.get("destination_service", "")
                        if dest:
                            upstream_targets[dest] += 1
                        if dest and reporter == "destination" and flag_key == "5xx":
                            dest_5xx[dest] += int(vals[-1] - vals[0])
                        if reporter == "waypoint":
                            waypoint_name = cs.labels.get("waypoint", f"{dest}-waypoint" if dest else "waypoint")

        # 3. Inspect Part I MetricSeries
        for ms in metrics:
            if ms.value > 0:
                if "overflow" in ms.name or "outlier" in ms.name or "retry" in ms.name:
                    envoy_metric_nonzero[ms.name] = max(envoy_metric_nonzero.get(ms.name, 0.0), float(ms.value))
                svc = ms.labels.get("upstream") or ms.labels.get("destination_service") or ms.labels.get("cluster")
                if svc and ms.value > 0 and "overflow" in ms.name:
                    m = re.search(r"\|\|([a-z0-9\-]+)", svc)
                    clean_svc = m.group(1) if m else svc.split(".")[0]
                    upstream_targets[clean_svc] += 10

        # 4. Check proxy_stats_matcher for missing Envoy stats (variant: stats-missing)
        missing_stats: List[str] = []
        matcher = ctx.get("proxy_stats_matcher", {})
        inclusion = matcher.get("inclusionRegexps", []) if isinstance(matcher, dict) else []
        if inclusion:
            joined = " ".join(inclusion)
            if "pending" not in joined and "rq_pending" not in joined:
                missing_stats.append("envoy_cluster_upstream_rq_pending_overflow (excluded by proxyStatsMatcher)")
            if "active" not in joined and "rq_active" not in joined and ctx.get("protocol") == "HTTP/2":
                missing_stats.append("envoy_cluster_upstream_rq_active_overflow (excluded by proxyStatsMatcher)")

        # 5. Check context pods for single-pod crash (Scenario E)
        pods_ctx = ctx.get("pods", [])
        if isinstance(pods_ctx, list):
            for pod in pods_ctx:
                if isinstance(pod, dict) and (
                    pod.get("restarts", 0) > 0
                    or str(pod.get("status", "")).lower() in ("crashloopbackoff", "oomkilled", "failed", "error")
                ):
                    crashed_pods[str(pod.get("name", "unknown-pod"))] += 10

        # 6. Check canary route dominance (Scenario B)
        if slo_eval and slo_eval.exclusions:
            for ex in slo_eval.exclusions:
                if ex.rule_id == "canary-route" and ex.removed_errors > 0 and not slo_eval.paging:
                    if ex.removed_errors >= slo_eval.user_visible_errors * 2:
                        return SignalClassification(
                            mechanism="canary_failure",
                            primary_flag="canary",
                            reporter_pattern="edge_canary_route",
                            discriminator=(
                                f"Canary route accounts for {ex.removed_errors} errors while stable "
                                f"user-visible error rate is {slo_eval.user_visible_error_rate:.4%}"
                            ),
                            target_service=slo_eval.service,
                            confidence=0.92,
                        )

        # 6b. A failing canary seen on live traffic: the canary destination itself returns the 5xx
        # (no proxy flag), and its errors account for a large share of what the service returns.
        canary_dests = [d for d in dest_5xx if "canary" in d.lower()]
        if canary_dests:
            top_canary = max(canary_dests, key=lambda d: dest_5xx[d])
            canary_errors = dest_5xx[top_canary]
            service_errors = dest_5xx.get(slo_eval.service, 0) if slo_eval else 0
            proxy_flagged = sum(v for (f, _), v in flag_reporter_counts.items() if f in ("UO", "UH", "UT", "UC"))
            if canary_errors > 0 and canary_errors >= 0.5 * max(1, service_errors) and canary_errors > proxy_flagged:
                return SignalClassification(
                    mechanism="canary_failure",
                    primary_flag="canary",
                    reporter_pattern="destination 5xx on the canary only",
                    discriminator=(
                        f"{top_canary} returned {canary_errors} server errors in the window, "
                        f"{canary_errors / max(1, service_errors):.0%} of the {service_errors} errors "
                        f"{slo_eval.service if slo_eval else 'the service'} returned; stable destinations are healthy "
                        "and no proxy overflow/ejection flags explain them"
                    ),
                    target_service=top_canary,
                    confidence=0.9,
                )

        # 7. Check mesh-local rate limit shedding (Scenario C)
        if slo_eval and slo_eval.exclusions:
            for ex in slo_eval.exclusions:
                if ex.rule_id == "mesh-local-rate-limit" and ex.removed_total > 0 and not slo_eval.paging:
                    return SignalClassification(
                        mechanism="mesh_rate_limit",
                        primary_flag="RL",
                        reporter_pattern="source/destination RL",
                        discriminator=(
                            f"Mesh local rate limit shed {ex.removed_total} requests "
                            f"(shed_rate={slo_eval.shed_rate:.2%}); user-visible error rate "
                            f"is {slo_eval.user_visible_error_rate:.4%}"
                        ),
                        target_service=slo_eval.service,
                        confidence=0.90,
                    )

        # 8. Check single pod crash with tiny error rate (Scenario E)
        if crashed_pods and (not slo_eval or not slo_eval.paging):
            top_pod = crashed_pods.most_common(1)[0][0]
            rate_note = (
                f"with negligible aggregate error rate ({slo_eval.user_visible_error_rate:.4%})"
                if slo_eval is not None
                else "without an aggregate SLO evaluation"
            )
            return SignalClassification(
                mechanism="single_pod_crash",
                primary_flag="UC",
                reporter_pattern="single_replica",
                discriminator=(
                    f"Single replica {top_pod} crashed/restarted {rate_note}; "
                    "healthy replicas unaffected"
                ),
                target_pod=top_pod,
                target_service=upstream_targets.most_common(1)[0][0] if upstream_targets else None,
                confidence=0.91,
            )

        # 9. Classify UO vs UH vs UT vs UC vs upstream 5xx
        uo_source = flag_reporter_counts.get(("UO", "source"), 0) + flag_reporter_counts.get(("UO", "waypoint"), 0)
        uo_dest = flag_reporter_counts.get(("UO", "destination"), 0)
        uh_count = sum(v for (f, _), v in flag_reporter_counts.items() if f == "UH")
        ut_count = sum(v for (f, _), v in flag_reporter_counts.items() if f == "UT")
        uc_count = sum(v for (f, _), v in flag_reporter_counts.items() if f == "UC")
        app_source = flag_reporter_counts.get(("5xx", "source"), 0)
        app_dest = flag_reporter_counts.get(("5xx", "destination"), 0)

        top_target = upstream_targets.most_common(1)[0][0] if upstream_targets else None

        # HTTP/2 active request overflow (variant: http2)
        if (
            ctx.get("protocol") == "HTTP/2"
            or "envoy_cluster_upstream_rq_active_overflow" in envoy_metric_nonzero
        ) and (uo_source > 0 or overflow_logs > 0 or "envoy_cluster_upstream_rq_active_overflow" in envoy_metric_nonzero):
            return SignalClassification(
                mechanism="mesh_http2_active_overflow",
                primary_flag="UO",
                reporter_pattern="source/waypoint UO without destination 503",
                discriminator=(
                    "HTTP/2 active request overflow (envoy_cluster_upstream_rq_active_overflow) "
                    "with UO at caller proxy; tcp.maxConnections is not the binding limit"
                ),
                target_service=top_target,
                waypoint=waypoint_name,
                distinguishing_metrics=("envoy_cluster_upstream_rq_active_overflow",),
                missing_stats=tuple(missing_stats),
                confidence=0.93,
            )

        # Standard connection pool / pending queue overflow (UO at source/waypoint, not destination)
        has_overflow_metric = any(
            k in envoy_metric_nonzero
            for k in (
                "upstream_cx_overflow",
                "upstream_rq_pending_overflow",
                "envoy_cluster_upstream_cx_overflow",
                "envoy_cluster_upstream_rq_pending_overflow",
            )
        )
        if (uo_source > 0 and uo_dest == 0) or has_overflow_metric or overflow_logs > 0 or controller_contention_logs > 0:
            dist_metrics = tuple(
                m
                for m in (
                    "upstream_cx_overflow",
                    "upstream_rq_pending_overflow",
                    "envoy_cluster_upstream_cx_overflow",
                    "envoy_cluster_upstream_rq_pending_overflow",
                )
                if m in envoy_metric_nonzero
            )
            reporter_label = "waypoint" if (waypoint_name or ctx.get("mesh_mode") == "ambient") else "source"
            disc = (
                f"503 UO observed at reporter={reporter_label} (not at reporter=destination) "
                f"with Envoy overflow counter(s) {', '.join(dist_metrics) or 'in proxy logs'}"
            )
            if controller_contention_logs > 0:
                disc += "; self-healing GitOps controller contention detected on DestinationRule pool config"
            return SignalClassification(
                mechanism="mesh_connection_pool_overflow",
                primary_flag="UO",
                reporter_pattern=f"UO at reporter={reporter_label}, absent at reporter=destination",
                discriminator=disc,
                target_service=top_target,
                waypoint=waypoint_name,
                distinguishing_metrics=dist_metrics,
                missing_stats=tuple(missing_stats),
                confidence=0.94,
            )

        # No healthy upstream (full outlier ejection with 503 UH) vs partial outlier ejection
        if uh_count > 0:
            return SignalClassification(
                mechanism="mesh_no_healthy_upstream",
                primary_flag="UH",
                reporter_pattern="UH at reporter=source",
                discriminator="503 UH (no healthy upstream) with outlier detection host ejections active",
                target_service=top_target,
                distinguishing_metrics=("envoy_cluster_outlier_detection_ejections_active",),
                missing_stats=tuple(missing_stats),
                confidence=0.89,
            )
        if "envoy_cluster_outlier_detection_ejections_active" in envoy_metric_nonzero:
            return SignalClassification(
                mechanism="mesh_partial_outlier_ejection",
                primary_flag="-",
                reporter_pattern="partial host ejection (no 503 UH; remaining replicas absorb load)",
                discriminator=(
                    "Outlier detection ejected a subset of upstream hosts without triggering 503 UH; "
                    "remaining healthy endpoints experience elevated latency"
                ),
                target_service=top_target,
                distinguishing_metrics=("envoy_cluster_outlier_detection_ejections_active",),
                missing_stats=tuple(missing_stats),
                confidence=0.87,
            )

        # Genuine upstream / application 5xx at BOTH reporters (Scenarios K & L)
        if (
            (app_source > 0 and app_dest > 0)
            or app_5xx_logs > 0
            or (app_dest > 0 and uo_source == 0 and slo_eval is not None and slo_eval.paging)
        ):
            return SignalClassification(
                mechanism="upstream_application_5xx",
                primary_flag="-",
                reporter_pattern="5xx at BOTH reporter=source and reporter=destination (flags='-')",
                discriminator=(
                    "Genuine 503/5xx with response_flags='-' observed at BOTH reporter=source and "
                    "reporter=destination; mesh circuit breaker/pool config is exonerated"
                ),
                target_service=top_target,
                missing_stats=tuple(missing_stats),
                confidence=0.88,
            )

        # Latency-only degradation (Scenario N)
        if slo_eval and slo_eval.latency_sli_breached and not slo_eval.paging:
            return SignalClassification(
                mechanism="latency_degradation",
                primary_flag="UT" if ut_count > 0 else "-",
                reporter_pattern="latency_sli_only",
                discriminator=(
                    f"p99 latency ({slo_eval.latency_p99_ms}ms) breached objective while availability "
                    f"SLI remained healthy; impact isolated to routes {slo_eval.affected_routes}"
                ),
                target_service=top_target,
                missing_stats=tuple(missing_stats),
                confidence=0.85,
            )

        if ut_count > 0:
            return SignalClassification(
                mechanism="mesh_upstream_timeout",
                primary_flag="UT",
                reporter_pattern="UT at reporter=source",
                discriminator="504 UT upstream request timeout",
                target_service=top_target,
                missing_stats=tuple(missing_stats),
                confidence=0.80,
            )

        if uc_count > 0:
            return SignalClassification(
                mechanism="mesh_upstream_reset",
                primary_flag="UC",
                reporter_pattern="UC at reporter=source",
                discriminator="503 UC upstream connection reset before response",
                target_service=top_target,
                missing_stats=tuple(missing_stats),
                confidence=0.78,
            )

        return SignalClassification(
            mechanism="insufficient_evidence",
            primary_flag="",
            reporter_pattern="none",
            discriminator="No conclusive proxy flag, metric overflow, or trace error signature found",
            target_service=top_target,
            missing_stats=tuple(missing_stats),
            confidence=0.0,
        )


# ---------------------------------------------------------------------------
# 4-Source Change Correlation & Mechanism-Based Ranking
# ---------------------------------------------------------------------------


class AttributionEngine:
    """Correlates telemetry signals with 4-source change events by mechanism."""

    def __init__(self, classifier: Optional[ResponseFlagClassifier] = None) -> None:
        self._classifier = classifier or ResponseFlagClassifier()

    def attribute(
        self,
        service: str,
        metrics: Sequence[MetricSeries],
        counters: Sequence[CounterSeries],
        logs: Sequence[LogLine],
        spans: Sequence[TraceSpan],
        changes: Sequence[ChangeRecord],
        slo_eval: Optional[SloEvaluation] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> Attribution:
        classification = self._classifier.classify(
            metrics=metrics,
            counters=counters,
            logs=logs,
            spans=spans,
            slo_eval=slo_eval,
            context=context,
        )

        # Always list all 4 sources searched (Scenario K)
        sources_searched = list(ALL_CHANGE_SOURCES)

        # Collect concrete evidence references
        evidence_refs = self._collect_evidence(
            metrics=metrics,
            logs=logs,
            spans=spans,
            classification=classification,
        )

        # Detect blind spots (Scenario P)
        missing_evidence = list(classification.missing_stats)
        if not spans:
            missing_evidence.append("distributed trace spans (sampled out or unavailable)")
        if not logs:
            missing_evidence.append("proxy/application logs (empty or unavailable)")
        if not metrics and not counters:
            missing_evidence.append("metric series / cumulative counters")
        if not changes and classification.mechanism not in (
            "canary_failure",
            "mesh_rate_limit",
            "single_pod_crash",
            "upstream_application_5xx",
            "latency_degradation",
        ):
            missing_evidence.append("change history (git/gitops/k8s_audit/feature_flag empty or rewritten)")
        if slo_eval and slo_eval.scrape_gaps_detected > 0 and not spans:
            missing_evidence.append(
                f"scrape gap ({slo_eval.scrape_gaps_detected} gap(s)) covering the failure window"
            )

        # Abstain on blind spots (Scenario P: no traces AND no logs, or insufficient evidence)
        blind_spot = (not spans and not logs) and classification.mechanism not in (
            "canary_failure",
            "mesh_rate_limit",
            "latency_degradation",
        )
        if classification.mechanism == "insufficient_evidence" or blind_spot or (
            not spans and not changes and not metrics
        ):
            return Attribution(
                object_kind="Unknown",
                object_name=service,
                mechanism="insufficient_evidence",
                discriminator=classification.discriminator,
                confidence=0.0,
                evidence=evidence_refs,
                sources_searched=sources_searched,
                missing_evidence=missing_evidence or ["corroborating telemetry and change evidence"],
                abstained=True,
                abstention_reason=(
                    "Insufficient evidence to attribute root cause; missing: "
                    + "; ".join(missing_evidence or ["telemetry/change records"])
                ),
            )

        # Non-change structural attributions (Canary B, Mesh Shed C, Single Pod E, Latency N, Upstream App L)
        if classification.mechanism == "canary_failure":
            # A canary promoted through Git: the latest commit that raised a route weight is the cause.
            promotions = []
            for ch in changes:
                if ch.object_kind != "VirtualService" or not ch.field.endswith("weight"):
                    continue
                try:
                    raised = float(ch.current_value) > float(ch.previous_value or 0)
                except ValueError:
                    continue
                if raised:
                    promotions.append(ch)
            if promotions:
                cause = max(promotions, key=lambda c: c.timestamp)
                same_commit = [c for c in changes if c.commit_sha and c.commit_sha == cause.commit_sha
                               and (c.object_kind, c.object_name) == (cause.object_kind, cause.object_name)]
                change_ev = EvidenceRef(
                    id=cause.id or cause.commit_sha,
                    kind="change",
                    summary=f"[{cause.source}] {cause.object_kind}/{cause.object_name}: "
                    + ", ".join(f"{c.field} {c.previous_value or '(none)'}->{c.current_value}" for c in same_commit),
                    source=cause.source,
                    timestamp=cause.timestamp,
                )
                return Attribution(
                    object_kind=cause.object_kind,
                    object_name=cause.object_name,
                    field=cause.field,
                    previous_value=cause.previous_value,
                    current_value=cause.current_value,
                    change_event=cause.commit_sha or cause.id,
                    mechanism=classification.mechanism,
                    discriminator=f"{classification.discriminator}; commit {cause.commit_sha} raised the canary share "
                    f"{cause.previous_value}% -> {cause.current_value}%",
                    confidence=classification.confidence,
                    evidence=list(evidence_refs) + [change_ev],
                    candidates=[
                        AttributionCandidate(
                            rank=i,
                            object_kind=c.object_kind,
                            object_name=c.object_name,
                            field=c.field,
                            previous_value=c.previous_value,
                            current_value=c.current_value,
                            change_event_id=c.commit_sha or c.id,
                            mechanism=classification.mechanism,
                            discriminator=f"changed in the same commit {c.commit_sha}",
                            confidence=classification.confidence,
                            evidence=[change_ev],
                        )
                        for i, c in enumerate(same_commit, start=1)
                    ],
                    ruled_out=[
                        "stable destination: no server errors in the window",
                        "connection pool / outlier ejection: no UO/UH proxy flags explain the errors",
                    ],
                    sources_searched=sources_searched,
                    missing_evidence=missing_evidence,
                )
            return Attribution(
                object_kind="CanaryRoute",
                object_name=f"{service}-canary",
                mechanism=classification.mechanism,
                discriminator=classification.discriminator,
                confidence=classification.confidence,
                evidence=evidence_refs,
                ruled_out=[
                    f"{service} stable route: user-visible error rate within SLO after canary exclusion",
                ],
                sources_searched=sources_searched,
                missing_evidence=missing_evidence,
            )

        if classification.mechanism == "single_pod_crash":
            pod_name = classification.target_pod or f"{service}-pod"
            return Attribution(
                object_kind="Pod",
                object_name=pod_name,
                mechanism=classification.mechanism,
                discriminator=classification.discriminator,
                confidence=classification.confidence,
                evidence=evidence_refs,
                ruled_out=[
                    f"{service} service-wide outage: error rate {slo_eval.user_visible_error_rate:.4%} does not burn budget"
                    if slo_eval
                    else f"{service} service-wide outage ruled out",
                ],
                sources_searched=sources_searched,
                missing_evidence=missing_evidence,
            )

        if classification.mechanism == "upstream_application_5xx":
            target = classification.target_service or service
            target_stem = target.split("-")[0].lower()
            non_mesh_matches: List[Tuple[float, ChangeRecord, str]] = []
            for ch in changes:
                if ch.source == "feature_flag":
                    flag_name = (ch.flag_key or ch.object_name or "").lower()
                    if target_stem and target_stem in flag_name:
                        non_mesh_matches.append(
                            (0.90, ch, f"Feature flag {ch.flag_key or ch.object_name} flipped {ch.previous_value}->{ch.current_value}")
                        )
                elif ch.source == "k8s_audit" and ch.verb in ("patch", "update", "create", "edit"):
                    res_name = (ch.resource or ch.object_name or "").lower()
                    if target_stem and target_stem in res_name:
                        non_mesh_matches.append(
                            (0.88, ch, f"Kubernetes audit {ch.verb} on {ch.resource or ch.object_name} (no Git commit)")
                        )
            if non_mesh_matches:
                non_mesh_matches.sort(key=lambda item: (-item[0], item[1].timestamp))
                best_score, best_ch, best_reason = non_mesh_matches[0]
                ch_ev = list(evidence_refs) + [
                    EvidenceRef(
                        id=best_ch.id or best_ch.commit_sha,
                        kind="change",
                        summary=f"[{best_ch.source}] {best_ch.object_kind or best_ch.source}/{best_ch.object_name or best_ch.resource or best_ch.flag_key}: {best_reason}",
                        source=best_ch.source,
                        timestamp=best_ch.timestamp,
                    )
                ]
                return Attribution(
                    object_kind=best_ch.object_kind or ("FeatureFlag" if best_ch.source == "feature_flag" else "ConfigMap"),
                    object_name=best_ch.flag_key or best_ch.resource or best_ch.object_name or target,
                    field=best_ch.field or best_ch.verb,
                    previous_value=best_ch.previous_value,
                    current_value=best_ch.current_value,
                    change_event=best_ch.id or best_ch.commit_sha,
                    mechanism="non_mesh_config_change",
                    discriminator=f"{classification.discriminator}; {best_reason}",
                    confidence=best_score,
                    evidence=ch_ev,
                    ruled_out=[
                        "Mesh DestinationRule/connectionPool config: exonerated (infra/mesh unchanged; 503s carry response_flags='-' at both reporters)",
                    ],
                    sources_searched=sources_searched,
                    missing_evidence=missing_evidence,
                )
            return Attribution(
                object_kind="UpstreamDependency",
                object_name=target,
                mechanism=classification.mechanism,
                discriminator=classification.discriminator,
                confidence=classification.confidence,
                evidence=evidence_refs,
                ruled_out=[
                    "Mesh DestinationRule/connectionPool config: exonerated because 503s carry response_flags='-' at BOTH source and destination reporters",
                ],
                sources_searched=sources_searched,
                missing_evidence=missing_evidence,
            )

        # Score and rank change candidates by mechanism match (NOT just recency!)
        scored: List[Tuple[float, ChangeRecord, str]] = []
        ruled_out: List[str] = []

        for ch in changes:
            score, reason = self._score_change_by_mechanism(ch, classification, service)
            if score > 0.0:
                scored.append((score, ch, reason))
            else:
                if reason:
                    ruled_out.append(reason)

        scored.sort(key=lambda item: (-item[0], item[1].timestamp))

        # If mechanism is mesh overflow/timeout/etc. and we have scored changes, pick top candidate
        if scored:
            candidates: List[AttributionCandidate] = []
            for rank, (score, ch, reason) in enumerate(scored[:5], start=1):
                ch_ev = list(evidence_refs) + [
                    EvidenceRef(
                        id=ch.id or ch.commit_sha,
                        kind="change",
                        summary=f"[{ch.source}] {ch.object_kind}/{ch.object_name} {ch.field}: {ch.previous_value}->{ch.current_value}",
                        source=ch.source,
                        timestamp=ch.timestamp,
                    )
                ]
                candidates.append(
                    AttributionCandidate(
                        rank=rank,
                        object_kind=ch.object_kind or ch.source,
                        object_name=ch.object_name or ch.resource or ch.flag_key or ch.path or service,
                        field=ch.field,
                        previous_value=ch.previous_value,
                        current_value=ch.current_value,
                        change_event_id=ch.commit_sha or ch.id,
                        mechanism=classification.mechanism,
                        discriminator=f"{classification.discriminator}; {reason}",
                        confidence=round(min(0.98, score), 2),
                        evidence=ch_ev,
                    )
                )

            top = candidates[0]
            # Explicitly rule out lower-ranked or older revisions on the same object
            for c in candidates[1:]:
                if (c.object_kind, c.object_name, c.change_event_id) == (
                    top.object_kind,
                    top.object_name,
                    top.change_event_id,
                ):
                    if c.field and c.field != top.field:
                        ruled_out.append(
                            f"Co-occurring field {c.field} ({c.previous_value}->{c.current_value}) in the same change "
                            f"{c.change_event_id}: secondary to primary binding field {top.field}"
                        )
                    continue
                ruled_out.append(
                    f"Lower-ranked candidate {c.object_kind}/{c.object_name} ({c.change_event_id}): "
                    f"ranked below {top.object_kind}/{top.object_name} ({top.change_event_id}) on mechanism "
                    f"evidence; the ranking score is a heuristic order, not a probability"
                )

            return Attribution(
                object_kind=top.object_kind,
                object_name=top.object_name,
                field=top.field,
                previous_value=top.previous_value,
                current_value=top.current_value,
                change_event=top.change_event_id,
                mechanism=classification.mechanism,
                discriminator=classification.discriminator,
                confidence=top.confidence,
                evidence=top.evidence,
                candidates=candidates,
                ruled_out=ruled_out[:8],
                sources_searched=sources_searched,
                missing_evidence=missing_evidence,
            )

        # No matching change record found, but we have a clear signal (e.g. latency_degradation or mesh_rate_limit)
        if classification.mechanism in ("latency_degradation", "mesh_rate_limit", "mesh_no_healthy_upstream"):
            return Attribution(
                object_kind="Service",
                object_name=classification.target_service or service,
                mechanism=classification.mechanism,
                discriminator=classification.discriminator,
                confidence=classification.confidence,
                evidence=evidence_refs,
                ruled_out=ruled_out[:6],
                sources_searched=sources_searched,
                missing_evidence=missing_evidence,
            )

        # Otherwise abstain — never fabricate a cause from an unsupported change!
        return Attribution(
            object_kind="Unknown",
            object_name=classification.target_service or service,
            mechanism=classification.mechanism,
            discriminator=classification.discriminator,
            confidence=0.2,
            evidence=evidence_refs,
            ruled_out=ruled_out[:6],
            sources_searched=sources_searched,
            missing_evidence=missing_evidence + ["no change event matching the observed failure mechanism"],
            abstained=True,
            abstention_reason="Observed telemetry anomaly has no corroborating change event matching the mechanism",
        )

    def _score_change_by_mechanism(
        self,
        ch: ChangeRecord,
        cls: SignalClassification,
        service: str,
    ) -> Tuple[float, str]:
        """Score a change record purely by causal mechanism alignment (not recency)."""
        field_lower = ch.field.lower()
        obj_lower = (ch.object_name or ch.resource or ch.path or "").lower()
        target_lower = (cls.target_service or "").lower()

        # Check if numeric value was lowered (e.g. 200 -> 20)
        eff_prev = ch.previous_value or str(ch.raw.get("previous", ""))
        eff_curr = ch.current_value or str(ch.raw.get("value", ""))
        lowered = False
        try:
            if eff_prev and eff_curr:
                lowered = float(eff_curr) < float(eff_prev)
        except ValueError:
            pass

        # Mechanism 1: HTTP/2 active request overflow
        if cls.mechanism == "mesh_http2_active_overflow":
            if "http2maxrequests" in field_lower:
                return (0.95 if lowered else 0.80, "http2MaxRequests directly controls upstream_rq_active_overflow")
            if "maxconnections" in field_lower:
                return (0.0, f"Ruled out {ch.field} ({ch.commit_sha or ch.id}): TCP maxConnections is not binding for HTTP/2 active request overflow")

        # Mechanism 2: Connection pool / pending queue overflow (UO)
        if cls.mechanism == "mesh_connection_pool_overflow":
            pool_fields = ("maxconnections", "http1maxpendingrequests", "http2maxrequests", "connectionpool")
            if any(pf in field_lower for pf in pool_fields):
                if target_lower and obj_lower and target_lower not in obj_lower and service.lower() not in obj_lower:
                    return (
                        0.0,
                        f"Ruled out pool change on unrelated service {ch.object_name or ch.path} ({ch.commit_sha or ch.id}): "
                        f"failing upstream is {cls.target_service}",
                    )
                broken_zero = str(eff_prev).strip() == "0" or str(eff_curr).strip() == "0"
                if lowered or broken_zero:
                    score = 0.90
                    if target_lower and target_lower in obj_lower:
                        score += 0.06
                    if ch.source == "k8s_audit" and ch.verb in ("patch", "update", "edit"):
                        score += 0.02
                    desc = (
                        f"Broken zero pool value in {ch.field} (previous={eff_prev}, current={eff_curr})"
                        if broken_zero and not lowered
                        else f"Pool limit {ch.field} lowered from {eff_prev} to {eff_curr}"
                    )
                    return (score, desc)
                else:
                    return (
                        0.0,
                        f"Ruled out older/raising revision {ch.commit_sha or ch.id} on {ch.object_name}: "
                        f"{ch.field} changed {ch.previous_value} -> {ch.current_value} (did not tighten pool)",
                    )
            # A concurrent application deploy stays a ranked (lower) candidate, so both are shown.
            if _is_app_deploy(ch):
                return (
                    0.35,
                    f"Application deploy {_describe_change(ch)}: ranked below the pool change because 503 UO is "
                    f"reported only at reporter=source with Envoy overflow counters (a faulty app version would "
                    f"return application 503s at both reporters)",
                )
            if ch.source == "feature_flag":
                return (0.0, f"Ruled out feature flag {ch.flag_key or ch.id}: flags do not trigger Envoy UO overflow")
            if ch.source == "k8s_audit" and ch.verb in ("get", "list", "watch"):
                return (0.0, "")
            return (0.0, f"Ruled out unrelated {ch.source} change {_describe_change(ch)}: mechanism does not match {cls.mechanism}")

        # Mechanism 3: Latency degradation (Scenarios J & N)
        if cls.mechanism == "latency_degradation":
            if "connectionpool" in field_lower or "maxconnections" in field_lower or "maxpending" in field_lower:
                try:
                    prev_v = float(ch.previous_value)
                    curr_v = float(ch.current_value)
                    if prev_v > 0 and curr_v < prev_v:
                        drop_ratio = (prev_v - curr_v) / prev_v
                        if drop_ratio >= 0.5:
                            return (
                                round(0.84 + 0.12 * drop_ratio, 3),
                                f"Pool limit {ch.field} cut by {drop_ratio:.0%} ({ch.previous_value}->{ch.current_value}), binding under peak load",
                            )
                        return (
                            0.0,
                            f"Ruled out minor pool adjustment {ch.commit_sha or ch.id} on {ch.object_name} ({ch.previous_value}->{ch.current_value})",
                        )
                except (ValueError, TypeError):
                    pass
            if ch.source == "k8s_audit" and ch.verb in ("get", "list", "watch"):
                return (0.0, "")
            return (0.0, f"Ruled out unrelated {ch.source} change {_describe_change(ch)}: mechanism does not match {cls.mechanism}")

        # Mechanism 4: Outlier detection / UH (full or partial ejection)
        if cls.mechanism in ("mesh_no_healthy_upstream", "mesh_partial_outlier_ejection"):
            if "outlier" in field_lower or "consecutive" in field_lower or "ejection" in field_lower:
                return (0.90, f"Outlier detection field {ch.field} modified")
            if ch.source == "k8s_audit" and ch.verb in ("get", "list", "watch"):
                return (0.0, "")
            return (0.0, f"Ruled out unrelated {ch.source} change {_describe_change(ch)}: mechanism does not match {cls.mechanism}")

        # Mechanism 5: Feature flag / configmap mutation
        if ch.source == "feature_flag":
            return (0.85, f"Feature flag {ch.flag_key or ch.object_name} changed {ch.previous_value}->{ch.current_value}")
        if ch.source == "k8s_audit" and ch.verb in ("patch", "update", "create", "edit"):
            if "configmap" in obj_lower or "destinationrule" in obj_lower:
                return (0.82, f"Kubernetes audit {ch.verb} on {ch.resource or ch.object_name}")

        # Default: unrelated change ruled out
        if ch.source == "k8s_audit" and ch.verb in ("get", "list", "watch"):
            return (0.0, "")
        return (0.0, f"Ruled out {ch.source} event {ch.commit_sha or ch.id}: mechanism mismatch")

    def _collect_evidence(
        self,
        metrics: Sequence[MetricSeries],
        logs: Sequence[LogLine],
        spans: Sequence[TraceSpan],
        classification: SignalClassification,
    ) -> List[EvidenceRef]:
        refs: List[EvidenceRef] = []
        # Concrete metric series
        for ms in metrics:
            if (
                ms.name in classification.distinguishing_metrics
                or "overflow" in ms.name
                or "error" in ms.name
                or "retry" in ms.name
            ) and ms.value > 0:
                refs.append(
                    EvidenceRef(
                        id=ms.id,
                        kind="metric",
                        summary=f"{ms.name}={ms.value} {ms.labels}",
                        source="metrics",
                        timestamp=ms.window_end,
                    )
                )
        if not refs and metrics:
            m0 = metrics[0]
            refs.append(
                EvidenceRef(
                    id=m0.id,
                    kind="metric",
                    summary=f"{m0.name}={m0.value}",
                    source="metrics",
                    timestamp=m0.window_end,
                )
            )

        # Concrete logs (cap at 3 representative lines)
        for line in logs[:3]:
            refs.append(
                EvidenceRef(
                    id=line.id,
                    kind="log",
                    summary=f"[{line.service}] {line.message[:140]}",
                    source="logs",
                    timestamp=line.timestamp,
                )
            )

        # Concrete error trace spans (cap at 3)
        err_spans = [s for s in spans if s.status_code == "ERROR" or (s.http_status_code and s.http_status_code >= 500)]
        for sp in (err_spans or list(spans))[:3]:
            refs.append(
                EvidenceRef(
                    id=sp.id,
                    kind="trace",
                    summary=f"{sp.service} ({sp.span_kind}) status={sp.status_code} http={sp.http_status_code}",
                    source="traces",
                )
            )

        return refs


def validate_evidence_links(
    attribution: Attribution,
    known_evidence_ids: Set[str],
) -> Tuple[bool, List[str]]:
    """Verify every cited evidence ID exists and that non-abstained claims have metric + trace/log evidence."""
    if attribution.abstained:
        return True, []

    errors: List[str] = []
    if not attribution.evidence:
        errors.append("Attribution has no linked evidence references")
        return False, errors

    for ev in attribution.evidence:
        if ev.id not in known_evidence_ids:
            errors.append(f"Invented/unknown evidence ID: {ev.id}")

    kinds = {ev.kind for ev in attribution.evidence}
    if "metric" not in kinds:
        errors.append("Cause claim missing concrete metric series evidence")
    if "trace" not in kinds and "log" not in kinds:
        errors.append("Cause claim missing concrete trace span or log evidence")

    return len(errors) == 0, errors
