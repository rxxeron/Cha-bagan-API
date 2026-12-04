"""Phase 2 end-to-end tests: all 10 advanced variants, Section 14D provenance,
chart timeseries endpoint, PIR JSON & Markdown attachment export, and live /pipeline/health.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Tuple

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

SRE_HEADERS = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-carol"}

ALL_10_VARIANTS = [
    "ambient-waypoint",
    "authorship-ambiguity",
    "gitops-flux-slow",
    "gitops-revert-conflict",
    "gitops-sync-window",
    "http2",
    "latency-queueing",
    "outlier-full",
    "outlier-partial",
    "stats-missing",
]

VALID_PROVENANCE = {"implemented", "simulated", "measured", "proposed"}


def _make_client(tmp_path: Path) -> Tuple[TestClient, Any]:
    db_url = f"sqlite:///{(tmp_path / 'phase2.db').as_posix()}"
    container = build_runtime_container(
        db_url=db_url,
        clock=FixedClock("2026-12-03T02:05:00+06:00"),
    )
    api = create_app(container=container)
    return TestClient(api), container


def test_scenarios_endpoint_lists_all_10_variants(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.get("/scenarios")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    variants = body.get("variants") or body.get("groups", {}).get("variants", [])
    variant_ids = {v["id"] for v in variants}
    assert set(ALL_10_VARIANTS).issubset(variant_ids), f"Missing variants: {set(ALL_10_VARIANTS) - variant_ids}"
    assert body.get("provenance") in VALID_PROVENANCE


@pytest.mark.parametrize("variant_id", ALL_10_VARIANTS)
def test_all_10_advanced_variants_end_to_end(tmp_path: Path, variant_id: str) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.post(
        f"/scenarios/{variant_id}/run",
        params={"dataset": "variant"},
        headers=SRE_HEADERS,
    )
    assert resp.status_code == 200, f"Variant {variant_id} failed: {resp.text}"
    payload = resp.json()
    inc = payload["incident"]

    assert inc["id"].startswith("INC-")
    assert inc["slo_evaluation"] is not None
    assert inc["attribution"] is not None
    assert len(inc["attribution"]["evidence"]) >= 1, f"Variant {variant_id} produced empty evidence"

    # Section 14D provenance tags must be present and valid
    assert inc["slo_evaluation"].get("provenance") in VALID_PROVENANCE
    assert inc["attribution"].get("provenance") in VALID_PROVENANCE
    if payload.get("provenance"):
        assert payload["provenance"] in VALID_PROVENANCE

    # Assert variant-specific domain outcomes (not just non-null)
    if variant_id == "outlier-partial":
        assert inc["attribution"]["mechanism"] == "mesh_partial_outlier_ejection"
        assert inc["slo_evaluation"]["paging"] is False
        assert inc["slo_evaluation"]["latency_sli_breached"] is True
    elif variant_id == "outlier-full":
        assert inc["attribution"]["mechanism"] == "mesh_no_healthy_upstream"
        assert inc["slo_evaluation"]["paging"] is True
    elif variant_id == "http2":
        assert inc["attribution"]["mechanism"] == "mesh_http2_active_overflow"


def test_incident_timeseries_endpoint_72h_and_thresholds(tmp_path: Path) -> None:
    client, container = _make_client(tmp_path)
    slo_cfg = container.config_manager.get_slo("payments-api")
    expected_factors = [w.factor for w in slo_cfg.burn_rate_ladder]

    # Run a 72h advanced scenario (Scenario I) with known 2-minute scrape gap
    run_resp = client.post("/scenarios/I/run", params={"dataset": "advanced"}, headers=SRE_HEADERS)
    assert run_resp.status_code == 200
    inc_id = run_resp.json()["incident"]["id"]

    ts_resp = client.get(f"/incidents/{inc_id}/timeseries")
    assert ts_resp.status_code == 200, ts_resp.text
    ts = ts_resp.json()

    assert len(ts["timestamps"]) >= 10
    assert len(ts["error_rate"]) == len(ts["timestamps"])
    assert len(ts["burn_rate"]) == len(ts["timestamps"])
    assert isinstance(ts["scrape_gap_indices"], list)
    assert len(ts["scrape_gap_indices"]) >= 1, "Expected 72h scrape gap index to be preserved"

    # Configured 4-tier burn-rate thresholds must match slo.yaml (no hardcoded drift)
    thresholds = ts["thresholds"]
    assert len(thresholds) == len(expected_factors) == 4
    returned_factors = [t["factor"] for t in thresholds]
    assert returned_factors == expected_factors


def test_incident_pir_json_and_markdown_export(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    run_resp = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE_HEADERS)
    assert run_resp.status_code == 200
    inc_id = run_resp.json()["incident"]["id"]

    # JSON response
    pir_json = client.get(f"/incidents/{inc_id}/pir")
    assert pir_json.status_code == 200, pir_json.text
    body = pir_json.json()
    assert body["incident_id"] == inc_id
    assert "# Post-Incident Review" in body["markdown"]
    assert body.get("provenance") in VALID_PROVENANCE

    # Markdown attachment response
    pir_md = client.get(f"/incidents/{inc_id}/pir", params={"format": "markdown"})
    assert pir_md.status_code == 200, pir_md.text
    assert "text/markdown" in pir_md.headers.get("content-type", "")
    assert f'pir-{inc_id}.md' in pir_md.headers.get("content-disposition", "")
    assert "# Post-Incident Review" in pir_md.text


def test_pipeline_health_endpoint_against_live_stack(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    resp = client.get("/pipeline/health")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body.get("provenance") in VALID_PROVENANCE
    # Verify reachability map (prometheus, loki, tempo, otel_collector) and diagnostics dict
    backends = body.get("backends") or body.get("reachability") or {}
    assert isinstance(backends, dict) and len(backends) >= 3
    for key in ("prometheus", "loki", "tempo"):
        assert key in backends, f"Missing backend '{key}' in /pipeline/health: {backends}"

    assert "faults" in body and isinstance(body["faults"], (dict, list))
    assert isinstance(body.get("worker"), dict)
    assert isinstance(body.get("degraded_mode"), bool)
