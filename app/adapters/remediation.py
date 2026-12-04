"""Remediation adapters implementing `app.core.ports.RemediationPort`.

1. `SimulatedClusterRemediationAdapter` (`adapter_name="simulated"`):
   - Dry-run support, simulated rollback/quarantine/load-shedding.
   - Self-heal controller conflict detection (Scenario G, Flux slow revert).
   - Failed remediation simulation (Scenario H).
   - Reverse Saga compensation (`compensate_action`).

2. `GitPRRemediationAdapter` (`adapter_name="git_pr"`):
   - Generates deterministic revert or targeted field-patch PR artifacts
     (handling R11 revert conflicts with later EMERGENCY- commits & sync windows).
   - Supports reverse compensation PR (`compensate_action`).
"""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.models import (
    ChangeRecord,
    RecoveryAction,
    RecoveryLadderLevel,
    RemediationResult,
)


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _has_active_deny_sync_window(context: Dict[str, Any]) -> bool:
    for win in context.get("sync_windows") or []:
        if isinstance(win, dict):
            if str(win.get("kind", "")).lower() == "deny" and bool(win.get("active", False)):
                return True
        elif getattr(win, "kind", "") == "deny" and getattr(win, "active", False):
            return True
    return False


def _find_fighting_controller(action: RecoveryAction, context: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the first active self-heal controller that would overwrite an out-of-band patch."""
    if action.action == "open_revert_pr":
        return None
    if _has_active_deny_sync_window(context):
        return None

    target_lower = action.target.lower()
    path_hint = str(action.parameters.get("path", "")).lower()

    for ctrl in context.get("controllers") or []:
        if not isinstance(ctrl, dict):
            continue
        self_heal = bool(ctrl.get("self_heal", False))
        auto_sync = bool(ctrl.get("auto_sync", True))
        if not (self_heal and auto_sync):
            continue
        ctrl_path = str(ctrl.get("path", "")).lower()
        if not ctrl_path or ctrl_path in path_hint or "destinationrule" in target_lower or "mesh" in ctrl_path:
            return ctrl
    return None


class SimulatedClusterRemediationAdapter:
    """In-memory simulated cluster remediation adapter with self-heal & failure simulation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.cluster_state: Dict[str, Dict[str, Any]] = {}
        self.execution_log: List[Dict[str, Any]] = []

    @property
    def adapter_name(self) -> str:
        return "simulated"

    def execute_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        ctx = dict(context or {})
        now_iso = datetime.now(timezone.utc).isoformat()

        if action.dry_run:
            return RemediationResult(
                action_id=action.id,
                idempotency_key=action.idempotency_key,
                succeeded=True,
                dry_run=True,
                message=(
                    f"[DRY-RUN] Would execute '{action.action}' ({action.ladder_level.value}) "
                    f"on {action.target} with params={action.parameters}"
                ),
                details={"dry_run": True, "timestamp": now_iso, "parameters": dict(action.parameters)},
            )

        # Check Scenario G / Flux slow self-heal controller conflict on out-of-band changes
        fighting_ctrl = _find_fighting_controller(action, ctx)
        if fighting_ctrl is not None:
            ctrl_name = str(fighting_ctrl.get("name", "gitops-controller"))
            interval = fighting_ctrl.get("revert_within_seconds") or fighting_ctrl.get("interval_seconds", 180)
            return RemediationResult(
                action_id=action.id,
                idempotency_key=action.idempotency_key,
                succeeded=False,
                dry_run=False,
                reverted_by_controller=True,
                message=(
                    f"Out-of-band patch on {action.target} was reverted by self-healing controller "
                    f"'{ctrl_name}' within {interval}s; use GitOps PR instead."
                ),
                details={
                    "controller": ctrl_name,
                    "revert_within_seconds": interval,
                    "reverted_by_controller": True,
                    "timestamp": now_iso,
                },
            )

        # Check Scenario H failed remediation simulation
        rem_attempt = ctx.get("remediation_attempt")
        simulate_failure = bool(action.parameters.get("simulate_failure", False))
        if isinstance(rem_attempt, dict):
            note_lower = str(rem_attempt.get("note", "")).lower()
            if (
                rem_attempt.get("outcome") in ("failed", "failure", "unverified")
                or rem_attempt.get("succeeded") is False
                or rem_attempt.get("will_fail") is True
                or str(rem_attempt.get("applied_value", "")) == "0"
                or "broken" in note_lower
                or "fail" in note_lower
            ):
                simulate_failure = True

        if simulate_failure:
            reason = (
                rem_attempt.get("reason")
                or rem_attempt.get("note")
                or "Post-action health check still failing"
                if isinstance(rem_attempt, dict)
                else "Simulated remediation failure"
            )
            return RemediationResult(
                action_id=action.id,
                idempotency_key=action.idempotency_key,
                succeeded=False,
                dry_run=False,
                message=f"Remediation '{action.action}' on {action.target} failed: {reason}",
                details={"simulated_failure": True, "reason": reason, "timestamp": now_iso},
            )

        # Apply simulated state mutation
        with self._lock:
            prev_state = dict(self.cluster_state.get(action.target, {}))
            new_state = dict(prev_state)
            field_name = str(action.parameters.get("field", "state"))
            to_value = action.parameters.get("to_value", action.ladder_level.value)

            if action.ladder_level == RecoveryLadderLevel.QUARANTINE:
                new_state["quarantined"] = True
                new_state["status"] = "quarantined"
            elif action.ladder_level in (RecoveryLadderLevel.CIRCUIT_BREAK, RecoveryLadderLevel.FALL_BACK):
                new_state["traffic_policy"] = to_value
            else:
                new_state[field_name] = to_value

            self.cluster_state[action.target] = new_state
            record = {
                "action_id": action.id,
                "idempotency_key": action.idempotency_key,
                "target": action.target,
                "action": action.action,
                "previous_state": prev_state,
                "new_state": new_state,
                "timestamp": now_iso,
            }
            self.execution_log.append(record)

        return RemediationResult(
            action_id=action.id,
            idempotency_key=action.idempotency_key,
            succeeded=True,
            dry_run=False,
            message=f"Simulated '{action.action}' applied to {action.target} ({field_name}={to_value!r}).",
            details={
                "adapter": "simulated",
                "previous_state": prev_state,
                "new_state": new_state,
                "timestamp": now_iso,
            },
        )

    def compensate_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            prev_entry = next(
                (r for r in reversed(self.execution_log) if r["action_id"] == action.id),
                None,
            )
            if prev_entry is not None:
                self.cluster_state[action.target] = dict(prev_entry["previous_state"])
                restored = prev_entry["previous_state"]
            else:
                restored = {}
                self.cluster_state.pop(action.target, None)

        return RemediationResult(
            action_id=action.id,
            idempotency_key=f"compensate-{action.idempotency_key}",
            succeeded=True,
            dry_run=action.dry_run,
            message=f"Compensated simulated action '{action.action}' on {action.target}.",
            details={
                "compensated": True,
                "restored_state": restored,
                "timestamp": now_iso,
            },
        )


class GitPRRemediationAdapter:
    """GitOps PR remediation adapter generating deterministic revert/field-patch PR artifacts."""

    def __init__(self, repo_base_url: str = "https://git.example.invalid/infra/mesh") -> None:
        self.repo_base_url = repo_base_url.rstrip("/")
        self._lock = threading.Lock()
        self.pr_artifacts: Dict[str, Dict[str, Any]] = {}

    @property
    def adapter_name(self) -> str:
        return "git_pr"

    def _detect_emergency_conflict(
        self,
        action: RecoveryAction,
        context: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Detect if a plain git revert would undo a later EMERGENCY- commit on the same object (R11)."""
        changes = context.get("changes") or []
        target_name = action.target.split("/")[-1].lower()
        for ch in changes:
            if isinstance(ch, ChangeRecord):
                is_emg = ch.is_emergency or ch.message.upper().startswith("EMERGENCY-")
                matches_obj = target_name in ch.object_name.lower() or target_name in ch.path.lower()
                if is_emg and matches_obj:
                    return {
                        "commit_sha": ch.commit_sha or ch.id,
                        "change_record": ch.change_record_id or ch.id,
                        "field": ch.field,
                        "message": ch.message,
                    }
            elif isinstance(ch, dict):
                msg = str(ch.get("message", ""))
                is_emg = bool(ch.get("is_emergency")) or msg.upper().startswith("EMERGENCY-")
                path = str(ch.get("path", "")).lower()
                if is_emg and target_name in path:
                    return {
                        "commit_sha": str(ch.get("sha", ch.get("id", ""))),
                        "change_record": str(ch.get("change_record", "")),
                        "field": str(ch.get("field", "")),
                        "message": msg,
                    }
        return None

    def execute_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        ctx = dict(context or {})
        now_iso = datetime.now(timezone.utc).isoformat()
        field_name = str(action.parameters.get("field", ""))
        to_value = str(action.parameters.get("to_value", ""))
        emergency_conflict = self._detect_emergency_conflict(action, ctx)
        deny_window_active = _has_active_deny_sync_window(ctx)

        strategy = "targeted_field_patch" if emergency_conflict else "git_revert"
        pr_hash = _short_hash(f"{action.idempotency_key}:{action.target}:{field_name}:{to_value}")
        pr_number = int(pr_hash[:4], 16) % 9000 + 100
        pr_url = f"{self.repo_base_url}/pull/{pr_number}"
        commit_sha = pr_hash[:7]

        diff_lines = [
            f"--- a/{action.target}.yaml",
            f"+++ b/{action.target}.yaml",
            f"@@ targeted patch ({strategy}) @@",
            f"+ {field_name or 'value'}: {to_value or 'previous'}",
        ]
        if emergency_conflict:
            diff_lines.append(
                f"# Preserved later emergency commit {emergency_conflict['commit_sha']} "
                f"({emergency_conflict['change_record']})"
            )

        artifact = {
            "pr_number": pr_number,
            "pr_url": pr_url,
            "commit_sha": commit_sha,
            "strategy": strategy,
            "target": action.target,
            "field": field_name,
            "to_value": to_value,
            "dry_run": action.dry_run,
            "emergency_conflict_preserved": emergency_conflict,
            "deny_sync_window_active": deny_window_active,
            "diff": "\n".join(diff_lines),
            "created_at": now_iso,
        }

        if not action.dry_run:
            with self._lock:
                self.pr_artifacts[action.id] = artifact

        msg = (
            f"[DRY-RUN] Prepared {strategy} PR {pr_url} for {action.target}"
            if action.dry_run
            else f"Opened {strategy} PR {pr_url} (commit {commit_sha}) for {action.target}"
        )
        if emergency_conflict:
            msg += f" while preserving emergency commit {emergency_conflict['commit_sha']}"

        return RemediationResult(
            action_id=action.id,
            idempotency_key=action.idempotency_key,
            succeeded=True,
            dry_run=action.dry_run,
            message=msg,
            pr_url=pr_url,
            commit_sha=commit_sha,
            details={"adapter": "git_pr", "pr_artifact": artifact},
        )

    def compensate_action(
        self,
        action: RecoveryAction,
        context: Optional[Dict[str, Any]] = None,
    ) -> RemediationResult:
        now_iso = datetime.now(timezone.utc).isoformat()
        comp_hash = _short_hash(f"comp:{action.idempotency_key}:{action.target}")
        pr_number = int(comp_hash[:4], 16) % 9000 + 100
        pr_url = f"{self.repo_base_url}/pull/{pr_number}"
        commit_sha = comp_hash[:7]

        artifact = {
            "pr_number": pr_number,
            "pr_url": pr_url,
            "commit_sha": commit_sha,
            "strategy": "compensation_revert_pr",
            "compensates_action_id": action.id,
            "target": action.target,
            "created_at": now_iso,
        }
        with self._lock:
            self.pr_artifacts[f"comp-{action.id}"] = artifact

        return RemediationResult(
            action_id=action.id,
            idempotency_key=f"compensate-{action.idempotency_key}",
            succeeded=True,
            dry_run=action.dry_run,
            message=f"Opened reverse compensation PR {pr_url} for action {action.id}.",
            pr_url=pr_url,
            commit_sha=commit_sha,
            details={"adapter": "git_pr", "compensated": True, "pr_artifact": artifact},
        )
