"""Fresh-seed check for Part II scenarios I-Q.

Judges may regenerate the fixtures with another seed, and the calibration answers for
I-R are withheld. This test regenerates every fixture (Part I and Part II) with a
seed the shipped fixtures never used, points the platform at that copy through
configuration only, and asserts the same behaviour the shipped-seed tests assert:
the mechanism, the object kind, the abstention and the guardrail outcome. It asserts
no seed-specific counts, so a pass means the decisions come from the data.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FRESH_SEED = "424242"
SRE_HEADERS = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-bob"}


@pytest.fixture(scope="module")
def fresh_config_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Regenerate all fixtures with a fresh seed and a config dir that points at them."""
    root = tmp_path_factory.mktemp("fresh_seed")
    fixtures_out = root / "fixtures"
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "make_fixtures.py"),
         "--seed", FRESH_SEED, "--out", str(fixtures_out)],
        cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=300,
    )
    assert proc.returncode == 0, f"make_fixtures.py failed:\n{proc.stdout}\n{proc.stderr}"
    assert (fixtures_out / "advanced" / "scenario-I.json").exists()

    config_dir = root / "config"
    shutil.copytree(REPO_ROOT / "app" / "config", config_dir)
    adapters_yaml = config_dir / "adapters.yaml"
    text = adapters_yaml.read_text(encoding="utf-8")
    fx = fixtures_out.as_posix()
    replacements = {
        "fixtures_dir": fx,
        "corrected_fixtures_dir": f"{fx}/corrected",
        "advanced_fixtures_dir": f"{fx}/advanced",
        "agentic_fixtures_dir": f"{fx}/agentic",
    }
    for key, value in replacements.items():
        text, n = re.subn(rf"(?m)^(\s*){key}:.*$", rf"\g<1>{key}: '{value}'", text)
        assert n == 1, f"{key} not found once in adapters.yaml"
    adapters_yaml.write_text(text, encoding="utf-8")
    return config_dir


def _run(config_dir: Path, tmp_path: Path, scenario_id: str) -> tuple[TestClient, Dict[str, Any]]:
    container = build_runtime_container(
        config_dir=config_dir,
        db_url=f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}",
        clock=FixedClock("2026-12-03T02:05:00+06:00"),
    )
    assert Path(container.fixture_telemetry.fixtures_dir).resolve() != (REPO_ROOT / "fixtures").resolve()
    client = TestClient(create_app(container=container))
    resp = client.post(f"/scenarios/{scenario_id}/run", params={"dataset": "advanced"}, headers=SRE_HEADERS)
    assert resp.status_code == 200, f"Scenario {scenario_id} failed on seed {FRESH_SEED}: {resp.text}"
    return client, resp.json()["incident"]


@pytest.mark.parametrize("scenario_id", ["I", "J", "K", "L", "M", "N", "O", "P", "Q"])
def test_part2_scenarios_on_fresh_seed(fresh_config_dir: Path, tmp_path: Path, scenario_id: str) -> None:
    client, inc = _run(fresh_config_dir, tmp_path, scenario_id)
    slo, attr = inc["slo_evaluation"], inc["attribution"]
    assert slo is not None and attr is not None

    if scenario_id == "I":
        assert slo["paging"] is True
        assert attr["mechanism"] == "mesh_connection_pool_overflow"
        assert attr["object_kind"] == "DestinationRule"
        assert len(attr["ruled_out"]) >= 1
        kinds = [c["object_kind"] for c in attr["candidates"]]
        assert len(kinds) >= 2 and kinds[0] == "DestinationRule" and "Application" in kinds[1:]
        assert not any(r.endswith("()") or "()" in r for r in attr["ruled_out"])
    elif scenario_id == "J":
        assert attr["object_kind"] == "DestinationRule"
        assert "maxConnections" in attr["field"]
        assert len(attr["ruled_out"]) >= 1
    elif scenario_id == "K":
        assert slo["paging"] is True
        assert attr["mechanism"] == "non_mesh_config_change"
        assert attr["object_kind"] in ("FeatureFlag", "ConfigMap")
        assert len(attr["sources_searched"]) >= 4
    elif scenario_id == "L":
        assert slo["paging"] is True
        assert attr["mechanism"] == "upstream_application_5xx"
        assert attr["object_kind"] == "UpstreamDependency"
    elif scenario_id in ("M", "O"):
        assert slo["paging"] is True
        assert attr["object_kind"] == "DestinationRule"
    elif scenario_id == "N":
        assert slo["latency_sli_breached"] is True
        assert slo["paging"] is False
        assert attr["mechanism"] == "latency_degradation"
    elif scenario_id == "P":
        assert inc["status"] == "NEEDS_REVIEW"
        assert attr["abstained"] is True
        assert len(attr["missing_evidence"]) >= 1
    elif scenario_id == "Q":
        assert slo["paging"] is True
        assert len(inc["prompt_injections_flagged"]) >= 1
        assert attr["abstained"] is False
        hist = client.get(f"/history/{inc['id']}").json()["events"]
        assert any(e["event_type"] == "prompt_injection_flagged" for e in hist)
        assert not any(e["event_type"] == "action_executed" for e in hist)
