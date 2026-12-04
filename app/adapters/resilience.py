"""Outbound adapter resilience primitives (Section 19 mandatory pattern).

Implements:
- CircuitBreaker (closed -> open -> half_open state machine)
- Bulkhead (bounded concurrency semaphore)
- RetryBudget (bounded attempts + sliding-window retry quota)
- ResilientExecutor (unified wrapper with degraded-mode fallback & metrics)
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Deque, Dict, Optional, TypeVar

from app.core.models import DomainError, ErrorCode

T = TypeVar("T")


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreakerOpenError(DomainError):
    def __init__(self, name: str, retry_after_seconds: float = 0.0) -> None:
        super().__init__(
            ErrorCode.SERVICE_UNAVAILABLE,
            f"Circuit breaker '{name}' is OPEN",
            detail=f"Outbound dependency '{name}' tripped circuit breaker; retry after {retry_after_seconds:.1f}s.",
            context={"circuit": name, "retry_after_seconds": round(retry_after_seconds, 2)},
        )


class BulkheadRejectedError(DomainError):
    def __init__(self, name: str, max_concurrent: int) -> None:
        super().__init__(
            ErrorCode.SERVICE_UNAVAILABLE,
            f"Bulkhead '{name}' is saturated ({max_concurrent} concurrent calls)",
            detail=f"Concurrency limit reached for outbound dependency '{name}'.",
            context={"bulkhead": name, "max_concurrent": max_concurrent},
        )


@dataclass
class ResilienceStats:
    name: str
    circuit_state: str
    total_calls: int
    succeeded_calls: int
    failed_calls: int
    retried_calls: int
    fallback_calls: int
    circuit_open_rejections: int
    bulkhead_rejections: int
    active_calls: int
    last_error: Optional[str] = None


class CircuitBreaker:
    """Thread-safe circuit breaker for outbound adapter calls."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 30.0,
        half_open_max_calls: int = 1,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout_seconds = max(0.1, recovery_timeout_seconds)
        self.half_open_max_calls = max(1, half_open_max_calls)
        self._time_fn = time_fn
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._last_failure_time = 0.0
        self._half_open_in_flight = 0

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._maybe_transition_to_half_open()
            return self._state

    def _maybe_transition_to_half_open(self) -> None:
        if self._state == CircuitState.OPEN:
            elapsed = self._time_fn() - self._last_failure_time
            if elapsed >= self.recovery_timeout_seconds:
                self._state = CircuitState.HALF_OPEN
                self._half_open_in_flight = 0

    def before_call(self) -> None:
        with self._lock:
            self._maybe_transition_to_half_open()
            if self._state == CircuitState.OPEN:
                remaining = max(
                    0.0,
                    self.recovery_timeout_seconds - (self._time_fn() - self._last_failure_time),
                )
                raise CircuitBreakerOpenError(self.name, remaining)
            if self._state == CircuitState.HALF_OPEN:
                if self._half_open_in_flight >= self.half_open_max_calls:
                    raise CircuitBreakerOpenError(self.name, 1.0)
                self._half_open_in_flight += 1

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._half_open_in_flight = 0
            self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = self._time_fn()
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._half_open_in_flight = 0
            elif self._failure_count >= self.failure_threshold:
                self._state = CircuitState.OPEN

    def reset(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._last_failure_time = 0.0
            self._half_open_in_flight = 0


class Bulkhead:
    """Bounded concurrency semaphore to isolate slow or failing dependencies."""

    def __init__(
        self,
        name: str,
        max_concurrent: int = 8,
        acquire_timeout_seconds: float = 0.5,
    ) -> None:
        self.name = name
        self.max_concurrent = max(1, max_concurrent)
        self.acquire_timeout_seconds = max(0.0, acquire_timeout_seconds)
        self._sem = threading.BoundedSemaphore(self.max_concurrent)
        self._lock = threading.Lock()
        self._active = 0

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    def acquire(self) -> None:
        acquired = self._sem.acquire(timeout=self.acquire_timeout_seconds)
        if not acquired:
            raise BulkheadRejectedError(self.name, self.max_concurrent)
        with self._lock:
            self._active += 1

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)
        self._sem.release()


