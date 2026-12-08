"""Оценка оставшегося времени проверки для экрана обработки — по реальным замерам.

Пока замеров мало: base_sec + per_video_sec × длительность ролика (config/processing.yaml,
раздел eta). Когда успешных проверок не меньше min_samples, оценка — медиана их
фактического времени (jobs.payload.timings, без проверок из кеша): по замерам 24.11.2026
время почти не зависит от длины ролика (15 с — 1:47, 54 с — 1:39), его определяют
задержки сети и Gemini. Берутся только числа времени, без данных пользователей; набор
запоминается в процессе на cache_sec, чтобы опрос статуса раз в 2 с не нагружал базу.
"""

import datetime as dt
import statistics
import threading
import time
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.processing_config import EtaConfig
from app.db.models import Job

Sample = tuple[float, float]  # (длительность ролика, полное время проверки), секунды

_lock = threading.Lock()
_cache: tuple[float, list[Sample]] | None = None


def recent_samples(
    db: Session, config: EtaConfig, *, clock: Callable[[], float] = time.monotonic
) -> list[Sample]:
    global _cache
    with _lock:
        if _cache is not None and clock() - _cache[0] < config.cache_sec:
            return list(_cache[1])
    jobs = db.scalars(
        select(Job)
        .where(Job.kind == "review", Job.status == "succeeded")
        .order_by(Job.finished_at.desc())
        .limit(config.samples * 3)
    ).all()
    samples: list[Sample] = []
    for job in jobs:
        timings = (job.payload or {}).get("timings")
        if not isinstance(timings, dict) or timings.get("from_cache"):
            continue
        video = timings.get("video_sec")
        total = timings.get("total_sec")
        if isinstance(video, int | float) and isinstance(total, int | float) and video > 0:
            samples.append((float(video), float(total)))
        if len(samples) >= config.samples:
            break
    with _lock:
        _cache = (clock(), samples)
    return samples


def reset_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def estimate_total_sec(video_sec: float | None, samples: list[Sample], config: EtaConfig) -> float:
    def model(seconds: float) -> float:
        return config.base_sec + config.per_video_sec * seconds

    if video_sec is None:
        video_sec = (
            statistics.median(video for video, _total in samples)
            if samples
            else config.default_video_sec
        )
    if len(samples) >= config.min_samples:
        return statistics.median(total for _video, total in samples)
    return model(video_sec)


def remaining_sec(
    job: Job, total_sec: float, now: dt.datetime, started_at: dt.datetime | None
) -> int | None:
    """Сколько осталось: для задачи в очереди — всё время, в работе — за вычетом прошедшего.

    0 — оценка исчерпана («почти готово»). None — задача не активна.
    """
    if job.status == "queued":
        return round(total_sec)
    if job.status != "running" or started_at is None:
        return None
    elapsed = (now - started_at).total_seconds()
    return max(round(total_sec - elapsed), 0)
