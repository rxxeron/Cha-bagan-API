"""Clock adapters and EventBus Notification adapter for CHA-BAGAN OPS AI.

Implements:
- `SystemClock` (UTC storage, +06:00 BST formatting helper)
- `FixedClock` (deterministic clock for tests)
- `EventBusNotificationAdapter` implementing `NotificationPort`:
  - Records notifications
  - Pushes live events to in-process SSE subscribers
  - Tracks the 3 mandatory R13 / Section 14B alerts:
      1. `slo_burn_threshold_crossed`
      2. `worker_stall_queue_age`
      3. `self_heal_controller_revert`
"""

from __future__ import annotations

import queue
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional

from app.core.models import Severity

BST_TZ = timezone(timedelta(hours=6), name="BST")


def format_bst(dt_or_iso: datetime | str) -> str:
    """Format a UTC datetime or ISO-8601 string in +06:00 Bangladesh Standard Time."""
    if isinstance(dt_or_iso, str):
        dt = datetime.fromisoformat(dt_or_iso.replace("Z", "+00:00"))
    else:
        dt = dt_or_iso
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(BST_TZ).isoformat()


class SystemClock:
    """Wall-clock UTC time source implementing `ClockPort`."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def now_iso(self) -> str:
        return self.now().isoformat()

    def now_bst(self) -> str:
        return format_bst(self.now())


class FixedClock:
    """Deterministic UTC clock for tests implementing `ClockPort`."""

    def __init__(self, initial: Optional[datetime | str] = None) -> None:
        if initial is None:
            self._current = datetime(2026, 12, 3, 2, 5, 0, tzinfo=BST_TZ).astimezone(timezone.utc)
        elif isinstance(initial, str):
            dt = datetime.fromisoformat(initial.replace("Z", "+00:00"))
            self._current = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        else:
            self._current = (
                initial.astimezone(timezone.utc)
                if initial.tzinfo
                else initial.replace(tzinfo=timezone.utc)
            )
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            return self._current

    def now_iso(self) -> str:
        return self.now().isoformat()

    def now_bst(self) -> str:
        return format_bst(self.now())

    def advance(self, seconds: float = 0.0, minutes: float = 0.0) -> datetime:
        with self._lock:
            self._current = self._current + timedelta(seconds=seconds, minutes=minutes)
            return self._current

    def set(self, dt: datetime | str) -> None:
        if isinstance(dt, str):
            parsed = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        else:
            parsed = dt
        with self._lock:
            self._current = (
                parsed.astimezone(timezone.utc)
                if parsed.tzinfo
                else parsed.replace(tzinfo=timezone.utc)
            )


class EventBusNotificationAdapter:
    """In-process EventBus + SSE publisher + R13/14B alert tracker implementing `NotificationPort`."""

    def __init__(self, max_history: int = 500) -> None:
        self._lock = threading.RLock()
        self._notifications: Deque[Dict[str, Any]] = deque(maxlen=max_history)
        self._subscribers: List[queue.Queue[Dict[str, Any]]] = []
        now_iso = datetime.now(timezone.utc).isoformat()
        self._alerts: Dict[str, Dict[str, Any]] = {
            "slo_burn_threshold_crossed": {
                "id": "slo_burn_threshold_crossed",
                "name": "SLO Error-Budget Burn Threshold Crossed",
                "firing": False,
                "severity": "SEV-1",
                "summary": "All monitored services within burn-rate thresholds.",
                "updated_at": now_iso,
                "details": {},
            },
            "worker_stall_queue_age": {
                "id": "worker_stall_queue_age",
                "name": "Background Worker Stall / Outbox Queue Age",
                "firing": False,
                "severity": "SEV-2",
                "summary": "Worker heartbeat healthy and outbox queue age within bounds.",
                "updated_at": now_iso,
                "details": {},
            },
            "self_heal_controller_revert": {
                "id": "self_heal_controller_revert",
                "name": "Self-Healing Controller Reverted Remediation",
                "firing": False,
                "severity": "SEV-2",
                "summary": "No self-healing controller conflicts detected.",
                "updated_at": now_iso,
                "details": {},
            },
        }

    def notify(
        self,
        channel: str,
        title: str,
        message: str,
        severity: Optional[Severity] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        now_iso = datetime.now(timezone.utc).isoformat()
        sev_str = severity.value if isinstance(severity, Severity) else (str(severity) if severity else "INFO")
        meta = dict(metadata or {})
        record = {
            "channel": channel,
            "title": title,
            "message": message,
            "severity": sev_str,
            "timestamp": now_iso,
            "timestamp_bst": format_bst(now_iso),
            "metadata": meta,
        }
        with self._lock:
            self._notifications.append(record)

        # Auto-wire R13/14B alerts from notification metadata/content
        lower_text = f"{title} {message}".lower()
        if meta.get("alert_id") in self._alerts:
            self.update_alert(
                str(meta["alert_id"]),
                firing=bool(meta.get("firing", True)),
                summary=message,
                details=meta,
            )
        else:
            if "burn" in lower_text and ("threshold" in lower_text or "paging" in lower_text or "tier" in lower_text):
                self.update_alert("slo_burn_threshold_crossed", firing=True, summary=message, details=meta)
            if "self-heal" in lower_text or "reverted by" in lower_text or meta.get("reverted_by_controller"):
                self.update_alert("self_heal_controller_revert", firing=True, summary=message, details=meta)
            if "worker" in lower_text and ("stall" in lower_text or "queue" in lower_text):
                self.update_alert("worker_stall_queue_age", firing=True, summary=message, details=meta)

        self.publish_event("notification", record)
        return True

    def publish_event(self, event_type: str, data: Dict[str, Any]) -> None:
        """Broadcast an SSE event to all connected subscribers."""
        payload = {
            "event": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(payload)
            except queue.Full:
                # Drop oldest message so slow SSE clients never block the server
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except queue.Empty:
                    pass

    def subscribe(self, maxsize: int = 100) -> queue.Queue[Dict[str, Any]]:
        q: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[Dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def update_alert(
        self,
        alert_id: str,
        firing: bool,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            alert = self._alerts.get(alert_id)
            if alert is None:
                alert = {
                    "id": alert_id,
                    "name": alert_id,
                    "severity": "SEV-2",
                }
                self._alerts[alert_id] = alert
            alert["firing"] = bool(firing)
            alert["summary"] = summary
            alert["updated_at"] = now_iso
            alert["details"] = dict(details or {})
            snapshot = dict(alert)
        self.publish_event("alert", snapshot)
        return snapshot

    def get_alerts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(a) for a in self._alerts.values()]

    def list_notifications(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._notifications)
        return items[-limit:]
