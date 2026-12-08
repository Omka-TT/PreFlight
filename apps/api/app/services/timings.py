"""Замер времени шагов проверки: где уходит время (скачивание, ffmpeg, Groq, Gemini).

Замер включается обёрткой measuring(Timings()) вокруг проверки. Внутренние функции
пишут в текущий замер через step() и record_gemini_attempt(); без включённого замера
они ничего не делают, поэтому пайплайн, скрипты и тесты работают как раньше.
Текущий замер хранится в contextvars: в другом потоке его нужно передать явно
(contextvars.copy_context().run), иначе шаги этого потока не запишутся.

В замер попадают только имена шагов, секунды, модели Gemini и коды ответов — без путей,
содержимого видео, речи и ответов модели. Результат хранится в jobs.payload["timings"].
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

TIMINGS_VERSION = 1


@dataclass
class _Step:
    name: str
    start_sec: float
    sec: float
    failed: bool


@dataclass
class _Attempt:
    model: str
    attempt: int
    sec: float
    # "ok" или код ошибки: HTTP-статус, "timeout", "error".
    result: str
    google_status: str | None = None
    # Сколько запросов к этой модели ушло за последнюю минуту (с этим).
    minute_requests: int | None = None


@dataclass
class Timings:
    clock: Callable[[], float] = time.perf_counter
    _origin: float = field(init=False)
    _steps: list[_Step] = field(default_factory=list, init=False)
    _attempts: list[_Attempt] = field(default_factory=list, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    # Сведения о прогоне: длительность ролика, номер попытки задачи, кеш.
    meta: dict[str, Any] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self._origin = self.clock()

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        started = self.clock()
        failed = True
        try:
            yield
            failed = False
        finally:
            finished = self.clock()
            with self._lock:
                self._steps.append(
                    _Step(
                        name=name,
                        start_sec=round(started - self._origin, 3),
                        sec=round(finished - started, 3),
                        failed=failed,
                    )
                )

    def add_attempt(
        self,
        *,
        model: str,
        attempt: int,
        sec: float,
        result: str,
        google_status: str | None = None,
        minute_requests: int | None = None,
    ) -> None:
        with self._lock:
            self._attempts.append(
                _Attempt(
                    model=model,
                    attempt=attempt,
                    sec=round(sec, 3),
                    result=result,
                    google_status=google_status,
                    minute_requests=minute_requests,
                )
            )

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": TIMINGS_VERSION,
                **self.meta,
                "total_sec": round(self.clock() - self._origin, 3),
                "steps": [
                    {
                        "name": item.name,
                        "start_sec": item.start_sec,
                        "sec": item.sec,
                        **({"failed": True} if item.failed else {}),
                    }
                    for item in self._steps
                ],
                "gemini_attempts": [
                    {
                        "model": item.model,
                        "attempt": item.attempt,
                        "sec": item.sec,
                        "result": item.result,
                        **({"google_status": item.google_status} if item.google_status else {}),
                        **(
                            {"minute_requests": item.minute_requests}
                            if item.minute_requests is not None
                            else {}
                        ),
                    }
                    for item in self._attempts
                ],
            }


_current: ContextVar[Timings | None] = ContextVar("preflight_timings", default=None)


def current() -> Timings | None:
    return _current.get()


@contextmanager
def measuring(timings: Timings) -> Iterator[Timings]:
    token = _current.set(timings)
    try:
        yield timings
    finally:
        _current.reset(token)


@contextmanager
def step(name: str) -> Iterator[None]:
    """Шаг текущего замера; без замера — пустая обёртка."""
    timings = _current.get()
    if timings is None:
        yield
        return
    with timings.step(name):
        yield


def record_gemini_attempt(
    *,
    model: str,
    attempt: int,
    sec: float,
    result: str,
    google_status: str | None = None,
    minute_requests: int | None = None,
) -> None:
    timings = _current.get()
    if timings is not None:
        timings.add_attempt(
            model=model,
            attempt=attempt,
            sec=sec,
            result=result,
            google_status=google_status,
            minute_requests=minute_requests,
        )


def format_timings(data: dict[str, Any], *, video_sec: float | None = None) -> str:
    """Таблица для консоли: шаги по порядку начала, вложенные (через точку) с отступом.

    Повторяющиеся шаги (паузы между повторами, запросы Gemini) складываются в одну строку
    с числом повторений.
    """
    steps = data.get("steps") or []
    total = float(data.get("total_sec") or 0.0)
    grouped: dict[str, dict[str, Any]] = {}
    for item in sorted(steps, key=lambda value: float(value.get("start_sec", 0.0))):
        name = str(item.get("name"))
        entry = grouped.setdefault(
            name, {"sec": 0.0, "count": 0, "start": item.get("start_sec", 0.0), "failed": 0}
        )
        entry["sec"] += float(item.get("sec", 0.0))
        entry["count"] += 1
        entry["failed"] += 1 if item.get("failed") else 0

    lines = []
    header = f"Всего: {total:.1f} с"
    if video_sec:
        header += f" на ролик {video_sec:.1f} с"
    lines.append(header)
    lines.append(f"{'шаг':<34}{'начало, с':>10}{'время, с':>10}{'доля':>7}")
    for name, entry in grouped.items():
        depth = name.count(".")
        label = "  " * depth + name.split(".")[-1]
        if entry["count"] > 1:
            label += f" ×{entry['count']}"
        if entry["failed"]:
            label += " (сбой)"
        share = entry["sec"] / total * 100 if total else 0.0
        lines.append(
            f"{label:<34}{float(entry['start']):>10.1f}{entry['sec']:>10.1f}{share:>6.0f}%"
        )

    attempts = data.get("gemini_attempts") or []
    if attempts:
        lines.append("Попытки Gemini:")
        for item in attempts:
            status = item.get("google_status")
            suffix = f" ({status})" if status else ""
            per_minute = item.get("minute_requests")
            minute = f", за минуту {per_minute}" if per_minute is not None else ""
            lines.append(
                f"  {item.get('model')} #{item.get('attempt')}: {item.get('result')}{suffix}, "
                f"{float(item.get('sec', 0.0)):.1f} с{minute}"
            )
    return "\n".join(lines)
