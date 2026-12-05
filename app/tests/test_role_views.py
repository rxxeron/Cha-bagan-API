"""Service-owner and engineering-manager views: ownership, per-incident budget spend, owner's team."""

from __future__ import annotations

import secrets

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

H = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "t"}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    c = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'r.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    return TestClient(create_app(container=c))


def test_ownership_lists_every_team(client: TestClient) -> None:
    teams = client.get("/ownership").json()["teams"]
    assert "TEAM-PAYMENTS" in teams and "TEAM-LEDGER" in teams
    assert all(svc for svcs in teams.values() for svc in svcs)


def test_budget_shares_add_up_and_name_the_biggest_spender(client: TestClient) -> None:
    for s in ("A", "B", "E"):
        client.post(f"/scenarios/{s}/run", params={"dataset": "corrected"}, headers=H)
    svc = client.get("/error-budget").json()["services"][0]
    spent = sum(c["budget_consumed_fraction"] for c in svc["consumers"])
    assert abs(spent - svc["consumed_fraction"]) < 1e-5
    assert svc["consumers"][0]["severity"] == "SEV-1"  # the pool collapse spent most of it
    assert 0.0 <= svc["remaining_fraction"] <= 1.0


def test_service_owner_profile_names_owned_team(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    demo_credential = secrets.token_urlsafe(16)
    monkeypatch.setenv("AUTH_DEMO_PASSWORD", demo_credential)
    resp = client.post("/auth/login", json={"username": "service-owner", "password": demo_credential})
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["owns_team"] == "TEAM-PAYMENTS"
