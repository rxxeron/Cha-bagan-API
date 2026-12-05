"""R11: real GitOps remediation adapter (GitHub PRs), exercised against a mocked GitHub API."""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, List

import httpx
import pytest

from app.adapters.github_gitops import (
    GitHubPullRequestRemediationAdapter,
    YamlPatchError,
    patch_yaml_field,
)
from app.core.models import RecoveryAction, RecoveryLadderLevel

MANIFEST = """# mesh
---
apiVersion: networking.istio.io/v1beta1
kind: DestinationRule
metadata:
  name: pool-target
spec:
  trafficPolicy:
    connectionPool:
      tcp:
        maxConnections: 2   # lowered in incident
      http:
        http1MaxPendingRequests: 1024
---
kind: DestinationRule
metadata:
  name: other-target
spec:
  trafficPolicy:
    connectionPool:
      tcp:
        maxConnections: 50
"""


def test_patch_changes_only_the_named_leaf_and_keeps_comments() -> None:
    new, old = patch_yaml_field(MANIFEST, "DestinationRule", "pool-target", "trafficPolicy.connectionPool.tcp.maxConnections", "200")
    assert old == "2"
    changed = [(a, b) for a, b in zip(MANIFEST.splitlines(), new.splitlines()) if a != b]
    assert changed == [("        maxConnections: 2   # lowered in incident", "        maxConnections: 200   # lowered in incident")]


def test_patch_refuses_missing_object_or_field() -> None:
    with pytest.raises(YamlPatchError):
        patch_yaml_field(MANIFEST, "DestinationRule", "absent", "trafficPolicy.connectionPool.tcp.maxConnections", "1")
    with pytest.raises(YamlPatchError):
        patch_yaml_field(MANIFEST, "DestinationRule", "pool-target", "trafficPolicy.nope", "1")


class FakeGitHub:
    def __init__(self) -> None:
        self.calls: List[tuple[str, str]] = []
        self.prs: List[Dict[str, Any]] = []
        self.committed: Dict[str, str] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        assert request.headers["Authorization"] == "Bearer test-token"
        if method == "GET" and path.endswith("/pulls"):
            head = request.url.params.get("head", "")
            return httpx.Response(200, json=[p for p in self.prs if f"owner:{p['head']['ref']}" == head])
        if method == "GET" and "/contents/" in path:
            return httpx.Response(200, json={"sha": "filesha", "content": base64.b64encode(MANIFEST.encode()).decode()})
        if method == "GET" and "/git/ref/heads/" in path:
            return httpx.Response(200, json={"object": {"sha": "basesha"}})
        if method == "POST" and path.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if method == "PUT" and "/contents/" in path:
            body = json.loads(request.content)
            self.committed[body["branch"]] = base64.b64decode(body["content"]).decode()
            return httpx.Response(201, json={"commit": {"sha": "abc1234def"}})
        if method == "POST" and path.endswith("/pulls"):
            body = json.loads(request.content)
            pr = {"number": 7, "html_url": "https://github.com/owner/repo/pull/7", "state": "open",
                  "head": {"ref": body["head"], "sha": "abc1234def"}, "merged_at": None}
            self.prs.append(pr)
            return httpx.Response(201, json=pr)
        if method == "GET" and path.endswith("/pulls/7/commits"):
            return httpx.Response(200, json=[{"sha": "abc1234def", "html_url": "https://github.com/owner/repo/commit/abc1234def",
                                              "commit": {"message": "fix(mesh): set maxConnections 2 -> 200",
                                                         "author": {"name": "cha-bagan-agent", "date": "2026-12-05T03:00:00Z"}}}])
        if method == "GET" and path.endswith("/pulls/7/files"):
            return httpx.Response(200, json=[{"filename": "k8s/mesh.yaml", "status": "modified", "additions": 1, "deletions": 1,
                                              "patch": "@@ -9 +9 @@\n-        maxConnections: 2\n+        maxConnections: 200"}])
        if method == "GET" and path.endswith("/pulls/7"):
            return httpx.Response(200, json=self.prs[0])
        if method == "GET" and path.endswith("/commits/abc"):
            return httpx.Response(200, json={"sha": "abc", "html_url": "https://github.com/owner/repo/commit/abc",
                                             "commit": {"message": "tune pool", "author": {"name": "farhana", "date": "2026-12-05T02:01:00Z"}},
                                             "files": [{"filename": "k8s/mesh.yaml", "patch": "-        maxConnections: 200\n+        maxConnections: 2"}]})
        if method == "GET" and "/commits/" in path and path.endswith("/check-runs"):
            return httpx.Response(200, json={"check_runs": []})
        if method == "GET" and "/commits/" in path and path.endswith("/status"):
            return httpx.Response(200, json={"statuses": []})
        if method == "PATCH" and "/pulls/" in path:
            self.prs[0]["state"] = "closed"
            return httpx.Response(200, json=self.prs[0])
        return httpx.Response(404, json={"message": f"unexpected {method} {path}"})


