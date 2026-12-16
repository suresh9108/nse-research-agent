from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class RateLimitScheduler:
    """Space Upstox REST calls so the downloader stays inside documented caps."""

    min_interval_seconds: float = 0.15
    max_per_second: int = 8
    max_per_minute: int = 400
    max_per_30_minutes: int = 1800
    clock: Callable[[], float] = time.monotonic
    sleeper: Callable[[float], None] = time.sleep
    timestamps: deque[float] = field(default_factory=deque)
    waits: list[float] = field(default_factory=list)

    def wait_turn(self) -> None:
        while True:
            now = self.clock()
            self._trim(now)
            delay = self._needed_delay(now)
            if delay <= 0:
                self.timestamps.append(now)
                return
            self.waits.append(delay)
            self.sleeper(delay)

    def backoff(self, attempt: int) -> None:
        delay = min(30.0, 1.5 ** attempt)
        self.waits.append(delay)
        self.sleeper(delay)

    def _trim(self, now: float) -> None:
        while self.timestamps and now - self.timestamps[0] > 1800:
            self.timestamps.popleft()

    def _needed_delay(self, now: float) -> float:
        delay = 0.0
        if self.timestamps:
            since_last = now - self.timestamps[-1]
            if since_last < self.min_interval_seconds:
                delay = max(delay, self.min_interval_seconds - since_last)
        delay = max(delay, self._window_delay(now, 1.0, self.max_per_second))
        delay = max(delay, self._window_delay(now, 60.0, self.max_per_minute))
        delay = max(delay, self._window_delay(now, 1800.0, self.max_per_30_minutes))
        return delay

    def _window_delay(self, now: float, window: float, limit: int) -> float:
        in_window = [stamp for stamp in self.timestamps if now - stamp < window]
        if len(in_window) < limit:
            return 0.0
        oldest = in_window[0]
        return max(0.0, window - (now - oldest) + 0.001)