class RetryBudget:
    """Sliding-window retry budget preventing retry amplification storms."""

    def __init__(
        self,
        max_attempts: int = 2,
        max_retries_per_window: int = 10,
        window_seconds: float = 60.0,
        base_backoff_seconds: float = 0.1,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_attempts = max(1, max_attempts)
        self.max_retries_per_window = max(0, max_retries_per_window)
        self.window_seconds = max(1.0, window_seconds)
        self.base_backoff_seconds = max(0.0, base_backoff_seconds)
        self._time_fn = time_fn
        self._lock = threading.Lock()
        self._retry_timestamps: Deque[float] = deque()

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._retry_timestamps and self._retry_timestamps[0] < cutoff:
            self._retry_timestamps.popleft()

    def try_consume_retry(self) -> bool:
        with self._lock:
            now = self._time_fn()
            self._prune(now)
            if len(self._retry_timestamps) >= self.max_retries_per_window:
                return False
            self._retry_timestamps.append(now)
            return True

    def backoff_seconds(self, attempt_index: int) -> float:
        return self.base_backoff_seconds * (2 ** max(0, attempt_index))


class ResilientExecutor:
    """Combines CircuitBreaker + Bulkhead + RetryBudget around outbound calls."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        recovery_timeout_seconds: float = 30.0,
        max_concurrent: int = 8,
        acquire_timeout_seconds: float = 0.5,
        max_attempts: int = 2,
        max_retries_per_window: int = 10,
        retry_window_seconds: float = 60.0,
        base_backoff_seconds: float = 0.05,
        sleep_fn: Callable[[float], None] = time.sleep,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.circuit = CircuitBreaker(
            name=name,
            failure_threshold=failure_threshold,
            recovery_timeout_seconds=recovery_timeout_seconds,
            time_fn=time_fn,
        )
        self.bulkhead = Bulkhead(
            name=name,
            max_concurrent=max_concurrent,
            acquire_timeout_seconds=acquire_timeout_seconds,
        )
        self.retry_budget = RetryBudget(
            max_attempts=max_attempts,
            max_retries_per_window=max_retries_per_window,
            window_seconds=retry_window_seconds,
            base_backoff_seconds=base_backoff_seconds,
            time_fn=time_fn,
        )
        self._sleep_fn = sleep_fn
        self._lock = threading.Lock()
        self._total_calls = 0
        self._succeeded_calls = 0
        self._failed_calls = 0
        self._retried_calls = 0
        self._fallback_calls = 0
        self._circuit_open_rejections = 0
        self._bulkhead_rejections = 0
        self._last_error: Optional[str] = None

    def call(
        self,
        fn: Callable[..., T],
        *args: Any,
        fallback: Optional[Callable[[Exception], T]] = None,
        retryable: Callable[[Exception], bool] = lambda _: True,
        **kwargs: Any,
    ) -> T:
        """Execute `fn` protected by bulkhead, circuit breaker, and retry budget."""
        with self._lock:
            self._total_calls += 1

        last_exc: Optional[Exception] = None

        for attempt in range(self.retry_budget.max_attempts):
            try:
                self.circuit.before_call()
            except CircuitBreakerOpenError as exc:
                with self._lock:
                    self._circuit_open_rejections += 1
                    self._failed_calls += 1
                    self._last_error = str(exc)
                if fallback is not None:
                    with self._lock:
                        self._fallback_calls += 1
                    return fallback(exc)
                raise

            try:
                self.bulkhead.acquire()
            except BulkheadRejectedError as exc:
                with self._lock:
                    self._bulkhead_rejections += 1
                    self._failed_calls += 1
                    self._last_error = str(exc)
                if fallback is not None:
                    with self._lock:
                        self._fallback_calls += 1
                    return fallback(exc)
                raise

            try:
                result = fn(*args, **kwargs)
                self.circuit.record_success()
                with self._lock:
                    self._succeeded_calls += 1
                return result
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.circuit.record_failure()
                with self._lock:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                can_retry = (
                    attempt + 1 < self.retry_budget.max_attempts
                    and retryable(exc)
                    and self.retry_budget.try_consume_retry()
                )
                if can_retry:
                    with self._lock:
                        self._retried_calls += 1
                    delay = self.retry_budget.backoff_seconds(attempt)
                    if delay > 0:
                        self._sleep_fn(delay)
                    continue
                break
            finally:
                self.bulkhead.release()

        with self._lock:
            self._failed_calls += 1

        assert last_exc is not None
        if fallback is not None:
            with self._lock:
                self._fallback_calls += 1
            return fallback(last_exc)
        raise last_exc

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            stats = ResilienceStats(
                name=self.name,
                circuit_state=self.circuit.state.value,
                total_calls=self._total_calls,
                succeeded_calls=self._succeeded_calls,
                failed_calls=self._failed_calls,
                retried_calls=self._retried_calls,
                fallback_calls=self._fallback_calls,
                circuit_open_rejections=self._circuit_open_rejections,
                bulkhead_rejections=self._bulkhead_rejections,
                active_calls=self.bulkhead.active,
                last_error=self._last_error,
            )
        return stats.__dict__
