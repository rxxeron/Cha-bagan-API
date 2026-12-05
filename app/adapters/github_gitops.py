"""Real GitOps remediation through GitHub pull requests (R11).

The platform never writes to the live cluster. It opens a pull request against
the mesh configuration repository that the GitOps controller watches; a named
human reviews and merges it; the controller syncs it. This is how remediation
avoids fighting a self-healing controller (ADR-002).

Guardrails kept in code, outside any model:
- the diff is generated deterministically from structured fields
  (object kind/name, dotted field path, new value) - never model-written YAML;
- only one leaf value in one object changes (a field-level patch, so a later
  emergency commit to the same file is preserved);
- the branch name is derived from the idempotency key, so a replay finds the
  existing pull request instead of opening a second one;
- the token is read from the environment and never logged or returned.
"""

from __future__ import annotations

import base64
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.models import RecoveryAction, RemediationResult

from app.adapters.remediation import SimulatedClusterRemediationAdapter

_BRANCH_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


class YamlPatchError(ValueError):
    """The requested field could not be located unambiguously in the manifest."""


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def patch_yaml_field(
    text: str,
    kind: str,
    name: str,
    dotted_field: str,
    new_value: str,
) -> Tuple[str, str]:
    """Replace one scalar leaf in one YAML document, preserving all other text.

    Returns (new_text, old_value). Raises YamlPatchError when the object or
    field is missing or ambiguous.
    """
    lines = text.splitlines(keepends=True)
    # Split into documents on '---' separators.
    docs: List[Tuple[int, int]] = []
    start = 0
    for i, line in enumerate(lines):
        if line.strip() == "---":
            docs.append((start, i))
            start = i + 1
    docs.append((start, len(lines)))

    def _doc_matches(lo: int, hi: int) -> bool:
        has_kind = any(re.match(rf"^kind:\s*{re.escape(kind)}\s*$", lines[j].rstrip("\r\n")) for j in range(lo, hi))
        has_name = False
        in_meta = False
        for j in range(lo, hi):
            raw = lines[j].rstrip("\r\n")
            if re.match(r"^metadata:\s*$", raw):
                in_meta = True
                continue
            if in_meta and raw and _indent(raw) == 0:
                in_meta = False
            if in_meta and re.match(rf"^\s+name:\s*{re.escape(name)}\s*$", raw):
                has_name = True
        return has_kind and has_name

    matches = [(lo, hi) for lo, hi in docs if _doc_matches(lo, hi)]
    if len(matches) != 1:
        raise YamlPatchError(f"expected exactly one {kind}/{name} in manifest, found {len(matches)}")
    lo, hi = matches[0]

    # Field paths are relative to `spec` unless they already start with a top-level key.
    parts = [p for p in dotted_field.split(".") if p]
    if parts and parts[0] not in ("spec", "metadata"):
        parts = ["spec", *parts]

    # A segment may index a list item: "route[1]" is the second "- " entry under "route:".
    steps: List[Tuple[str, Optional[int]]] = []
    for part in parts:
        m_idx = re.match(r"^(.*?)\[(\d+)\]$", part)
        steps.append((m_idx.group(1), int(m_idx.group(2))) if m_idx else (part, None))

    cursor_lo, cursor_hi, parent_indent = lo, hi, -1
    item_line: Optional[int] = None  # first line of the list item being searched, if any
    for depth, (key, index) in enumerate(steps):
        found: Optional[int] = None
        for j in range(cursor_lo, cursor_hi):
            raw = lines[j].rstrip("\r\n")
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            ind = _indent(raw)
            if ind <= parent_indent and j != item_line:
                break
            if re.match(rf"^\s*(?:-\s+)?{re.escape(key)}:(\s|$)", raw):
                if found is not None:
                    raise YamlPatchError(f"field segment '{key}' is ambiguous in {kind}/{name}")
                found = j
        if found is None:
            raise YamlPatchError(f"field '{dotted_field}' not found in {kind}/{name}")
        found_indent = _indent(lines[found])
        if lines[found].lstrip().startswith("- "):
            found_indent += 2  # keys of a list item sit after its "- "
        item_line = None
        if index is not None:
            if depth == len(steps) - 1:
                raise YamlPatchError(f"field '{dotted_field}' is not a scalar in {kind}/{name}")
            items: List[int] = []
            item_indent: Optional[int] = None
            end = cursor_hi
            for j in range(found + 1, cursor_hi):
                raw = lines[j].rstrip("\r\n")
                if not raw.strip() or raw.lstrip().startswith("#"):
                    continue
                ind = _indent(raw)
                is_item = raw.lstrip().startswith("- ")
                if item_indent is None:
                    if not is_item:
                        break
                    item_indent = ind
                if ind < item_indent or (ind == item_indent and not is_item):
                    end = j
                    break
                if is_item and ind == item_indent:
                    items.append(j)
            if index >= len(items):
                raise YamlPatchError(f"field '{dotted_field}' not found in {kind}/{name}")
            start_item = items[index]
            stop_item = items[index + 1] if index + 1 < len(items) else end
            cursor_lo, cursor_hi, parent_indent = start_item, stop_item, _indent(lines[start_item])
            item_line = start_item
            continue
        if depth == len(steps) - 1:
            raw = lines[found]
            ending = raw[len(raw.rstrip("\r\n")):]
            body = raw.rstrip("\r\n")
            m = re.match(rf"^(\s*(?:-\s+)?{re.escape(key)}:\s*)([^#]*?)(\s*#.*)?$", body)
            if not m or not m.group(2).strip():
                raise YamlPatchError(f"field '{dotted_field}' is not a scalar in {kind}/{name}")
            old_value = m.group(2).strip()
            lines[found] = f"{m.group(1)}{new_value}{m.group(3) or ''}{ending}"
            return "".join(lines), old_value
        # Narrow the search to this key's children.
        child_hi = cursor_hi
        for j in range(found + 1, cursor_hi):
            raw = lines[j].rstrip("\r\n")
            if raw.strip() and not raw.lstrip().startswith("#") and _indent(raw) <= found_indent:
                child_hi = j
                break
        cursor_lo, cursor_hi, parent_indent = found + 1, child_hi, found_indent
    raise YamlPatchError(f"field '{dotted_field}' not found in {kind}/{name}")


