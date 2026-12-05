"""Live-mesh watcher: opens an incident only when the page condition is met, once per outage."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

from app.adapters import FixedClock, build_runtime_container
from app.api.app import _live_watch_tick, create_app
from app.core.models import IncidentStatus


def _app(tmp_path: Path, error_rate: float) -> tuple[Any, Any, List[str]]:
    container = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'w.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    container.swap_adapters({"telemetry": "mesh"})
    container.mesh_telemetry._http_get_json = lambda url, params=None: {  # type: ignore[method-assign]
        "data": {"result": [{"value": [0, str(error_rate)]}]}
    }
    opened: List[str] = []

    def fake_detect(service: str, slo_config: Any, scenario: str, actor: str) -> Any:
        inc = SimpleNamespace(id=f"INC-W{len(opened)}", scenario=scenario, status=IncidentStatus.AWAITING_APPROVAL)
        opened.append(inc.id)
        stored.append(inc)
        return inc

    stored: List[Any] = []
    container.pipeline.detect_and_process = fake_detect  # type: ignore[method-assign]
    container.store.list_incidents = lambda service=None, **_: list(stored)  # type: ignore[method-assign]
    app = create_app(container=container)
    return app, container, opened


def test_quiet_mesh_opens_nothing(tmp_path: Path) -> None:
    app, _, opened = _app(tmp_path, error_rate=0.0004)  # below 14.4 x 0.1% page threshold
    assert _live_watch_tick(app) is None and opened == []


def test_burning_mesh_opens_one_incident_per_outage(tmp_path: Path) -> None:
    app, _, opened = _app(tmp_path, error_rate=0.20)
    assert _live_watch_tick(app) == "INC-W0"
    assert _live_watch_tick(app) is None  # still open: no duplicate
    assert opened == ["INC-W0"]


def test_watcher_ignores_fixture_mode(tmp_path: Path) -> None:
    app, container, opened = _app(tmp_path, error_rate=0.20)
    container.swap_adapters({"telemetry": "fixture"})
    assert _live_watch_tick(app) is None and opened == []


def test_fixture_scenario_uses_fixture_data_while_in_mesh_mode(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    container = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 's.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    container.swap_adapters({"telemetry": "mesh"})
    client = TestClient(create_app(container=container))
    inc = client.post(
        "/scenarios/B/run", params={"dataset": "corrected"}, headers={"X-Actor-Role": "sre-oncall", "X-Actor-Id": "t"}
    ).json()["incident"]
    assert inc["slo_evaluation"]["raw_total"] == 30000  # the fixture, not live Prometheus
    assert container.config_manager.get_adapters_config()["adapters"]["telemetry"] == "mesh"  # restored


def test_mesh_changes_offer_only_the_latest_change_per_field() -> None:
    from app.adapters.live_mesh import LiveMeshTelemetryAdapter

    adapter = LiveMeshTelemetryAdapter(gitops_state_url="http://controller/gitops/state")
    base = {"object_kind": "DestinationRule", "object_name": "pool", "field": "trafficPolicy.connectionPool.tcp.maxConnections", "path": "k8s/mesh.yaml"}
    adapter._gitops_get = lambda path: {  # type: ignore[method-assign]
        "repo": "r",
        "changes": [  # newest first: bad again, then the fix, then the first bad change
            {**base, "sha": "ccccccc1", "previous_value": "200", "current_value": "2", "message": "hotfix again"},
            {**base, "sha": "bbbbbbb1", "previous_value": "2", "current_value": "200", "message": "fix"},
            {**base, "sha": "aaaaaaa1", "previous_value": "200", "current_value": "2", "message": "hotfix"},
        ],
    }
    changes = adapter.list_changes()
    assert [c.commit_sha for c in changes] == ["ccccccc"]


def test_dismiss_is_human_only_needs_reason_and_keeps_history(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    container = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'd.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    client = TestClient(create_app(container=container))
    h = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-bob"}
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=h).json()["incident"]

    assert client.post(f"/incidents/{inc['id']}/dismiss", json={"reason": ""}, headers=h).status_code == 422
    resp = client.post(f"/incidents/{inc['id']}/dismiss", json={"reason": "duplicate of a test run"}, headers=h)
    assert resp.status_code == 200 and resp.json()["status"] == "DISMISSED"

    events = [e["event_type"] for e in client.get(f"/history/{inc['id']}").json()["events"]]
    assert "incident_dismissed" in events and "incident_detected" in events  # history kept
    again = client.post(f"/incidents/{inc['id']}/plans", json={"actions": [{"action": "refresh", "target": "x"}]}, headers=h)
    assert again.status_code == 409  # terminal: no further changes
