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
