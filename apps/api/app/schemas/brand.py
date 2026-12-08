"""Профиль канала («Бренд»): ниша, аудитория, тон, цель, платформы (миграция 0010)."""

import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

BrandNiche = Literal[
    "games",
    "education",
    "beauty",
    "business",
    "humor",
    "travel",
    "food",
    "sport",
    "lifestyle",
    "expert",
    "other",
]
BrandTone = Literal["friendly", "provocative", "calm_expert", "energetic", "humorous", "other"]
BrandGoal = Literal["followers", "sales", "reach", "other"]
BrandPlatform = Literal["tiktok", "instagram_reels", "youtube_shorts"]

NICHE_DETAILS_MAX = 200
AUDIENCE_MAX = 400
TONE_DETAILS_MAX = 200


def clean_free_text(value: str) -> str:
    """Свободный текст автора: без управляющих и невидимых символов, пробелы схлопнуты."""
    visible = "".join(
        " " if char.isspace() else char
        for char in value
        if char.isspace() or unicodedata.category(char) not in {"Cc", "Cf", "Co", "Cs", "Cn"}
    )
    return " ".join(visible.split())


FreeText = Annotated[str, AfterValidator(clean_free_text)]


class BrandProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    niche: BrandNiche | None = None
    niche_details: FreeText = Field(default="", max_length=NICHE_DETAILS_MAX)
    audience: FreeText = Field(default="", max_length=AUDIENCE_MAX)
    tone: BrandTone | None = None
    tone_details: FreeText = Field(default="", max_length=TONE_DETAILS_MAX)
    goal: BrandGoal | None = None
    platforms: list[BrandPlatform] = Field(default_factory=list, max_length=3)


class BrandProfileOut(BrandProfileIn):
    # Заполнен ли профиль хоть чем-то (для подсказки на странице и в тренере).
    filled: bool = False
