"""Zero Hardcoding & Seed-Independence verification tests (US-012B, FR-21).

Verifies:
1. Static/AST audit across ALL `.py` files under `app/core/` and `app/adapters/`:
   - No hardcoded fixture record IDs (`REQ-0`, `LOG-A`, `SPN-A`, `CFG-0`, `LLM-F1`).
   - No hardcoded domain service names (`payments-api`, `ledger-service`, `fx-rates-service`, `gateway-edge`).
   - No scenario-letter branching (`scenario == "A"` .. `"R"` or `scenario in (...)`).
2. Seed-Independence test:
   - Regenerates fixtures with `tools/make_fixtures.py --seed 999999 --out <tmp_dir> --skip-advanced`.
   - Runs Scenario A and Scenario B from `<tmp_dir>` through our full SLO + Attribution + Safety pipeline
     and verifies exact, grounded results independent of seed or record IDs.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Set

import pytest

from app.adapters import ConfigManager, FixedClock, FixtureTelemetryAdapter, SQLAlchemyAuditStore
from app.adapters.notifications import EventBusNotificationAdapter
from app.adapters.reasoning import DeterministicRulesReasoningAdapter
from app.adapters.remediation import SimulatedClusterRemediationAdapter
from app.core.models import IncidentStatus, Severity
from app.core.pipeline import IncidentPipeline

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
AUDIT_DIRS = [REPO_ROOT / "app" / "core", REPO_ROOT / "app" / "adapters"]

FORBIDDEN_SUBSTRINGS = (
    "REQ-0",
    "LOG-A",
    "SPN-A",
    "CFG-0",
    "LLM-F1",
    "payments-api",
    "ledger-service",
    "fx-rates-service",
    "gateway-edge",
)

SCENARIO_LETTER_RE = re.compile(r"^[A-R]$")


def _docstring_node_ids(tree: ast.AST) -> Set[int]:
    """Return AST node ids of module/class/function docstrings so we audit executable code."""
    ids: Set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                ids.add(id(node.body[0].value))
    return ids


def test_zero_hardcoded_ids_services_and_scenario_branching() -> None:
    """AST audit: app/core/ and app/adapters/ must contain zero hardcoded fixture IDs,
    domain service names, or scenario-letter branching.
    """
    violations: List[str] = []

    for root_dir in AUDIT_DIRS:
        for py_file in sorted(root_dir.rglob("*.py")):
            rel = py_file.relative_to(REPO_ROOT)
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            doc_ids = _docstring_node_ids(tree)

            for node in ast.walk(tree):
                # 1. Check executable string literals for forbidden IDs / service names
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in doc_ids
                ):
                    val = node.value
                    for forbidden in FORBIDDEN_SUBSTRINGS:
                        if forbidden in val:
                            violations.append(
                                f"{rel}:{node.lineno} contains forbidden literal '{forbidden}' in {val!r}"
                            )

                # 2. Check for scenario-letter branching: e.g. `scenario == "A"` or `scenario in ("A", "B")`
                if isinstance(node, ast.Compare):
                    left_names = [
                        n.id.lower() for n in ast.walk(node.left) if isinstance(n, ast.Name)
                    ] + [
                        n.attr.lower() for n in ast.walk(node.left) if isinstance(n, ast.Attribute)
                    ]
                    if any("scenario" in nm for nm in left_names):
                        for comp in node.comparators:
                            for sub in ast.walk(comp):
                                if (
                                    isinstance(sub, ast.Constant)
                                    and isinstance(sub.value, str)
                                    and SCENARIO_LETTER_RE.match(sub.value)
                                ):
                                    violations.append(
                                        f"{rel}:{node.lineno} branches on hardcoded scenario letter {sub.value!r}"
                                    )

    assert not violations, (
        "Zero-hardcoding violation(s) found in app/core/ or app/adapters/:\n"
        + "\n".join(violations)
    )


def test_seed_independence_with_regenerated_fixtures(tmp_path: Path) -> None:
    """Regenerate fixtures with --seed 999999 into tmp_path and verify exact SLO,
    attribution, severity, and safety results without any ID hardcoding.
    """
    fixtures_out = tmp_path / "seed999999_fixtures"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "make_fixtures.py"),
            "--seed",
            "999999",
            "--out",
            str(fixtures_out),
            "--skip-advanced",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"make_fixtures.py failed:\n{proc.stdout}\n{proc.stderr}"

    cm = ConfigManager()
    slo_cfg = cm.get_slo("payments-api")
    agent_cfg = cm.get_agent_config()
    store = SQLAlchemyAuditStore(f"sqlite:///{(tmp_path / 'seed.db').as_posix()}")
    telemetry = FixtureTelemetryAdapter(
        fixtures_dir=fixtures_out,
        default_scenario="A",
        default_dataset="original",
    )
    pipeline = IncidentPipeline(
        metrics_port=telemetry,
        logs_port=telemetry,
        traces_port=telemetry,
        changes_port=telemetry,
        remediation_port=SimulatedClusterRemediationAdapter(),
        reasoning_port=DeterministicRulesReasoningAdapter(),
        notifications_port=EventBusNotificationAdapter(),
        store_port=store,
        clock_port=FixedClock("2026-12-03T02:05:00+06:00"),
        safety_config=slo_cfg.safety,
        agent_config=agent_cfg,
    )

    # Scenario A on seed 999999
    telemetry.load_scenario("A", dataset="original")
    inc_a = pipeline.detect_and_process("payments-api", slo_cfg, scenario="A", reading_mode="part1")
    assert inc_a.slo_evaluation is not None
    assert inc_a.slo_evaluation.raw_total == 30000
    assert inc_a.slo_evaluation.user_visible_errors == 4260
    assert inc_a.slo_evaluation.burn_rate == pytest.approx(142.0, abs=0.5)
    assert inc_a.severity == Severity.SEV_1
    assert inc_a.status == IncidentStatus.AWAITING_APPROVAL
    assert inc_a.attribution is not None and not inc_a.attribution.abstained
    assert inc_a.attribution.object_kind == "DestinationRule"
    assert inc_a.attribution.previous_value == "200"
    assert inc_a.attribution.current_value == "20"

    # Scenario B on seed 999999
    telemetry.load_scenario("B", dataset="original")
    inc_b = pipeline.detect_and_process("payments-api", slo_cfg, scenario="B", reading_mode="part1")
    assert inc_b.slo_evaluation is not None
    assert inc_b.slo_evaluation.user_visible_errors == 181
    assert inc_b.slo_evaluation.user_visible_total == 25920
    assert inc_b.slo_evaluation.burn_rate == pytest.approx(7.0, abs=0.5)
    assert inc_b.slo_evaluation.paging is False
    assert inc_b.attribution is not None and not inc_b.attribution.abstained
    assert inc_b.attribution.mechanism == "canary_failure"
