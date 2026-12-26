"""Per-client rate limiting: cooldown + sliding 60s window (ported from techx_ai_common).

Valkey-backed in production; an in-process fallback keeps local dev working.
Fail-open on backend errors by default, so a cache outage never blocks users.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque

logger = logging.getLogger("chatbot_core.ratelimit")


class RateLimiter:
    def __init__(self, client=None, *, per_minute: int = 10, cooldown_seconds: float = 2.0, fail_open: bool = True,
                 key_prefix: str = "chatbot"):
        self.client = client
        self.per_minute = per_minute
        self.cooldown_seconds = cooldown_seconds
        self.fail_open = fail_open
        self.key_prefix = key_prefix
        self._lock = threading.Lock()
        self._windows: dict[str, deque[float]] = defaultdict(deque)
        self._last: dict[str, float] = {}

    def check(self, client_id: str) -> tuple[bool, str | None]:
        if not client_id:
            return True, None
        if self.client is None:
            return self._check_local(client_id)
        try:
            return self._check_valkey(client_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ratelimit backend error=%s fail_open=%s", type(exc).__name__, self.fail_open)
            return (True, None) if self.fail_open else (False, "Hệ thống đang bận, vui lòng thử lại sau.")

    def _messages(self, remaining: float | None) -> str:
        if remaining is not None:
            return f"Vui lòng đợi {remaining:.1f}s trước khi gửi câu hỏi tiếp theo."
        return f"Bạn đã vượt giới hạn {self.per_minute} câu hỏi mỗi phút. Vui lòng thử lại sau."

    def _check_local(self, client_id: str) -> tuple[bool, str | None]:
        now = time.time()
        with self._lock:
            last = self._last.get(client_id)
            if last is not None and now - last < self.cooldown_seconds:
                return False, self._messages(self.cooldown_seconds - (now - last))
            window = self._windows[client_id]
            while window and window[0] <= now - 60:
                window.popleft()
            window.append(now)
            if len(window) > self.per_minute:
                return False, self._messages(None)
            self._last[client_id] = now
            return True, None

    def _check_valkey(self, client_id: str) -> tuple[bool, str | None]:
        now = time.time()
        cooldown_key = f"{self.key_prefix}:rl:cooldown:{client_id}"
        window_key = f"{self.key_prefix}:rl:window:{client_id}"
        last = self.client.get(cooldown_key)
        if last:
            elapsed = now - float(last)
            if elapsed < self.cooldown_seconds:
                return False, self._messages(self.cooldown_seconds - elapsed)
        pipe = self.client.pipeline()
        pipe.zremrangebyscore(window_key, 0, now - 60)
        pipe.zadd(window_key, {f"{now:.6f}": now})
        pipe.zcard(window_key)
        pipe.expire(window_key, 60)
        count = pipe.execute()[2]
        if count > self.per_minute:
            return False, self._messages(None)
        self.client.setex(cooldown_key, max(1, int(round(self.cooldown_seconds))), str(now))
        return True, None
