"""Bad deploys through Git, the way they happen in real life.

"Deploy Bad Pool" no longer edits the running service. It opens a pull request on the mesh
config repository that lowers ledger-service's connection pool, waits for the repository's
required checks, and merges it through GitHub's merge API (branch protection still applies).
The GitOps controller then syncs the change to the mesh, exactly like a careless hotfix would.

Configuration (environment):
    GITHUB_TOKEN          token with contents + pull-request write on the repo (required)
    GITOPS_REPO           owner/name                      (default rxxeron/kolapata-pay)
    GITOPS_PATH           manifest path                   (default k8s/istio-mesh.yaml)
    GITOPS_BRANCH         base branch                     (default main)
    BAD_DEPLOY_TIMEOUT_S  how long to wait for checks     (default 600)
"""

from __future__ import annotations

import asyncio
import base64
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

API = "https://api.github.com"
REPO = os.environ.get("GITOPS_REPO", "rxxeron/kolapata-pay")
PATH = os.environ.get("GITOPS_PATH", "k8s/istio-mesh.yaml")
BASE = os.environ.get("GITOPS_BRANCH", "main")
TIMEOUT_S = float(os.environ.get("BAD_DEPLOY_TIMEOUT_S", "600"))
POLL_S = 10.0

_POOL_KEY = "maxConnections:"


def _find_pool_value(text: str, key: str = _POOL_KEY) -> Optional[Tuple[int, str, str, str]]:
    """Return (line_index, old_value, prefix, suffix) of the first `key` line, or None."""
    for i, line in enumerate(text.split("\n")):
        stripped = line.lstrip(" \t")
        if not stripped.startswith(key):
            continue
        value_part = stripped[len(key):].lstrip(" \t")
        digits = ""
        for ch in value_part:
            if not ch.isdigit():
                break
            digits += ch
        if digits:
            prefix = line[: len(line) - len(value_part)]
            return i, digits, prefix, value_part[len(digits):]
    return None


def _set_pool_value(text: str, new_value: int, key: str = _POOL_KEY) -> str:
    found = _find_pool_value(text, key)
    if found is None:
        return text
    i, _, prefix, suffix = found
    lines = text.split("\n")
    lines[i] = f"{prefix}{new_value}{suffix}"
    return "\n".join(lines)


def enabled() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN")) and os.environ.get("KOLAPATA_DEPLOY_VIA_GIT", "true").lower() != "false"


class DeployState:
    def __init__(self) -> None:
        self.active = False
        self.steps: List[Dict[str, Any]] = []
        self.pr_number: Optional[int] = None
        self.pr_url: Optional[str] = None
        self.merged = False
        self.error: Optional[str] = None
        self.started_at: Optional[str] = None

    def step(self, text: str) -> None:
        self.steps.append({"at": datetime.now(timezone.utc).isoformat(), "text": text})
        print(f"[bad-deploy] {text}", flush=True)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "mode": "gitops",
            "active": self.active,
            "pr_number": self.pr_number,
            "pr_url": self.pr_url,
            "merged": self.merged,
            "error": self.error,
            "started_at": self.started_at,
            "steps": list(self.steps),
        }


STATE = DeployState()


def _headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN', '')}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


# Realistic bad changes an engineer might push. Nothing here tells CHA-BAGAN what changed:
# it must find the commit, the field and the right value on its own from telemetry and Git.
FAULTS: Dict[str, Dict[str, Any]] = {
    "pool": {"key": "maxConnections:", "value": 2, "branch": "bad-pool",
             "message": "hotfix: cap ledger maxConnections {old} -> {new}"},
    "outlier": {"key": "consecutive5xxErrors:", "value": 1, "branch": "eject-faster",
                "message": "tune: eject ledger hosts on the first 5xx (consecutive5xxErrors {old} -> {new})"},
}


async def run_bad_deploy(new_value: int = 2, fault: str = "pool") -> None:
    """Open a PR with a bad mesh change, wait for required checks, merge it."""
    spec = FAULTS[fault]
    key = spec["key"]
    if fault != "pool":
        new_value = int(spec["value"])
    STATE.__init__()
    STATE.active = True
    STATE.started_at = datetime.now(timezone.utc).isoformat()
    branch = f"demo/{spec['branch']}-{int(time.time())}"
    try:
        async with httpx.AsyncClient(base_url=API, headers=_headers(), timeout=20.0) as gh:
            f = await gh.get(f"/repos/{REPO}/contents/{PATH}", params={"ref": BASE})
            f.raise_for_status()
            body = f.json()
            text = base64.b64decode(body["content"]).decode("utf-8")
            found = _find_pool_value(text, key)
            if found is None:
                raise RuntimeError(f"{key.rstrip(':')} not found in {PATH}")
            old_value = found[1]
            if old_value == str(new_value):
                STATE.step(f"{PATH} already has {key} {new_value}; nothing to deploy")
                return
            patched = _set_pool_value(text, new_value, key)

            ref = await gh.get(f"/repos/{REPO}/git/ref/heads/{BASE}")
            ref.raise_for_status()
            (await gh.post(f"/repos/{REPO}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": ref.json()["object"]["sha"]})).raise_for_status()
            message = spec["message"].format(old=old_value, new=new_value)
            (
                await gh.put(
                    f"/repos/{REPO}/contents/{PATH}",
                    json={
                        "message": message,
                        "content": base64.b64encode(patched.encode()).decode(),
                        "sha": body["sha"],
                        "branch": branch,
                    },
                )
            ).raise_for_status()
            STATE.step(f"Committed '{message}' on {branch}")

            pr = await gh.post(
                f"/repos/{REPO}/pulls",
                json={"title": message, "head": branch, "base": BASE, "body": "Demo bad deploy from the Kolapata Pay console."},
            )
            pr.raise_for_status()
            STATE.pr_number = pr.json()["number"]
            STATE.pr_url = pr.json()["html_url"]
            STATE.step(f"Opened PR #{STATE.pr_number}; waiting for required checks")

            deadline = time.monotonic() + TIMEOUT_S
            while time.monotonic() < deadline:
                merge = await gh.put(
                    f"/repos/{REPO}/pulls/{STATE.pr_number}/merge",
                    json={"merge_method": "merge", "commit_title": f"Merge pull request #{STATE.pr_number}: {message}"},
                )
                if merge.status_code == 200:
                    STATE.merged = True
                    STATE.step(f"Merged PR #{STATE.pr_number} ({merge.json().get('sha', '')[:7]}); GitOps controller will sync it")
                    return
                if merge.status_code not in (405, 409, 422):
                    merge.raise_for_status()
                await asyncio.sleep(POLL_S)
            raise RuntimeError(f"checks did not pass within {int(TIMEOUT_S)} s; PR #{STATE.pr_number} left open")
    except Exception as exc:  # surface on the page, never crash the gateway
        STATE.error = f"{type(exc).__name__}: {exc}"
        STATE.step(f"Failed: {STATE.error}")
    finally:
        STATE.active = False
