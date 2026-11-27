import datetime as dt
import uuid
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.plans import UploadMode

LanguageCode = Literal["auto", "ru", "en", "es", "de", "fr", "it", "pt", "tr", "uk", "kk"]
ClipLength = Literal["auto", "lt30", "30_60", "60_90"]


class ProjectOptions(BaseModel):
    """Опции запуска с главного экрана."""

    model_config = ConfigDict(extra="forbid")

    language: LanguageCode = "auto"
    clip_length: ClipLength = "auto"
    # Подсказка «ищи моменты про…» для режима нарезки.
    topic_hint: str | None = Field(default=None, max_length=200)
    # Диапазон исходника в секундах, внутри которого искать клипы.
    range_start_sec: float | None = Field(default=None, ge=0)
    range_end_sec: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _range_is_ordered(self) -> Self:
        start = self.range_start_sec or 0
        if self.range_end_sec is not None and self.range_end_sec <= start:
            raise ValueError("Конец диапазона должен быть позже начала")
        return self


class UploadSource(BaseModel):
    type: Literal["upload"]
    # Идентификатор из ответа POST /uploads/sign. Путь к файлу клиент не передаёт.
    upload_id: uuid.UUID
    filename: str = Field(min_length=1, max_length=255)


class YoutubeSource(BaseModel):
    type: Literal["youtube"]
    url: str = Field(min_length=1, max_length=500)
    rights_confirmed: bool


ProjectSource = Annotated[UploadSource | YoutubeSource, Field(discriminator="type")]


class CreateProjectRequest(BaseModel):
    mode: UploadMode
    title: str | None = Field(default=None, max_length=200)
    options: ProjectOptions = Field(default_factory=ProjectOptions)
    source: ProjectSource


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mode: Literal["review", "clipping"]
    source_type: Literal["upload", "youtube"]
    source_url: str | None
    title: str
    status: str
    duration: float | None
    created_at: dt.datetime


class ProjectListItem(ProjectOut):
    """Карточка в списке: балл и вердикт последней проверки и обложка (если есть)."""

    score: int | None = None
    verdict: Literal["high", "medium", "low"] | None = None
    checked_at: dt.datetime | None = None
    # Подписанная ссылка на кадр ролика; нет — нейтральная подложка.
    cover_url: str | None = None


class ProjectListResponse(BaseModel):
    items: list[ProjectListItem]
