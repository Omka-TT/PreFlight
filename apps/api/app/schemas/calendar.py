"""Контент-план («Календарь»): публикация проекта или слот под идею (миграция 0010)."""

import datetime as dt
import uuid
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.brand import FreeText

PostPlatform = Literal["tiktok", "instagram_reels", "youtube_shorts"]
PostStatus = Literal["planned", "published"]
TITLE_MAX = 120
NOTE_MAX = 500
# Самый длинный запрос календаря: месяц с хвостами соседних недель.
MAX_RANGE_DAYS = 62


class PostIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID | None = None
    title: FreeText = Field(default="", max_length=TITLE_MAX)
    note: FreeText = Field(default="", max_length=NOTE_MAX)
    platform: PostPlatform
    planned_date: dt.date
    planned_time: dt.time | None = None
    status: PostStatus = "planned"

    @model_validator(mode="after")
    def _subject(self) -> Self:
        if self.project_id is None and not self.title:
            raise ValueError("Выбери проект или напиши идею")
        return self


class PostPatch(BaseModel):
    """Изменение пункта: только переданные поля."""

    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID | None = None
    title: FreeText | None = Field(default=None, max_length=TITLE_MAX)
    note: FreeText | None = Field(default=None, max_length=NOTE_MAX)
    platform: PostPlatform | None = None
    planned_date: dt.date | None = None
    planned_time: dt.time | None = None
    status: PostStatus | None = None


class PostProject(BaseModel):
    id: uuid.UUID
    title: str
    # Балл последней проверенной версии (None — ещё не проверялся).
    score: int | None = None
    verdict: str | None = None
    cover_url: str | None = None


class PostOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    title: str
    note: str
    platform: PostPlatform
    planned_date: dt.date
    planned_time: dt.time | None
    status: PostStatus
    # Проект пункта (удалённый проект — None, пункт остаётся идеей со своим названием).
    project: PostProject | None = None


class CalendarOut(BaseModel):
    date_from: dt.date
    date_to: dt.date
    items: list[PostOut]
