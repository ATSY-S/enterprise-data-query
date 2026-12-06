"""进程内滑动窗口限流：登录防爆破、模型调用防刷。

设计取舍：
- 单进程内存实现，本科演示够用；多实例部署要换成 Redis（接口保持一致即可替换）。
- 滑动窗口用 deque 存时间戳，命中时先丢弃窗口外的记录，内存不会无限增长。
- 超过 4096 个 key 时做一次惰性清理，避免被大量不同 IP / 用户名撑爆。
"""
import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    """统计 key 在 window_seconds 内的命中次数，超过 limit 即拒绝。"""

    def __init__(self, limit: int, window_seconds: int, max_keys: int = 4096):
        self.limit = max(1, int(limit))
        self.window = max(1, int(window_seconds))
        self.max_keys = max_keys
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque:
        dq = self._hits[key]
        boundary = now - self.window
        while dq and dq[0] <= boundary:
            dq.popleft()
        return dq

    def check(self, key: str) -> tuple[bool, int]:
        """只看不记：返回 (是否仍可尝试, 需等待的秒数)。"""
        now = time.monotonic()
        with self._lock:
            dq = self._prune(key, now)
            if len(dq) < self.limit:
                return True, 0
            return False, max(1, int(self.window - (now - dq[0])))

    def hit(self, key: str) -> tuple[bool, int]:
        """记一次并判断：返回 (是否放行, 需等待的秒数)。"""
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > self.max_keys:
                for k in [k for k, dq in self._hits.items() if not dq]:
                    self._hits.pop(k, None)
            dq = self._prune(key, now)
            if len(dq) >= self.limit:
                return False, max(1, int(self.window - (now - dq[0])))
            dq.append(now)
            return True, 0

    def reset(self, key: str):
        with self._lock:
            self._hits.pop(key, None)

    def clear(self):
        with self._lock:
            self._hits.clear()
