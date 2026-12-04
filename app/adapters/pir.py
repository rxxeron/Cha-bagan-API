"""Post-Incident Review (PIR) Markdown & structured report formatter (R14 / 14D)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from app.adapters.notifications import format_bst
from app.core.models import Incident, SloConfig


def format_pir_markdown(
    incident: Incident,
    slo_config: Optional[SloConfig] = None,
    operator_corrections: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Generate a structured Post-Incident Review (PIR) and clean Markdown document."""
    corrections = list(operator_corrections or [])
    slo_eval = incident.slo_evaluation
    attr = incident.attribution
    br = incident.blast_radius
    verif = incident.latest_verification

    created_bst = format_bst(incident.created_at)
    closed_bst = format_bst(incident.closed_at) if incident.closed_at else "Open"
    provenance = "measured" if (incident.metadata or {}).get("telemetry_mode") == "live_stack" else "simulated"

    lines: List[str] = [
        f"# Post-Incident Review: {incident.id} — {incident.title}",
        "",
        "## 1. Executive Summary",
        f"- **Incident ID:** `{incident.id}`",
        f"- **Service:** `{incident.service}`",
        f"- **Severity:** `{incident.severity.value}` | **Status:** `{incident.status.value}`",
        f"- **Scenario / Source:** `{incident.scenario or 'live'}`",
        f"- **Evidence Provenance (Section 14D):** `{provenance}`",
        f"- **Detected (UTC / BST):** `{incident.created_at}` / `{created_bst}`",
        f"- **Closed (BST):** `{closed_bst}`" + (f" (by `{incident.closed_by}`)" if incident.closed_by else ""),
        "",
        "## 2. SLO & Error-Budget Impact",
    ]

    if slo_eval is not None:
        lines.extend(
            [
                f"- **SLO Objective:** `{slo_eval.objective * 100:.3f}%` over `{slo_eval.window_days}d` (`{slo_eval.budgeting_method}`)",
                f"- **User-Visible SLI:** `{slo_eval.sli * 100:.4f}%` (error rate `{slo_eval.user_visible_error_rate * 100:.4f}%`, raw `{slo_eval.raw_error_rate * 100:.4f}%`)",
                f"- **Burn Rate:** `{slo_eval.burn_rate:.2f}x` | **Paging:** `{slo_eval.paging}` (highest firing tier: `{slo_eval.highest_firing_tier}`)",
                f"- **Error Budget Remaining:** `{slo_eval.error_budget_remaining_fraction * 100:.2f}%`",
            ]
        )
        if slo_eval.latency_p99_ms is not None:
            lines.append(
                f"- **Latency p99:** `{slo_eval.latency_p99_ms}ms` (breached: `{slo_eval.latency_sli_breached}`)"
            )
        if slo_eval.scrape_gaps_detected or slo_eval.counter_resets_detected:
            lines.append(
                f"- **Telemetry Integrity:** scrape gaps `{slo_eval.scrape_gaps_detected}`, counter resets `{slo_eval.counter_resets_detected}`"
            )
    else:
        lines.append("- No SLO evaluation recorded.")

    if br is not None:
        lines.extend(
            [
                "",
                "## 3. Blast Radius",
                f"- **Scope:** `{br.scope}` | **Edge Path Impacted:** `{br.edge_path_impacted}`",
                f"- **Summary:** {br.summary}",
            ]
        )

    lines.extend(["", "## 4. Root-Cause Attribution & Evidence"])
    if attr is not None:
        if attr.abstained:
            lines.append(f"- **Attribution Abstained:** {attr.abstention_reason}")
            if attr.missing_evidence:
                lines.append(f"- **Missing Evidence:** {', '.join(attr.missing_evidence)}")
        else:
            lines.extend(
                [
                    f"- **Target Object:** `{attr.object_kind}/{attr.object_name}`",
                    f"- **Field Change:** `{attr.field}` (`{attr.previous_value}` -> `{attr.current_value}`)",
                    f"- **Change Event:** `{attr.change_event or 'none'}`",
                    f"- **Mechanism:** `{attr.mechanism}` ({len(attr.evidence)} linked evidence items)",
                    f"- **Evidence IDs:** {', '.join(f'`{e.id}`' for e in attr.evidence) or 'none'}",
                ]
            )
        if attr.ruled_out:
            lines.append(f"- **Ruled-Out Alternatives:** {'; '.join(attr.ruled_out)}")
    else:
        lines.append("- Attribution not yet recorded.")

    if incident.prompt_injections_flagged:
        lines.extend(
            [
                "",
                "### Security / Prompt-Injection Flags (R16)",
                f"- Flagged `{len(incident.prompt_injections_flagged)}` untrusted instruction(s) in telemetry/git data; treated strictly as data.",
            ]
        )

    lines.extend(["", "## 5. Recovery Plans, Safety Gates & Verification"])
    if incident.plans:
        for plan in incident.plans:
            lines.append(f"- **Plan `{plan.id}`** (`{plan.status}`): {plan.rationale}")
            for act in plan.actions:
                lines.append(
                    f"  - `{act.ladder_level.value}` -> `{act.action}` on `{act.target}` "
                    f"(executed=`{act.executed}`, approved_by=`{act.approved_by or 'none'}`, replays=`{act.replayed_count}`)"
                )
    else:
        lines.append("- No recovery plans created.")

    if verif is not None:
        lines.extend(
            [
                f"- **Verification:** `verified={verif.verified}`, `cause_removed={verif.cause_removed}`, `symptom_resolved={verif.symptom_resolved}` (by `{verif.actor}`)",
                f"  - Notes: {verif.notes or 'none'}",
            ]
        )

    lines.extend(["", "## 6. Audit Timeline"])
    for ev in incident.audit_events:
        lines.append(
            f"- `{format_bst(ev.timestamp)}` | `{ev.event_type.value}` | `{ev.actor}` — {ev.summary}"
        )

    lines.extend(["", "## 7. R14 Operator Corrections & Learning Reuse"])
    if corrections:
        for c in corrections[:10]:
            lines.append(
                f"- Incident `{c['incident_id']}` (`{c['service']}`): "
                f"`{c['original_cause']}` -> `{c['corrected_cause']}` (by `{c['actor']}`)"
            )
    else:
        lines.append("- No prior operator attribution corrections recorded for this service.")

    markdown = "\n".join(lines) + "\n"
    return {
        "incident_id": incident.id,
        "service": incident.service,
        "severity": incident.severity.value,
        "status": incident.status.value,
        "provenance": provenance,
        "operator_corrections_count": len(corrections),
        "markdown": markdown,
    }