def _adapter(fake: FakeGitHub) -> GitHubPullRequestRemediationAdapter:
    return GitHubPullRequestRemediationAdapter(
        repo="owner/repo",
        manifest_path="k8s/mesh.yaml",
        http_client=httpx.Client(transport=httpx.MockTransport(fake.handler)),
    )


def _action(key: str = "revert-pool-target-abc") -> RecoveryAction:
    return RecoveryAction(
        id="ACT-1",
        ladder_level=RecoveryLadderLevel.ROLL_BACK,
        action="open_revert_pr",
        target="DestinationRule/pool-target",
        idempotency_key=key,
        parameters={"field": "trafficPolicy.connectionPool.tcp.maxConnections", "to_value": "200", "commit_sha": "abc"},
        evidence_ids=["MET-1"],
    )


def test_opens_field_level_pr_and_replays_without_second_pr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    fake = FakeGitHub()
    adapter = _adapter(fake)

    first = adapter.execute_action(_action(), context={"incident_id": "INC-1"})
    assert first.succeeded and not first.replayed
    assert first.pr_url == "https://github.com/owner/repo/pull/7"
    branch = "chabagan/revert-pool-target-abc"
    assert "maxConnections: 200   # lowered in incident" in fake.committed[branch]
    assert "maxConnections: 50" in fake.committed[branch]  # other object untouched

    again = adapter.execute_action(_action(), context={"incident_id": "INC-1"})
    assert again.succeeded and again.replayed
    assert sum(1 for m, p in fake.calls if m == "POST" and p.endswith("/pulls")) == 1

    comp = adapter.compensate_action(_action())
    assert comp.succeeded and fake.prs[0]["state"] == "closed"


def test_missing_token_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    result = _adapter(FakeGitHub()).execute_action(_action())
    assert not result.succeeded
    assert "GITHUB_TOKEN" in result.message


def test_dry_run_builds_diff_without_writing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    fake = FakeGitHub()
    action = _action()
    action.dry_run = True
    result = _adapter(fake).execute_action(action)
    assert result.succeeded and result.dry_run
    assert "+ trafficPolicy.connectionPool.tcp.maxConnections: 200" in result.details["diff"]
    assert not any(m in ("POST", "PUT") for m, _ in fake.calls)


# --- Human-only, secret-code-gated merge endpoint ---------------------------------

from pathlib import Path  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app.adapters import FixedClock, build_runtime_container  # noqa: E402
from app.api.app import create_app  # noqa: E402

SRE = {"X-Actor-Role": "sre-oncall", "X-Actor-Id": "sre-bob"}


class _StubMergeAdapter:
    adapter_name = "gitops"

    def __init__(self) -> None:
        self.merges: List[str] = []

    def merge_pr(self, action: RecoveryAction, merged_for: str, reason: str) -> Dict[str, Any]:
        self.merges.append(merged_for)
        return {"merged": True, "pr_number": 9, "merge_commit_sha": "feedbee"}


def _executed_incident(tmp_path: Path) -> tuple[TestClient, Any, str, str]:
    container = build_runtime_container(
        db_url=f"sqlite:///{(tmp_path / 'm.db').as_posix()}", clock=FixedClock("2026-12-03T02:05:00+06:00")
    )
    client = TestClient(create_app(container=container))
    inc = client.post("/scenarios/A/run", params={"dataset": "corrected"}, headers=SRE).json()["incident"]
    plan, action = inc["plans"][0], inc["plans"][0]["actions"][0]
    client.post(f"/incidents/{inc['id']}/approvals", json={"decision": "approve", "plan_id": plan["id"], "action_id": action["id"]}, headers=SRE)
    client.post(
        f"/incidents/{inc['id']}/actions",
        json={"plan_id": plan["id"], "action_id": action["id"], "idempotency_key": action["idempotency_key"]},
        headers=SRE,
    )
    return client, container, inc["id"], action["id"]


