import datetime as dt
import unicodedata
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.core.plans import PlanName


class UsageOut(BaseModel):
    period: dt.date
    minutes_used: float
    minutes_limit: int


class ChecksOut(BaseModel):
    """Счётчик проверок для сайдбара."""

    free_total: int
    free_left: int
    paid_active: bool
    paid_left: int
    paid_limit: int
    paid_ends_at: dt.datetime | None
    # Сколько проверок можно начать сейчас (за вычетом уже идущих).
    available: int
    # Предел длины ролика: бесплатно и с оплатой.
    free_max_video_sec: int
    paid_max_video_sec: int


class UploadLimitsOut(BaseModel):
    """Действующие лимиты загрузки: интерфейс проверяет файл до отправки."""

    # Лимит файла для этого пользователя: без оплаченного доступа — бесплатный.
    review_max_file_mb: int
    clipping_max_file_mb: int
    # Лимит с оплаченным доступом: подсказка «с оплатой — до …» без лишнего запроса.
    paid_max_file_mb: int = 0
    allowed_content_types: list[str]


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str | None
    # Как обращаться (онбординг или «Настройки»); нет — интерфейс показывает почту.
    display_name: str | None = None
    # Язык интерфейса, разборов и тренера (ky, ru, en).
    locale: str = "ru"
    plan: PlanName
    onboarding_completed: bool
    # Согласие с условиями и политикой (дата хранится в профиле).
    terms_accepted: bool = False
    usage: UsageOut
    checks: ChecksOut
    upload_limits: UploadLimitsOut
    # Переключатель разработки LIMITS_DISABLED: интерфейс показывает плашку.
    limits_disabled: bool = False


Feature = Literal["calendar", "brand"]


class LocaleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: Literal["ky", "ru", "en"]


class UpsellOut(BaseModel):
    """Подсказка о тарифе в момент ценности; текст — в интерфейсе по виду."""

    id: uuid.UUID
    kind: Literal["first_report", "score_improved", "one_free_left"]
    # Для «оценка выросла» — на сколько баллов.
    delta: float | None = None


class UpsellResponse(BaseModel):
    upsell: UpsellOut | None


class UpsellActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["shown", "dismissed", "clicked"]


class InterestRequest(BaseModel):
    feature: Feature


class InterestResponse(BaseModel):
    features: list[Feature]


Platform = Literal["tiktok", "youtube_shorts", "instagram_reels"]
Niche = Literal[
    "games", "education", "beauty", "business", "humor", "travel", "food", "sport", "other"
]
Goal = Literal["first_followers", "more_views", "better_quality", "sales", "try"]


class ConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Только true: без согласия запрос не имеет смысла.
    accept_terms: Literal[True]


DISPLAY_NAME_MAX = 40


def clean_display_name(value: object) -> str | None:
    """Имя без управляющих и невидимых символов, пробелы схлопнуты; пустое — None."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Имя должно быть строкой")
    visible = "".join(" " if char.isspace() else char for char in value if not _invisible(char))
    cleaned = " ".join(visible.split())
    if len(cleaned) > DISPLAY_NAME_MAX:
        raise ValueError(f"Имя — не длиннее {DISPLAY_NAME_MAX} символов")
    return cleaned or None


def _invisible(char: str) -> bool:
    return unicodedata.category(char) in {"Cc", "Cf", "Co", "Cs", "Cn"} and not char.isspace()


DisplayName = Annotated[str | None, BeforeValidator(clean_display_name)]


class DisplayNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName = None


class OnboardingRequest(BaseModel):
    """Три шага после регистрации. Согласие обязательно и здесь: вход через Google."""

    model_config = ConfigDict(extra="forbid")

    accept_terms: Literal[True]
    data_improvement_consent: bool = False
    platforms: list[Platform] = Field(min_length=1, max_length=3)
    niche: Niche
    goal: Goal
    # Последний шаг «Как к тебе обращаться?» — по желанию.
    display_name: DisplayName = None


class DeleteDataRequest(BaseModel):
    """«Удалить все мои данные». Подтверждение словом защищает от случайного запроса."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal["delete"]
    # Вместе с данными удалить и сам аккаунт (вход, профиль).
    delete_account: bool = False


class DeleteDataResponse(BaseModel):
    projects: int
    files: int
    account_deleted: bool
