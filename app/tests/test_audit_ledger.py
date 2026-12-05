"""Tamper-evident audit ledger: everything is stored, nothing can be edited or erased unnoticed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Tuple

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.adapters import FixedClock, build_runtime_container
from app.api.app import create_app

SRE = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-alice"}


def _client(tmp_path: Path) -> Tuple[TestClient, Any, str]:
    db_url = f"sqlite:///{(tmp_path / 'ledger.db').as_posix()}"
    container = build_runtime_container(db_url=db_url, clock=FixedClock("2026-12-03T02:05:00+06:00"))
    return TestClient(create_app(container=container)), container, db_url


def _all(client: TestClient, **params: Any) -> list:
    resp = client.get("/audit-log", params={"limit": 1000, **params}, headers=SRE)
    assert resp.status_code == 200, resp.text
    return resp.json()["events"]


def test_scenario_run_is_recorded_across_categories_and_chain_verifies(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    assert client.post("/scenarios/A/run", headers=SRE).status_code == 200

    events = _all(client)
    cats = {e["category"] for e in events}
    assert {"http", "incident", "agent"} <= cats
    http = [e for e in events if e["category"] == "http" and e["path"] == "/scenarios/A/run"]
    assert http and http[0]["actor"] == "sre-alice" and http[0]["status_code"] == 200
    assert http[0]["request_id"].startswith("REQ-")
    assert any(e["action"] == "incident_detected" for e in events)

    verify = client.get("/audit-log/verify", headers=SRE).json()
    assert verify["ok"] is True and verify["entries"] == len(events)


def test_login_attempts_are_recorded_and_passwords_never_stored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_DEMO_PASSWORD", "right-pass-123")
    client, _, _ = _client(tmp_path)
    assert client.post("/auth/login", json={"username": "sre-oncall", "password": "wrong-pass"}).status_code == 401
    ok = client.post("/auth/login", json={"username": "sre-oncall", "password": "right-pass-123"})
    assert ok.status_code == 200

    events = _all(client, category="auth")
    actions = [e["action"] for e in events]
    assert "login_failed" in actions and "login_succeeded" in actions
    dump = json.dumps(_all(client))
    assert "wrong-pass" not in dump and "right-pass-123" not in dump
    assert ok.json()["access_token"] not in dump
    denied = _all(client, outcome="denied")
    assert any(e["path"] == "/auth/login" for e in denied)


def test_anonymous_cannot_read_the_ledger_and_the_denial_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _, _ = _client(tmp_path)
    monkeypatch.setenv("ALLOW_HEADER_AUTH", "0")
    assert client.get("/audit-log").status_code == 401
    assert client.get("/audit-log/export").status_code == 401
    monkeypatch.setenv("ALLOW_HEADER_AUTH", "1")
    denied = _all(client, outcome="denied")
    assert any(e["path"] == "/audit-log" and e["actor"] == "anonymous" for e in denied)


def test_ledger_rows_cannot_be_updated_or_deleted(tmp_path: Path) -> None:
    client, container, _ = _client(tmp_path)
    client.post("/scenarios/A/run", headers=SRE)
    engine = container.store.engine
    for stmt in ("UPDATE audit_ledger SET actor = 'mallory'", "DELETE FROM audit_ledger"):
        with pytest.raises(Exception, match="append-only"):
            with engine.begin() as conn:
                conn.execute(text(stmt))


def test_tampering_behind_the_triggers_is_detected(tmp_path: Path) -> None:
    client, container, _ = _client(tmp_path)
    client.post("/scenarios/A/run", headers=SRE)
    engine = container.store.engine
    with engine.begin() as conn:
        conn.execute(text("DROP TRIGGER audit_ledger_no_update"))
        conn.execute(text("UPDATE audit_ledger SET summary = 'nothing happened' WHERE seq = 3"))
    verify = client.get("/audit-log/verify", headers=SRE).json()
    assert verify["ok"] is False and verify["broken_at_seq"] == 3
    assert "edited" in verify["reason"]


def test_reset_keeps_the_ledger_and_records_itself(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    client.post("/scenarios/A/run", headers=SRE)
    before = len(_all(client))
    assert client.post("/admin/reset", headers=SRE).status_code == 200
    events = _all(client)
    assert len(events) > before
    assert any(e["action"] == "state_reset" for e in events)
    assert client.get("/audit-log/verify", headers=SRE).json()["ok"] is True


def test_slo_change_records_before_and_after(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    assert client.put("/slo", json={"objective": 0.995}, headers=SRE).status_code == 200
    change = _all(client, category="config")[0]
    assert change["action"] == "slo_updated" and change["actor"] == "sre-alice"
    assert change["details"]["changes"] == {"objective": 0.995}
    assert change["details"]["before"]["objective"] != change["details"]["after"]["objective"]


def test_ledger_survives_restart_and_exports_verifiable_ndjson(tmp_path: Path) -> None:
    client, _, db_url = _client(tmp_path)
    client.post("/scenarios/A/run", headers=SRE)
    count = len(_all(client))

    restarted = TestClient(create_app(container=build_runtime_container(db_url=db_url)))
    assert len(_all(restarted)) >= count
    resp = restarted.get("/audit-log/export", headers=SRE)
    assert resp.status_code == 200
    rows = [json.loads(line) for line in resp.text.splitlines() if line]
    assert rows[0]["prev_hash"] == "0" * 64
    assert all(rows[i]["prev_hash"] == rows[i - 1]["hash"] for i in range(1, len(rows)))