def test_merge_disabled_without_configured_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MERGE_APPROVAL_CODE", raising=False)
    client, container, inc_id, act_id = _executed_incident(tmp_path)
    container.remediation = _StubMergeAdapter()
    resp = client.post(f"/incidents/{inc_id}/gitops/merge", json={"action_id": act_id, "code": "anything"}, headers=SRE)
    assert resp.status_code == 503
    assert container.remediation.merges == []


def test_wrong_code_refused_and_audited_right_code_merges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MERGE_APPROVAL_CODE", "tea-garden-42")
    client, container, inc_id, act_id = _executed_incident(tmp_path)
    stub = _StubMergeAdapter()
    container.remediation = stub

    bad = client.post(f"/incidents/{inc_id}/gitops/merge", json={"action_id": act_id, "code": "guess"}, headers=SRE)
    assert bad.status_code in (401, 403)
    assert stub.merges == []

    good = client.post(
        f"/incidents/{inc_id}/gitops/merge",
        json={"action_id": act_id, "code": "tea-garden-42", "reason": "reviewed diff"},
        headers=SRE,
    )
    assert good.status_code == 200, good.text
    assert good.json()["merged"] is True and stub.merges == ["sre-bob"]

    events = [e["event_type"] for e in client.get(f"/history/{inc_id}").json()["events"]]
    assert "gitops_merge_refused" in events and "gitops_pr_merged" in events
    assert "tea-garden-42" not in json.dumps(client.get(f"/history/{inc_id}").json())


def test_merge_locks_after_repeated_wrong_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MERGE_APPROVAL_CODE", "tea-garden-42")
    client, container, inc_id, act_id = _executed_incident(tmp_path)
    stub = _StubMergeAdapter()
    container.remediation = stub
    for _ in range(5):
        client.post(f"/incidents/{inc_id}/gitops/merge", json={"action_id": act_id, "code": "nope"}, headers=SRE)
    locked = client.post(f"/incidents/{inc_id}/gitops/merge", json={"action_id": act_id, "code": "tea-garden-42"}, headers=SRE)
    assert locked.status_code in (401, 403)
    assert stub.merges == []


def test_status_shows_the_blamed_commit_and_the_pushed_fix_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    fake = FakeGitHub()
    adapter = _adapter(fake)
    assert adapter.execute_action(_action(), context={"incident_id": "INC-1"}).succeeded

    status = adapter.sync_status(_action())
    assert status["pr_number"] == 7
    # the diff the agent built and the commit it pushed
    assert "+ trafficPolicy.connectionPool.tcp.maxConnections: 200" in status["agent_diff"]
    assert status["agent_commit_sha"] == "abc1234def"
    assert status["fix_commits"][0]["sha"] == "abc1234def"
    assert "+        maxConnections: 200" in status["fix_files"][0]["patch"]
    # the culprit commit the attribution named, with its real diff
    assert status["cause"]["author"] == "farhana"
    assert "+        maxConnections: 2" in status["cause"]["files"][0]["patch"]

    calls_before = len(fake.calls)
    adapter.sync_status(_action())
    code_calls = [p for _, p in fake.calls[calls_before:] if p.endswith(("/files", "/commits/abc"))]
    assert code_calls == [], "diffs are cached between polls"


def test_work_log_records_each_step_with_the_written_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    adapter = _adapter(FakeGitHub())
    adapter.execute_action(_action(), context={"incident_id": "INC-9"})
    events = adapter.progress_for("INC-9")
    assert [e["step"] for e in events] == ["start", "read", "write", "branch", "commit", "pr"]
    write = events[2]
    assert write["code"].endswith("maxConnections: 200")
    assert events[-1]["pr_url"] == "https://github.com/owner/repo/pull/7"
    assert adapter.progress_for("INC-other") == []
