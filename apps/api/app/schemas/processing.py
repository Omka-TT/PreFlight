"""Ответы API очереди обработки и отчёта (этап 5)."""

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel

from app.schemas.review import ReviewReport

# Известная причина ошибки — стабильный код для фронтенда (свой текст на ru/en/ky и кнопка
# «Повторить»). paywall — нет проверок или ролик длиннее тарифа (кнопка «Оплатить»).
# С 08.12.2026 и сбои ИИ: ai_unavailable (сервис недоступен, таймаут, сеть), ai_rate_limited
# (лимит запросов или суточная квота), analysis_failed (ответ ИИ не годится или отклонён).
JobFailReason = Literal[
    "overloaded", "paywall", "ai_unavailable", "ai_rate_limited", "analysis_failed"
]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
# Шаги для экрана обработки. Порядок совпадает с ходом работы воркера.
JobStep = Literal[
    "queued", "download", "probe", "analyze", "transcribe", "ai_review", "report", "done"
]


class JobOut(BaseModel):
    id: uuid.UUID
    status: JobStatus
    step: JobStep
    progress: int
    # Текст для пользователя, по-русски. Технические подробности только в логе воркера.
    error: str | None
    # Можно ли нажать «Проверить» ещё раз после этой ошибки.
    retryable: bool
    attempt: int
    created_at: dt.datetime
    finished_at: dt.datetime | None
    # Оценка оставшегося времени по замерам прошлых проверок, секунды. 0 — «почти готово»,
    # None — задача не активна.
    eta_sec: int | None = None
    reason: JobFailReason | None = None


class RecheckEstimate(BaseModel):
    """Что будет при «Проверить ещё раз»: бесплатно (кеш) или спишется одна проверка."""

    free: bool
    # Сколько проверок можно начать сейчас (бесплатные и оплаченные, за вычетом идущих).
    checks_left: int


class ProjectStatusOut(BaseModel):
    project_id: uuid.UUID
    project_status: str
    job: JobOut | None
    report_id: uuid.UUID | None
    # Кнопка «Проверить» доступна: исходник на месте и активной задачи нет.
    can_start: bool
    source_available: bool
    source_delete_after: dt.datetime | None
    # Только когда отчёт уже есть и длина ролика известна; для первой проверки — None.
    recheck: RecheckEstimate | None = None
    # Новая версия ещё не проверялась, но браузер посчитал хеш, и такой файл уже есть в
    # отчётах: проверка будет из кеша, бесплатно. Окончательно решает хеш воркера.
    first_check_free: bool = False
    version_number: int | None = None


class PublicReviewReport(ReviewReport):
    """Отчёт для пользователя: без внутреннего расхода токенов и долларов."""

    usage: None = None


class ReportOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    video_id: uuid.UUID
    version_number: int
    created_at: dt.datetime
    video_duration_sec: float | None
    # Отчёт взят из кеша: тот же файл уже проверялся той же рубрикой и формулой.
    from_cache: bool
    source_available: bool
    source_delete_after: dt.datetime | None
    report: PublicReviewReport


class PlaybackOut(BaseModel):
    url: str
    expires_in_sec: int
