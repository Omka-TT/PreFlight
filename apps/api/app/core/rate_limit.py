"""Простое ограничение частоты запросов в памяти процесса (публичные ссылки).

Окно фиксированной длины на ключ (IP). Работает в пределах одного процесса API: при
нескольких процессах лимит умножается на их число. Общий лимит (Redis или прокси) —
при выкладке, этап 13.
"""

import threading
import time
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self, limit: int, window_sec: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window = window_sec
        self._clock = clock
        self._hits: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        moment = self._clock()
        with self._lock:
            started, count = self._hits.get(key, (moment, 0))
            if moment - started >= self._window:
                started, count = moment, 0
            if count >= self._limit:
                self._hits[key] = (started, count)
                return False
            self._hits[key] = (started, count + 1)
            if len(self._hits) > 10_000:
                # Не копим ключи бесконечно: старые окна выбрасываем.
                cutoff = moment - self._window
                self._hits = {k: v for k, v in self._hits.items() if v[0] >= cutoff}
            return True
