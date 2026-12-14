"""Circuit breaker for the cloud path (spec section 6.3)."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Any, Literal

BreakerState = Literal["closed", "open", "half_open"]


class CircuitBreaker:
    def __init__(
        self,
        failures: int = 3,
        window_s: float = 30,
        cooldown_s: float = 15,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failures, self.window_s, self.cooldown_s, self.clock = (
            failures,
            window_s,
            cooldown_s,
            clock,
        )
        self.state: BreakerState = "closed"
        self.changes = 0
        self._recent: deque[float] = deque()
        self._since = clock()
        self._probe_at: float | None = None

    def allow(self) -> bool:
        """True when this request may call the cloud. Half-open allows one probe at a time."""
        now = self.clock()
        if self.state == "open" and now - self._since >= self.cooldown_s:
            self._set("half_open", now)
        if self.state == "closed":
            return True
        # A probe that never reports (its client went away) is replaced after a cooldown.
        if self.state == "half_open" and (
            self._probe_at is None or now - self._probe_at >= self.cooldown_s
        ):
            self._probe_at = now
            return True
        return False

    def record_success(self) -> None:
        if self.state == "half_open":
            self._set("closed", self.clock())

    def record_failure(self) -> None:
        now = self.clock()
        if self.state == "half_open":
            self._set("open", now)
        elif self.state == "closed":
            self._recent.append(now)
            while now - self._recent[0] > self.window_s:
                self._recent.popleft()
            if len(self._recent) >= self.failures:
                self._set("open", now)

    def _set(self, state: BreakerState, now: float) -> None:
        self.state, self._since, self._probe_at = state, now, None
        self._recent.clear()
        self.changes += 1

    def snapshot(self) -> dict[str, Any]:
        left = self.cooldown_s - (self.clock() - self._since) if self.state == "open" else 0.0
        return {
            "state": self.state,
            "changes": self.changes,
            "recent_failures": len(self._recent),
            "cooldown_remaining_s": round(max(left, 0.0), 2),
            "failures": self.failures,
            "window_s": self.window_s,
            "cooldown_s": self.cooldown_s,
        }
