"""Security: without a signed token the API grants nothing, and self-declared role headers are ignored."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app


@pytest.fixture()
def strict_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.delenv("ALLOW_HEADER_AUTH", raising=False)
    monkeypatch.setenv("AUTH_DEMO_PASSWORD", "test-only-password")
    container = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'auth.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    return TestClient(create_app(container=container))


def test_no_token_means_no_permissions(strict_client: TestClient) -> None:
    for method, path, body in [
        ("post", "/admin/reset", None),
        ("post", "/scenarios/A/run", None),
        ("put", "/config/adapters", {"telemetry": "fixture"}),
        ("post", "/agent/kill-switch", {"active": True, "reason": "x"}),
        ("post", "/assistant/chat", {"question": "status?"}),
    ]:
        resp = getattr(strict_client, method)(path, json=body) if body is not None else getattr(strict_client, method)(path)
        assert resp.status_code in (401, 403), f"{method.upper()} {path} -> {resp.status_code}"


def test_self_declared_role_header_is_ignored(strict_client: TestClient) -> None:
    resp = strict_client.post("/admin/reset", headers={"X-Actor-Role": "sre-oncall", "X-Actor-Id": "attacker"})
    assert resp.status_code in (401, 403)


def test_signed_token_from_login_works(strict_client: TestClient) -> None:
    login = strict_client.post("/auth/login", json={"username": "sre-oncall", "password": "test-only-password"})
    assert login.status_code == 200, login.text
    token = login.json().get("token") or login.json().get("access_token")
    resp = strict_client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200, resp.text


def test_cors_rejects_untrusted_origin_with_credentials(strict_client: TestClient) -> None:
    resp = strict_client.options(
        "/auth/accounts",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.headers.get("access-control-allow-origin") != "*"
    assert resp.headers.get("access-control-allow-origin") != "https://evil.example"


def test_ha_logout_revokes_token_across_api_instances(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ALLOW_HEADER_AUTH", raising=False)
    monkeypatch.setenv("AUTH_DEMO_PASSWORD", "test-only-password")
    monkeypatch.setenv("AUTH_TOKEN_SECRET", "shared-ha-test-secret")
    db_url = f"sqlite:///{(tmp_path / 'ha_auth.db').as_posix()}"
    clock = FixedClock("2026-12-03T02:05:00+06:00")
    api_1 = TestClient(create_app(container=build_runtime_container(db_url=db_url, clock=clock)))
    api_2 = TestClient(create_app(container=build_runtime_container(db_url=db_url, clock=clock)))

    login = api_1.post("/auth/login", json={"username": "sre-oncall", "password": "test-only-password"})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Token works on peer instance api_2 before logout
    assert api_2.get("/auth/me", headers=headers).status_code == 200

    # Logout on api_1 persists revocation to shared runtime_state
    assert api_1.post("/auth/logout", headers=headers).status_code == 200

    # Token is now rejected on BOTH api_1 and peer instance api_2
    assert api_1.get("/auth/me", headers=headers).status_code == 401
    assert api_2.get("/auth/me", headers=headers).status_code == 401
