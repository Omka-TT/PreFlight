"""Версии ролика, сравнение версий, результаты публикации, личная точность, ссылки (этап 7)."""

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.processing import PublicReviewReport

Platform = Literal["tiktok", "youtube_shorts", "instagram_reels"]
Change = Literal["up", "down", "same"]
SHA256_PATTERN = r"^[0-9a-f]{64}$"


class CreateVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=255)
    # SHA-256, посчитанный браузером: только подсказка «уже проверялся», не для списания.
    declared_sha256: str | None = Field(default=None, pattern=SHA256_PATTERN)


class VersionOut(BaseModel):
    video_id: uuid.UUID
    version_number: int
    created_at: dt.datetime
    status: str
    duration_sec: float | None
    report_id: uuid.UUID | None
    score: int | None
    gemini_model: str | None
    source_available: bool


class VersionListOut(BaseModel):
    items: list[VersionOut]


class ScoreDelta(BaseModel):
    key: str
    title: str
    before: int
    after: int
    delta: int
    # up/down — разница больше порога шума; same — внутри шума.
    change: Change
    threshold: float


class AdviceMove(BaseModel):
    id: str
    title: str
    text: str
    before_sec: float | None
    after_sec: float | None
    source: str


class CompareOut(BaseModel):
    project_id: uuid.UUID
    before_video_id: uuid.UUID
    after_video_id: uuid.UUID
    before_version: int
    after_version: int
    total: ScoreDelta
    subscores: list[ScoreDelta]
    criteria: list[ScoreDelta]
    advice_gone: list[AdviceMove]
    advice_remaining: list[AdviceMove]
    advice_new: list[AdviceMove]
    # Разные модели, рубрика или формула: сравнение приблизительное, порог шире.
    approximate: bool
    approximate_reasons: list[str]
    models: tuple[str | None, str | None]
    noise_note: str
    disclaimer: str


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Platform
    # По умолчанию — последняя версия проекта.
    video_id: uuid.UUID | None = None
    views_48h: int | None = Field(default=None, ge=0, le=10_000_000_000)
    views_7d: int | None = Field(default=None, ge=0, le=10_000_000_000)
    published_at: dt.datetime | None = None


class ResultOut(BaseModel):
    id: uuid.UUID
    video_id: uuid.UUID
    version_number: int
    platform: Platform
    views_48h: int | None
    views_7d: int | None
    published_at: dt.datetime | None
    report_id: uuid.UUID | None
    score: int | None
    updated_at: dt.datetime | None


class ResultListOut(BaseModel):
    items: list[ResultOut]


class PlatformAccuracy(BaseModel):
    platform: Platform
    videos: int
    # None, пока данных мало: число совпадений на малой выборке не показываем.
    matches: int | None


class AccuracyOut(BaseModel):
    # Видео, у которых есть балл и просмотры за 48 часов и которые не на медиане.
    videos: int
    matches: int | None
    enough_data: bool
    min_videos: int
    by_platform: list[PlatformAccuracy]
    summary: str
    baseline_note: str
    method_note: str


ShareDays = Literal[1, 7, 30]


class CreateShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: ShareDays = 7
    video_id: uuid.UUID | None = None


class ShareOut(BaseModel):
    id: uuid.UUID
    version_number: int
    created_at: dt.datetime
    expires_at: dt.datetime
    revoked_at: dt.datetime | None
    view_count: int
    active: bool


class CreatedShareOut(ShareOut):
    # Токен показывается один раз: в базе только его хеш.
    token: str


class ShareListOut(BaseModel):
    items: list[ShareOut]


class PublicReportOut(BaseModel):
    title: str
    version_number: int
    checked_at: dt.datetime
    expires_at: dt.datetime
    video_duration_sec: float | None
    report: PublicReviewReport
    # Маркеры CSV по ссылке — только если у автора оплаченный доступ.
    markers_available: bool = False


class PublicOfferOut(BaseModel):
    key: str
    plan: str
    price: int
    currency: str
    days: int
    reviews: int
    reviews_every_days: int | None
    max_video_sec: int
    max_file_mb: int
    # Сообщений тренеру за оплаченный период.
    coach_messages: int


class PublicPlansOut(BaseModel):
    """Предложение для лендинга (значения — config/plans.yaml, раздел billing)."""

    price: int
    currency: str
    days: int
    paid_reviews: int
    # Проверки обновляются каждые столько дней (30 — «в месяц»); None — на весь срок.
    paid_reviews_every_days: int | None
    paid_max_video_sec: int
    paid_coach_messages: int
    free_reviews: int
    free_max_video_sec: int
    free_max_file_mb: int
    # Сообщений тренеру бесплатно — за календарный месяц UTC.
    free_coach_messages: int
    # Все платные тарифы (Creator, Pro); поля выше — Creator, для совместимости.
    offers: list[PublicOfferOut] = []