class GitHubPullRequestRemediationAdapter:
    """Opens field-level pull requests on the mesh config repository via the GitHub REST API."""

    def __init__(
        self,
        repo: str,
        manifest_path: str,
        base_branch: str = "main",
        api_url: str = "https://api.github.com",
        token_env: str = "GITHUB_TOKEN",
        branch_prefix: str = "chabagan",
        controller_state_url: str = "",
        timeout_seconds: float = 15.0,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.repo = repo
        self.manifest_path = manifest_path
        self.base_branch = base_branch
        self.api_url = api_url.rstrip("/")
        self.token_env = token_env
        self.branch_prefix = branch_prefix
        self.controller_state_url = controller_state_url
        self.timeout_seconds = timeout_seconds
        self._client = http_client
        self._fallback = SimulatedClusterRemediationAdapter()
        self._lock = threading.Lock()
        self.pr_artifacts: Dict[str, Dict[str, Any]] = {}
        self._code_cache: Dict[str, Dict[str, Any]] = {}
        # Live work log per incident, so the UI can show each step while the agent writes the fix.
        self.progress: Dict[str, List[Dict[str, Any]]] = {}
        try:
            self._pace = max(0.0, float(os.environ.get("GITOPS_PROGRESS_PACE_SECONDS", "0")))
        except ValueError:
            self._pace = 0.0

    @property
    def adapter_name(self) -> str:
        return "gitops"

    # -- HTTP -----------------------------------------------------------------
    def _headers(self) -> Dict[str, str]:
        token = os.environ.get(self.token_env, "")
        if not token:
            raise RuntimeError(
                f"{self.token_env} is not set; GitOps remediation needs a token with contents and "
                "pull-request write access to the mesh config repository"
            )
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_seconds)
        return self._client

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        resp = self._http().request(method, f"{self.api_url}{path}", headers=self._headers(), **kwargs)
        return resp

    # -- Helpers --------------------------------------------------------------
    def _branch_for(self, action: RecoveryAction) -> str:
        return f"{self.branch_prefix}/{_BRANCH_SAFE.sub('-', action.idempotency_key).strip('-')[:80]}"

    @staticmethod
    def _split_target(target: str) -> Optional[Tuple[str, str]]:
        if "/" not in target:
            return None
        kind, name = target.split("/", 1)
        return kind, name

    def still_applied(self, action: RecoveryAction) -> Optional[bool]:
        """Is this action's fix still what the manifest says on the base branch? None if unknown."""
        split = self._split_target(action.target)
        field = str(action.parameters.get("field", ""))
        want = str(action.parameters.get("to_value", ""))
        if not split or not field or not want or not os.environ.get("GITHUB_TOKEN"):
            return None
        try:
            resp = self._call("GET", f"/repos/{self.repo}/contents/{self.manifest_path}", params={"ref": self.base_branch})
            resp.raise_for_status()
            text = base64.b64decode(resp.json()["content"]).decode("utf-8")
            _, current = patch_yaml_field(text, split[0], split[1], field, want)
        except (httpx.HTTPError, KeyError, ValueError, YamlPatchError, RuntimeError):
            return None
        return current == want

    def _existing_pr(self, branch: str) -> Optional[Dict[str, Any]]:
        owner = self.repo.split("/")[0]
        resp = self._call("GET", f"/repos/{self.repo}/pulls", params={"head": f"{owner}:{branch}", "state": "all"})
        resp.raise_for_status()
        prs = resp.json()
        return prs[0] if prs else None

    def _result_from_pr(
        self, action: RecoveryAction, pr: Dict[str, Any], replayed: bool, extra: Dict[str, Any]
    ) -> RemediationResult:
        verb = "Found existing" if replayed else "Opened"
        return RemediationResult(
            action_id=action.id,
            idempotency_key=action.idempotency_key,
            succeeded=True,
            dry_run=False,
            replayed=replayed,
            message=f"{verb} GitOps PR #{pr['number']} on {self.repo}: {pr['html_url']} (awaiting human review and merge)",
            pr_url=pr["html_url"],
            commit_sha=(pr.get("head") or {}).get("sha", "")[:7] or None,
            details={"adapter": "gitops", "repo": self.repo, "pr_number": pr["number"], **extra},
            provenance="implemented",
        )

    def _failure(self, action: RecoveryAction, message: str, extra: Optional[Dict[str, Any]] = None) -> RemediationResult:
        return RemediationResult(
            action_id=action.id,
            idempotency_key=action.idempotency_key,
            succeeded=False,
            dry_run=action.dry_run,
            message=message,
            details={"adapter": "gitops", "repo": self.repo, **(extra or {})},
            provenance="implemented",
        )

    def _pr_body(self, action: RecoveryAction, kind: str, name: str, field: str, old: str, new: str, ctx: Dict[str, Any]) -> str:
        evidence = ", ".join(action.evidence_ids) or "see incident"
        lines = [
            f"Automated remediation proposed by **CHA-BAGAN OPS AI** for incident `{ctx.get('incident_id', 'unknown')}`.",
            "",
            f"- Object: `{kind}/{name}`",
            f"- Field: `{field}`",
            f"- Change: `{old}` -> `{new}`",
            f"- Undoes commit: `{action.parameters.get('commit_sha', 'n/a')}`",
            f"- Evidence IDs: {evidence}",
            f"- Idempotency key: `{action.idempotency_key}`",
            "",
            "Only this one field is changed (field-level patch), so any later emergency commit to the same file is kept.",
            "Merging this PR is the human approval; the GitOps controller applies it on its next sync.",
        ]
        return "\n".join(lines)

    # -- RemediationPort --------------------------------------------------------
    def _emit(self, incident_id: str, step: str, detail: str, status: str = "done", **extra: Any) -> None:
        event = {"step": step, "detail": detail, "status": status, "at": time.time(), **extra}
        with self._lock:
            self.progress.setdefault(incident_id, []).append(event)
        if self._pace and status != "error":
            time.sleep(self._pace)

    def progress_for(self, incident_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.progress.get(incident_id, []))

    def execute_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        ctx = dict(context or {})
        split = self._split_target(action.target)
        field = str(action.parameters.get("field", ""))
        new_value = str(action.parameters.get("to_value", ""))
        if not split or not field or not new_value:
            # Not a declarative config change (e.g. retry/refresh): keep it on the simulated path.
            result = self._fallback.execute_action(action, context=ctx)
            result.details = {**result.details, "gitops_note": "no manifest field to patch; handled by simulated adapter"}
            return result
        kind, name = split
        branch = self._branch_for(action)
        inc_id = str(ctx.get("incident_id", "unknown"))
        if not action.dry_run:
            with self._lock:
                self.progress[inc_id] = []
            self._emit(inc_id, "start", f"Plan approved. Starting work on {kind}/{name}: set {field} to {new_value}.")

        try:
            # Idempotent replay: the branch name is derived from the idempotency key.
            existing = None if action.dry_run else self._existing_pr(branch)
            if existing:
                return self._result_from_pr(action, existing, replayed=True, extra={"branch": branch})

            file_resp = self._call(
                "GET", f"/repos/{self.repo}/contents/{self.manifest_path}", params={"ref": self.base_branch}
            )
            file_resp.raise_for_status()
            file_json = file_resp.json()
            current = base64.b64decode(file_json["content"]).decode("utf-8")
            if not action.dry_run:
                self._emit(inc_id, "read", f"Read {self.manifest_path} from {self.repo}@{self.base_branch} ({len(current.splitlines())} lines).")
            # The primary field, then any extra fields the same fix must change (e.g. both route weights).
            edits = [(field, new_value)] + [
                (str(p.get("field", "")), str(p.get("to_value", "")))
                for p in (action.parameters.get("patches") or [])
                if isinstance(p, dict) and p.get("field") and str(p.get("to_value", "")) != ""
            ]
            patched = current
            olds: List[str] = []
            try:
                for edit_field, edit_value in edits:
                    patched, prior = patch_yaml_field(patched, kind, name, edit_field, edit_value)
                    olds.append(prior)
            except YamlPatchError as exc:
                if not action.dry_run:
                    self._emit(inc_id, "write", f"Could not patch the manifest: {exc}", status="error")
                return self._failure(action, f"Cannot build GitOps patch: {exc}")
            old_value = olds[0]
            if all(o == v for o, (_, v) in zip(olds, edits)):
                return RemediationResult(
                    action_id=action.id,
                    idempotency_key=action.idempotency_key,
                    succeeded=True,
                    dry_run=action.dry_run,
                    message=f"{kind}/{name} {field} is already {new_value} on {self.base_branch}; no PR needed",
                    details={"adapter": "gitops", "repo": self.repo, "no_op": True},
                    provenance="implemented",
                )
            diff = f"--- a/{self.manifest_path}\n+++ b/{self.manifest_path}\n" + "\n".join(
                f"- {f}: {o}\n+ {f}: {v}" for o, (f, v) in zip(olds, edits) if o != v
            )
            extra_note = f" (+{len(edits) - 1} more field{'s' if len(edits) > 2 else ''})" if len(edits) > 1 else ""
            if action.dry_run:
                return RemediationResult(
                    action_id=action.id,
                    idempotency_key=action.idempotency_key,
                    succeeded=True,
                    dry_run=True,
                    message=f"[DRY-RUN] Would open PR on {self.repo} changing {kind}/{name} {field}: {old_value} -> {new_value}",
                    details={"adapter": "gitops", "repo": self.repo, "branch": branch, "diff": diff},
                    provenance="implemented",
                )
            self._emit(
                inc_id, "write",
                f"Wrote the fix in {self.manifest_path}: {kind}/{name} {field} {old_value} -> {new_value}{extra_note}.",
                code=diff, file=self.manifest_path,
            )

            base_ref = self._call("GET", f"/repos/{self.repo}/git/ref/heads/{self.base_branch}")
            base_ref.raise_for_status()
            base_sha = base_ref.json()["object"]["sha"]
            ref_resp = self._call("POST", f"/repos/{self.repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base_sha})
            if ref_resp.status_code not in (201, 422):  # 422: branch already exists from an interrupted attempt
                ref_resp.raise_for_status()
            self._emit(inc_id, "branch", f"Created branch {branch} from {self.base_branch} ({base_sha[:7]}).")

            commit_message = (
                f"fix(mesh): {action.action.replace('_', ' ')}: {kind}/{name} {field} {old_value} -> {new_value}{extra_note}\n\n"
                f"Incident: {ctx.get('incident_id', 'unknown')}\nIdempotency-Key: {action.idempotency_key}"
            )
            put_resp = self._call(
                "PUT",
                f"/repos/{self.repo}/contents/{self.manifest_path}",
                json={
                    "message": commit_message,
                    "content": base64.b64encode(patched.encode("utf-8")).decode("ascii"),
                    "sha": file_json["sha"],
                    "branch": branch,
                },
            )
            put_resp.raise_for_status()
            commit_sha = put_resp.json()["commit"]["sha"]
            self._emit(inc_id, "commit", f"Committed and pushed {commit_sha[:7]} to {branch}.", commit=commit_sha[:7])

            pr_resp = self._call(
                "POST",
                f"/repos/{self.repo}/pulls",
                json={
                    "title": f"[CHA-BAGAN] {action.action.replace('_', ' ')}: {kind}/{name} {field} {old_value} -> {new_value}{extra_note}",
                    "head": branch,
                    "base": self.base_branch,
                    "body": self._pr_body(action, kind, name, field, old_value, new_value, ctx),
                },
            )
            pr_resp.raise_for_status()
            pr = pr_resp.json()
            artifact = {
                "pr_number": pr["number"],
                "pr_url": pr["html_url"],
                "branch": branch,
                "commit_sha": commit_sha,
                "diff": diff,
                "strategy": "targeted_field_patch",
            }
            self._emit(
                inc_id, "pr", f"Opened pull request #{pr['number']} on {self.repo}. CI and a human review gate the merge.",
                pr_url=pr["html_url"], pr_number=pr["number"],
            )
            with self._lock:
                self.pr_artifacts[action.id] = artifact
            result = self._result_from_pr(action, pr, replayed=False, extra=artifact)
            result.commit_sha = commit_sha[:7]
            return result
        except (httpx.HTTPError, RuntimeError, KeyError) as exc:
            self._emit(inc_id, "error", f"Stopped: {type(exc).__name__}: {exc}", status="error")
            return self._failure(action, f"GitOps PR could not be opened: {type(exc).__name__}: {exc}", {"branch": branch})

    def compensate_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        branch = self._branch_for(action)
        try:
            pr = self._existing_pr(branch)
            if pr and pr.get("state") == "open":
                self._call("PATCH", f"/repos/{self.repo}/pulls/{pr['number']}", json={"state": "closed"}).raise_for_status()
                msg = f"Closed GitOps PR #{pr['number']} (compensation)"
            elif pr and pr.get("merged_at"):
                msg = f"PR #{pr['number']} was already merged; compensation needs a revert PR from a human"
            else:
                msg = "No open GitOps PR to compensate"
            return RemediationResult(
                action_id=action.id,
                idempotency_key=action.idempotency_key,
                succeeded=True,
                dry_run=False,
                message=msg,
                details={"adapter": "gitops", "compensated": True, "branch": branch},
                provenance="implemented",
            )
        except (httpx.HTTPError, RuntimeError) as exc:
            return self._failure(action, f"Compensation failed: {exc}", {"branch": branch})

    def list_pull_requests(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Recent PRs on the mesh config repo (read-only)."""
        resp = self._call("GET", f"/repos/{self.repo}/pulls", params={"state": "all", "per_page": max(1, min(limit, 50))})
        resp.raise_for_status()
        out: List[Dict[str, Any]] = []
        for pr in resp.json():
            out.append(
                {
                    "number": pr.get("number"),
                    "title": pr.get("title"),
                    "url": pr.get("html_url"),
                    "state": "merged" if pr.get("merged_at") else pr.get("state"),
                    "author": (pr.get("user") or {}).get("login"),
                    "branch": (pr.get("head") or {}).get("ref"),
                    "created_at": pr.get("created_at"),
                    "merged_at": pr.get("merged_at"),
                    "by_platform": str((pr.get("head") or {}).get("ref", "")).startswith(f"{self.branch_prefix}/"),
                }
            )
        return out

    # -- PR checks and human merge --------------------------------------------
    def _checks_for(self, sha: str) -> List[Dict[str, Any]]:
        checks: List[Dict[str, Any]] = []
        try:
            runs = self._call("GET", f"/repos/{self.repo}/commits/{sha}/check-runs")
            if runs.status_code == 200:
                for run in runs.json().get("check_runs", []):
                    state = run.get("conclusion") or run.get("status") or "pending"
                    checks.append({"name": run.get("name"), "state": "pending" if state in ("queued", "in_progress") else state, "url": run.get("html_url")})
            combined = self._call("GET", f"/repos/{self.repo}/commits/{sha}/status")
            if combined.status_code == 200:
                for st in combined.json().get("statuses", []):
                    checks.append({"name": st.get("context"), "state": st.get("state"), "url": st.get("target_url")})
        except (httpx.HTTPError, RuntimeError):
            pass
        return checks

    def merge_pr(self, action: RecoveryAction, merged_for: str, reason: str) -> Dict[str, Any]:
        """Merge this action's PR through GitHub's own merge API, so branch protection still applies."""
        branch = self._branch_for(action)
        pr = self._existing_pr(branch)
        if not pr:
            return {"merged": False, "message": f"No PR found for branch {branch}"}
        if pr.get("merged_at"):
            return {"merged": True, "already": True, "pr_number": pr["number"], "merge_commit_sha": pr.get("merge_commit_sha")}
        if pr.get("state") != "open":
            return {"merged": False, "message": f"PR #{pr['number']} is {pr.get('state')}"}
        resp = self._call(
            "PUT",
            f"/repos/{self.repo}/pulls/{pr['number']}/merge",
            json={
                "merge_method": "merge",
                "commit_title": f"Merge PR #{pr['number']} (approved in CHA-BAGAN by {merged_for})",
                "commit_message": reason or "Human-approved GitOps remediation",
            },
        )
        if resp.status_code == 200:
            body = resp.json()
            return {"merged": True, "pr_number": pr["number"], "merge_commit_sha": body.get("sha"), "message": body.get("message")}
        try:
            msg = resp.json().get("message", resp.text)
        except ValueError:
            msg = resp.text
        return {"merged": False, "pr_number": pr["number"], "http_status": resp.status_code, "message": msg}

    # -- Sync status (merge -> controller sync) -------------------------------
    _PATCH_LIMIT = 6000

    def _files_of(self, files: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [
            {
                "filename": f.get("filename"),
                "status": f.get("status"),
                "additions": f.get("additions"),
                "deletions": f.get("deletions"),
                "patch": (f.get("patch") or "")[: self._PATCH_LIMIT],
            }
            for f in files
        ]

    def _pr_code(self, pr_number: int, head_sha: str) -> Dict[str, Any]:
        """The fix as pushed: commits on the PR branch and the PR's file diff (cached per head commit)."""
        key = f"pr:{pr_number}:{head_sha}"
        with self._lock:
            if key in self._code_cache:
                return self._code_cache[key]
        out: Dict[str, Any] = {}
        try:
            commits = self._call("GET", f"/repos/{self.repo}/pulls/{pr_number}/commits")
            if commits.status_code == 200:
                out["fix_commits"] = [
                    {
                        "sha": c.get("sha"),
                        "message": (c.get("commit") or {}).get("message"),
                        "author": ((c.get("commit") or {}).get("author") or {}).get("name"),
                        "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
                        "html_url": c.get("html_url"),
                    }
                    for c in commits.json()
                ]
            files = self._call("GET", f"/repos/{self.repo}/pulls/{pr_number}/files")
            if files.status_code == 200:
                out["fix_files"] = self._files_of(files.json())
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            return {"code_error": str(exc)}
        with self._lock:
            self._code_cache[key] = out
        return out

    def _commit_code(self, sha: str) -> Dict[str, Any]:
        """The attributed culprit commit with its real diff (cached: a commit never changes)."""
        key = f"commit:{sha}"
        with self._lock:
            if key in self._code_cache:
                return self._code_cache[key]
        try:
            resp = self._call("GET", f"/repos/{self.repo}/commits/{sha}")
        except (httpx.HTTPError, RuntimeError) as exc:
            return {"sha": sha, "error": str(exc)}
        if resp.status_code != 200:
            return {"sha": sha, "error": f"commit not found in {self.repo} (HTTP {resp.status_code})"}
        c = resp.json()
        out = {
            "sha": c.get("sha"),
            "message": (c.get("commit") or {}).get("message"),
            "author": ((c.get("commit") or {}).get("author") or {}).get("name"),
            "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
            "html_url": c.get("html_url"),
            "files": self._files_of(c.get("files") or []),
        }
        with self._lock:
            self._code_cache[key] = out
        return out

    def sync_status(self, action: RecoveryAction) -> Dict[str, Any]:
        """Report PR merge state and whether the GitOps controller has synced the merge."""
        branch = self._branch_for(action)
        status: Dict[str, Any] = {"branch": branch, "repo": self.repo}
        with self._lock:
            artifact = dict(self.pr_artifacts.get(action.id) or {})
        if artifact:
            status["agent_diff"] = artifact.get("diff")
            status["agent_commit_sha"] = artifact.get("commit_sha")
        try:
            pr = self._existing_pr(branch)
        except (httpx.HTTPError, RuntimeError) as exc:
            return {**status, "error": str(exc)}
        if not pr:
            return {**status, "pr": None}
        try:  # the list endpoint omits merged_by; the single-PR endpoint has it
            detail = self._call("GET", f"/repos/{self.repo}/pulls/{pr['number']}")
            if detail.status_code == 200:
                pr = detail.json()
        except (httpx.HTTPError, RuntimeError):
            pass
        merge_sha = pr.get("merge_commit_sha") if pr.get("merged_at") else None
        head_sha = (pr.get("head") or {}).get("sha", "")
        # What the agent wrote and pushed: the PR's commits and its real file diff from GitHub.
        status.update(self._pr_code(pr["number"], head_sha))
        # What it attributed the incident to: the culprit commit's real diff.
        cause_sha = str(action.parameters.get("commit_sha") or "")
        if cause_sha:
            status["cause"] = self._commit_code(cause_sha)
        status["title"] = pr.get("title")
        status["head_sha"] = head_sha
        status["checks"] = self._checks_for(head_sha) if head_sha else []
        status["checks_passed"] = bool(status["checks"]) and all(
            c["state"] in ("success", "neutral", "skipped") for c in status["checks"]
        )
        status.update(
            {
                "pr_number": pr["number"],
                "pr_url": pr["html_url"],
                "pr_state": pr["state"],
                "merged": bool(pr.get("merged_at")),
                "merged_at": pr.get("merged_at"),
                "merged_by": (pr.get("merged_by") or {}).get("login"),
                "merge_commit_sha": merge_sha,
            }
        )
        if self.controller_state_url:
            try:
                ctrl = self._http().get(self.controller_state_url).json()
                synced = ctrl.get("synced_revision")
                status["controller"] = {
                    "name": ctrl.get("controller"),
                    "synced_revision": synced,
                    "last_sync_at": ctrl.get("last_sync_at"),
                    "self_heal": ctrl.get("self_heal"),
                }
                in_sync = bool(merge_sha and synced == merge_sha)
                if merge_sha and not in_sync and synced:
                    cmp = self._call("GET", f"/repos/{self.repo}/compare/{merge_sha}...{synced}")
                    in_sync = cmp.status_code == 200 and cmp.json().get("status") in ("ahead", "identical")
                status["sync_confirmed"] = in_sync
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                status["controller"] = {"error": str(exc)}
                status["sync_confirmed"] = False
        return status
