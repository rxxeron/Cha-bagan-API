"""Separate runnable Transactional Outbox & Approval-Timeout Worker for CHA-BAGAN OPS AI.

Run with:
    python -m app.api.worker [--poll-interval 2.0] [--once] [--db-url ...] [--config-dir ...]

Responsibilities (Section 19 & R13/14B):
1. Poll the Transactional Outbox table in the shared DB (`claim_pending_outbox`).
2. Dispatch notifications and remediation side-effects idempotently.
3. Monitor `AWAITING_APPROVAL` incidents for approval timeout and ESCALATE
   (never auto-approve).
4. Record worker heartbeat and outbox queue-age metrics in shared storage so
   HA API instances can surface worker-stall / queue-age alerts on `/alerts`
   and `/metrics`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core.models import (
    AuditEvent,
    AuditEventType,
    Incident,
    IncidentStatus,
    Severity,
)

logger = logging.getLogger("chabagan.worker")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


class OutboxWorker:
    """Polls shared DB outbox, monitors approval timeouts, and emits heartbeat metrics."""

    def __init__(
        self,
        container: Any,
        *,
        batch_size: int = 20,
        approval_timeout_minutes: Optional[int] = None,
    ) -> None:
        self.container = container
        self.batch_size = batch_size
        self._timeout_override = approval_timeout_minutes
        self.dispatched_total = 0
        self.failed_total = 0
        self.escalated_timeouts_total = 0
        self._stop_event = threading.Event()

    @property
    def store(self) -> Any:
        for attr in ("store", "audit_store", "storage"):
            val = getattr(self.container, attr, None)
            if val is not None:
                return val
        raise RuntimeError("Runtime container has no audit/outbox store.")

    @property
    def notifications(self) -> Any:
        for attr in ("notifications", "notification_port", "notifier"):
            val = getattr(self.container, attr, None)
            if val is not None:
                return val
        return None

    @property
    def pipeline(self) -> Any:
        for attr in ("pipeline", "incident_pipeline", "commands"):
            val = getattr(self.container, attr, None)
            if val is not None:
                return val
        return None

    def _now(self) -> datetime:
        clock = getattr(self.container, "clock", None)
        if clock is not None and hasattr(clock, "now"):
            dt = clock.now()
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc)

    def _approval_timeout_minutes(self) -> int:
        if self._timeout_override is not None:
            return self._timeout_override
        cfg_mgr = getattr(self.container, "config_manager", None) or getattr(
            self.container, "config", None
        )
        if cfg_mgr is not None and hasattr(cfg_mgr, "get_agent_config"):
            return int(cfg_mgr.get_agent_config().approvals.timeout_minutes)
        return 10

    def dispatch_message(self, msg: Any) -> bool:
        """Dispatch a single outbox message idempotently."""
        msg_type = str(_field(msg, "event_type", _field(msg, "kind", "notification"))).lower()
        raw_payload = _field(msg, "payload", _field(msg, "payload_json", {}))
        if isinstance(raw_payload, str):
            try:
                payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                payload = {"raw": raw_payload}
        elif isinstance(raw_payload, dict):
            payload = raw_payload
        else:
            payload = {}

        if msg_type in ("remediation", "execute_action", "action"):
            pipeline = self.pipeline
            if pipeline is None:
                raise RuntimeError("Pipeline unavailable for remediation outbox dispatch.")
            incident_id = payload.get("incident_id")
            plan_id = payload.get("plan_id")
            action_id = payload.get("action_id")
            idempotency_key = payload.get("idempotency_key") or f"outbox-{_field(msg, 'id')}"
            if incident_id and plan_id and action_id:
                pipeline.execute_action(
                    incident_id=str(incident_id),
                    plan_id=str(plan_id),
                    action_id=str(action_id),
                    actor=str(payload.get("actor", "outbox-worker")),
                    idempotency_key=str(idempotency_key),
                    role=str(payload.get("role", "sre-oncall")),
                    dry_run=bool(payload.get("dry_run", False)),
                )
            return True

        # Default: notification / alert / audit broadcast
        notifier = self.notifications
        if notifier is not None and hasattr(notifier, "notify"):
            sev_raw = payload.get("severity")
            sev_enum: Optional[Severity] = None
            if sev_raw:
                try:
                    sev_enum = Severity(sev_raw)
                except ValueError:
                    sev_enum = None
            notifier.notify(
                channel=str(payload.get("channel", "ops-alerts")),
                title=str(payload.get("title", f"Outbox event: {msg_type}")),
                message=str(payload.get("message", payload.get("summary", json.dumps(payload)))),
                severity=sev_enum,
                metadata={
                    "outbox_id": _field(msg, "id"),
                    "event_type": msg_type,
                    **{k: v for k, v in payload.items() if k not in ("message", "title")},
                },
            )
        return True

    def process_outbox_batch(self) -> Dict[str, int]:
        """Claim and dispatch one batch of pending outbox messages."""
        store = self.store
        if not hasattr(store, "claim_pending_outbox"):
            return {"claimed": 0, "dispatched": 0, "failed": 0}

        messages = store.claim_pending_outbox(limit=self.batch_size)
        dispatched = 0
        failed = 0
        now = self._now()

        for msg in messages:
            msg_id = _field(msg, "id")
            attempts = int(_field(msg, "attempts", 0)) + 1
            try:
                self.dispatch_message(msg)
                if hasattr(store, "mark_outbox_dispatched"):
                    store.mark_outbox_dispatched(msg_id)
                dispatched += 1
                self.dispatched_total += 1
            except Exception as exc:
                failed += 1
                self.failed_total += 1
                backoff_s = min(300, 2 ** min(attempts, 8))
                next_retry = (now + timedelta(seconds=backoff_s)).isoformat()
                logger.warning(
                    "Outbox message %s failed (attempt %d): %s; retry at %s",
                    msg_id,
                    attempts,
                    exc,
                    next_retry,
                )
                if hasattr(store, "mark_outbox_failed"):
                    try:
                        store.mark_outbox_failed(msg_id, str(exc), next_retry_at=next_retry)
                    except TypeError:
                        store.mark_outbox_failed(msg_id, str(exc))

        return {"claimed": len(messages), "dispatched": dispatched, "failed": failed}

    def check_approval_timeouts(self) -> List[str]:
        """Escalate AWAITING_APPROVAL incidents past timeout_minutes (NEVER auto-approve)."""
        store = self.store
        now = self._now()
        timeout_mins = self._approval_timeout_minutes()
        escalated_ids: List[str] = []

        waiting = store.list_incidents(status=IncidentStatus.AWAITING_APPROVAL.value)
        for inc in waiting:
            plan = inc.active_plan
            if plan is not None and plan.status != "AWAITING_APPROVAL":
                # Already decided (approved, executed, rejected): nothing is waiting on a human.
                continue
            ref_ts = self._approval_requested_at(inc)
            if ref_ts is None:
                continue
            elapsed_minutes = (now - ref_ts).total_seconds() / 60.0
            if elapsed_minutes < timeout_mins:
                continue

            reason = (
                f"Approval timed out after {elapsed_minutes:.1f}m "
                f"(policy limit: {timeout_mins}m). Escalated to on-call; never auto-approved."
            )
            self._escalate_incident(inc, reason, now.isoformat())
            escalated_ids.append(inc.id)
            self.escalated_timeouts_total += 1

        return escalated_ids

    def _approval_requested_at(self, inc: Incident) -> Optional[datetime]:
        for ev in reversed(inc.audit_events):
            if ev.event_type == AuditEventType.APPROVAL_REQUESTED:
                dt = _parse_iso(ev.timestamp)
                if dt is not None:
                    return dt
        if inc.active_plan is not None:
            dt = _parse_iso(inc.active_plan.created_at)
            if dt is not None:
                return dt
        return _parse_iso(inc.updated_at)

    def _escalate_incident(self, inc: Incident, reason: str, now_iso: str) -> None:
        pipeline = self.pipeline
        if pipeline is not None and hasattr(pipeline, "record_approval"):
            try:
                pipeline.record_approval(
                    incident_id=inc.id,
                    actor="outbox-worker",
                    decision="escalate",
                    plan_id=inc.active_plan.id if inc.active_plan else None,
                    reason=reason,
                    role="sre-oncall",
                )
                return
            except Exception as exc:
                logger.debug("Fallback direct escalation for %s: %s", inc.id, exc)

        inc.status = IncidentStatus.ESCALATED
        inc.updated_at = now_iso
        if inc.active_plan is not None:
            inc.active_plan.status = "ESCALATED"
        event = AuditEvent(
            id=f"EVT-{uuid.uuid4().hex[:10]}",
            entity_id=inc.id,
            incident_id=inc.id,
            event_type=AuditEventType.INCIDENT_ESCALATED,
            timestamp=now_iso,
            actor="outbox-worker",
            summary=reason,
            details={"reason": reason, "policy": "on_timeout=escalate", "auto_approved": False},
        )
        inc.audit_events.append(event)
        self.store.save_incident(inc)
        self.store.append_audit_event(event)
        if self.notifications is not None and hasattr(self.notifications, "notify"):
            self.notifications.notify(
                channel="oncall-escalation",
                title=f"Approval Timeout Escalation: {inc.id}",
                message=reason,
                severity=inc.severity,
                metadata={"incident_id": inc.id, "service": inc.service},
            )

    def update_heartbeat(self) -> Dict[str, Any]:
        """Persist worker heartbeat & outbox queue-age for R13/14B stall alerting."""
        now_iso = self._now().isoformat()
        pending = 0
        oldest_age = 0.0
        if hasattr(self.store, "get_outbox_stats"):
            try:
                stats = self.store.get_outbox_stats()
                pending = int(stats.get("pending", 0))
                oldest_age = float(stats.get("oldest_age_seconds", 0.0))
            except Exception:
                pass
        state = {
            "last_heartbeat": now_iso,
            "pending_outbox": pending,
            "oldest_outbox_age_seconds": oldest_age,
            "dispatched_total": self.dispatched_total,
            "failed_total": self.failed_total,
            "escalated_timeouts_total": self.escalated_timeouts_total,
            "worker_pid": os.getpid(),
        }
        self.store.save_error_budget_state("__worker_heartbeat__", state)
        return state

    def run_once(self) -> Dict[str, Any]:
        """Run a single poll + timeout check + heartbeat cycle."""
        batch_stats = self.process_outbox_batch()
        escalated = self.check_approval_timeouts()
        heartbeat = self.update_heartbeat()
        return {
            "batch": batch_stats,
            "escalated": escalated,
            "heartbeat": heartbeat,
        }

    def stop(self) -> None:
        self._stop_event.set()

    def run_forever(self, poll_interval: float = 2.0) -> None:
        """Continuously poll until stop() or SIGINT/SIGTERM."""
        logger.info(
            "CHA-BAGAN outbox worker started (pid=%d, poll_interval=%.1fs)",
            os.getpid(),
            poll_interval,
        )
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:
                logger.exception("Worker tick error: %s", exc)
            self._stop_event.wait(timeout=poll_interval)
        logger.info("CHA-BAGAN outbox worker stopped.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="CHA-BAGAN OPS AI Transactional Outbox Worker")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.environ.get("WORKER_POLL_INTERVAL", "2.0")),
        help="Polling interval in seconds (default: 2.0)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll/timeout/heartbeat cycle and exit.",
    )
    parser.add_argument(
        "--config-dir",
        type=str,
        default=os.environ.get("CHABAGAN_CONFIG_DIR"),
        help="Path to app/config directory.",
    )
    parser.add_argument(
        "--db-url",
        type=str,
        default=os.environ.get("DATABASE_URL"),
        help="SQLAlchemy database URL.",
    )
    parser.add_argument(
        "--approval-timeout-minutes",
        type=int,
        default=None,
        help="Override approval timeout in minutes.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    from app.adapters import build_runtime_container

    container = build_runtime_container(config_dir=args.config_dir, db_url=args.db_url)
    worker = OutboxWorker(
        container,
        approval_timeout_minutes=args.approval_timeout_minutes,
    )

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %d; shutting down worker...", signum)
        worker.stop()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    if args.once:
        result = worker.run_once()
        logger.info("Worker single tick completed: %s", json.dumps(result))
        return 0

    worker.run_forever(poll_interval=args.poll_interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
