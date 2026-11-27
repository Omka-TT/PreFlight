import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel

from app.core.plans import PlanName


class UsageOut(BaseModel):
    period: dt.date
    minutes_used: float
    minutes_limit: int


class UploadLimitsOut(BaseModel):
    """Действующие лимиты загрузки: интерфейс проверяет файл до отправки."""

    review_max_file_mb: int
    clipping_max_file_mb: int
    allowed_content_types: list[str]


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str | None
    plan: PlanName
    onboarding_completed: bool
    usage: UsageOut
    upload_limits: UploadLimitsOut
    # Переключатель разработки LIMITS_DISABLED: интерфейс показывает плашку.
    limits_disabled: bool = False


Feature = Literal["calendar", "brand"]


class InterestRequest(BaseModel):
    feature: Feature


class InterestResponse(BaseModel):
    features: list[Feature]
