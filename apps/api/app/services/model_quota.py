"""Лимиты бесплатного уровня Gemini по моделям: запросы в минуту и в сутки.

Лимиты (config/ai.yaml, раздел quotas) считаются Google по каждой модели отдельно;
суточный сбрасывается в полночь America/Los_Angeles (UTC-8 зимой: 14:00 по Бишкеку).

- Запросы в минуту — скользящее окно 60 с в памяти процесса. Если запрос превысил бы
  rpm, ждём освобождения места не дольше max_wait, иначе вызывающий код идёт к следующей
  модели. Сколько запросов ушло на модель за минуту, видно в замере задачи.
- Сутки — файл состояния (tmp/model_quota.json, общий для API, воркера и скриптов):
  число успешных ответов модели за текущие сутки и отметка «исчерпана до сброса».
  Отметка ставится, когда Google ответил 429 с признаком суточной квоты или когда наш
  счётчик дошёл до rpd. Состояние переживает перезапуск: на заведомо исчерпанную модель
  запросы не тратятся. При выкладке на несколько серверов (этап 13) файл заменить
  таблицей в БД.

Файл пишется атомарно (временный файл + os.replace) под простой блокировкой (файл .lock,
O_EXCL). Сбой записи не ломает работу: состояние остаётся в памяти процесса, в лог —
предупреждение. Содержимого запросов здесь нет: только имена моделей, числа и время.
"""

import datetime as dt
import json
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.core.ai_config import QuotaConfig

logger = logging.getLogger(__name__)

WINDOW_SEC = 60.0
LOCK_WAIT_SEC = 2.0
STALE_LOCK_SEC = 10.0


@dataclass(frozen=True)
class QuotaState:
    requests_today: int
    exhausted_until: float | None


class ModelQuota:
    def __init__(
        self,
        config: QuotaConfig,
        state_path: Path | None,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._config = config
        self._path = state_path
        self._clock = clock
        self._sleep = sleep
        self._zone = ZoneInfo(config.reset_timezone)
        self._lock = threading.Lock()
        self._recent: dict[str, deque[float]] = {}
        # Копия состояния в памяти: если файл недоступен, работаем по ней.
        self._memory: dict[str, Any] = {}

    @property
    def max_wait_sec(self) -> float:
        """Сколько ждать места в минутном лимите, прежде чем идти к следующей модели."""
        return self._config.rpm_max_wait_sec

    # ---------- сутки ----------

    def day_key(self, moment: float | None = None) -> str:
        now = moment if moment is not None else self._clock()
        return dt.datetime.fromtimestamp(now, self._zone).date().isoformat()

    def next_reset(self, moment: float | None = None) -> float:
        """Ближайшая полночь в часовом поясе сброса (секунды UNIX)."""
        now = moment if moment is not None else self._clock()
        local = dt.datetime.fromtimestamp(now, self._zone)
        midnight = dt.datetime.combine(
            local.date() + dt.timedelta(days=1), dt.time(0), tzinfo=self._zone
        )
        return midnight.timestamp()

    def state(self, model: str) -> QuotaState:
        data = self._read()
        entry = self._entry(data, model)
        until = entry.get("exhausted_until")
        active = until if isinstance(until, int | float) and until > self._clock() else None
        requests = entry.get("requests", 0)
        return QuotaState(
            requests_today=requests if isinstance(requests, int) else 0, exhausted_until=active
        )

    def is_exhausted(self, model: str) -> bool:
        return self.state(model).exhausted_until is not None

    def mark_daily_exhausted(self, model: str) -> float:
        """Модель исчерпала суточную квоту: не трогаем её до ближайшего сброса."""
        until = self.next_reset()

        def update(data: dict[str, Any]) -> None:
            self._entry(data, model)["exhausted_until"] = until

        self._update(update)
        logger.warning(
            "Суточная квота модели исчерпана, модель пропускается до сброса",
            extra={"model": model, "reset_in_sec": round(until - self._clock())},
        )
        return until

    def record_success(self, model: str) -> int:
        """Успешный ответ модели: +1 к суточному счётчику; на rpd — отметка «исчерпана»."""
        limits = self._config.models.get(model)
        count = 0

        def update(data: dict[str, Any]) -> None:
            nonlocal count
            entry = self._entry(data, model)
            count = int(entry.get("requests", 0)) + 1
            entry["requests"] = count
            if limits is not None and count >= limits.rpd:
                entry["exhausted_until"] = self.next_reset()

        self._update(update)
        return count

    # ---------- минута ----------

    def minute_count(self, model: str) -> int:
        with self._lock:
            return len(self._prune(model))

    def acquire(self, model: str, max_wait: float) -> bool:
        """Место в минутном лимите модели. False — пришлось бы ждать дольше max_wait."""
        limits = self._config.models.get(model)
        while True:
            with self._lock:
                recent = self._prune(model)
                if limits is None or len(recent) < limits.rpm:
                    recent.append(self._clock())
                    return True
                wait = WINDOW_SEC - (self._clock() - recent[0]) + 0.05
            if wait > max_wait:
                logger.info(
                    "Минутный лимит модели занят",
                    extra={"model": model, "wait_sec": round(wait, 1), "rpm": limits.rpm},
                )
                return False
            self._sleep(wait)
            max_wait -= wait

    def _prune(self, model: str) -> deque[float]:
        recent = self._recent.setdefault(model, deque())
        border = self._clock() - WINDOW_SEC
        while recent and recent[0] <= border:
            recent.popleft()
        return recent

    # ---------- файл состояния ----------

    def _entry(self, data: dict[str, Any], model: str) -> dict[str, Any]:
        models = data.setdefault("models", {})
        entry = models.setdefault(model, {})
        if not isinstance(entry, dict):
            entry = {}
            models[model] = entry
        return entry

    def _fresh(self, data: Any) -> dict[str, Any]:
        """Состояние текущих суток: со сменой суток счётчики обнуляются."""
        today = self.day_key()
        if not isinstance(data, dict) or data.get("day") != today:
            return {"day": today, "models": {}}
        return data

    def _read(self) -> dict[str, Any]:
        if self._path is None:
            return self._fresh(self._memory)
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = None
        except (OSError, ValueError) as exc:
            logger.warning("Файл квот не прочитан", extra={"error": type(exc).__name__})
            raw = self._memory
        return self._fresh(raw)

    def _update(self, change: Callable[[dict[str, Any]], None]) -> None:
        if self._path is None:
            data = self._fresh(self._memory)
            change(data)
            self._memory = data
            return
        try:
            with self._file_lock():
                data = self._read()
                change(data)
                self._path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self._path.with_suffix(".tmp")
                temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(temporary, self._path)
                self._memory = data
        except OSError as exc:
            logger.warning("Файл квот не записан", extra={"error": type(exc).__name__})
            data = self._fresh(self._memory)
            change(data)
            self._memory = data

    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        assert self._path is not None
        lock = self._path.with_suffix(".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + LOCK_WAIT_SEC
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > STALE_LOCK_SEC:
                        lock.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                if time.monotonic() > deadline:
                    raise OSError("Блокировка файла квот занята") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            os.close(handle)
            lock.unlink(missing_ok=True)


_quota: ModelQuota | None = None
_quota_lock = threading.Lock()


def get_model_quota() -> ModelQuota:
    """Один объект на процесс: API (тренер) и воркер (проверки) делят файл состояния."""
    global _quota
    with _quota_lock:
        if _quota is None:
            from app.core.ai_config import get_ai_config
            from app.core.config import get_settings

            config = get_ai_config().quotas
            root = Path(get_settings().config_dir).resolve().parent
            _quota = ModelQuota(config, root / config.state_file)
        return _quota
