"""Тарифы и лимиты из config/plans.yaml."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import get_settings

PlanName = Literal["free", "starter", "pro"]
PLAN_NAMES: tuple[PlanName, ...] = get_args(PlanName)


class PlanLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    minutes_per_month: int = Field(ge=0)
    export_max_height: int = Field(gt=0)
    watermark: bool
    clip_retention_days: int = Field(gt=0)
    editor: Literal["text_only", "full"]
    brand_kits: int = Field(ge=0)
    reframe: Literal["basic", "speaker_tracking"]
    publishing: bool
    coach_messages_per_day: int = Field(ge=0)


UploadMode = Literal["review", "clipping"]

BYTES_IN_MB = 1024 * 1024


class UploadLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    storage_max_file_mb: int = Field(gt=0)
    review_max_file_mb: int = Field(gt=0)
    clipping_max_file_mb: int = Field(gt=0)
    allowed_content_types: tuple[str, ...] = Field(min_length=1)

    def max_file_mb(self, mode: UploadMode) -> int:
        """Действующий лимит: меньшее из лимита режима и предела хранилища."""
        mode_limit = self.review_max_file_mb if mode == "review" else self.clipping_max_file_mb
        return min(mode_limit, self.storage_max_file_mb)

    def max_file_bytes(self, mode: UploadMode) -> int:
        return self.max_file_mb(mode) * BYTES_IN_MB


class BillingOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan: PlanName
    price: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    days: int = Field(gt=0)
    reviews: int = Field(gt=0)
    # Проверки обновляются каждые столько дней (30 — «в месяц»); None — reviews на весь срок.
    reviews_every_days: int | None = Field(default=None, gt=0)


class FreeAllowanceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reviews_lifetime: int = Field(ge=0)
    max_video_sec: int = Field(gt=0)
    max_file_mb: int = Field(gt=0)


class ReceiptConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_mb: int = Field(gt=0)
    content_types: tuple[str, ...] = Field(min_length=1)

    @property
    def max_bytes(self) -> int:
        return self.max_mb * BYTES_IN_MB


class BillingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    offer: BillingOffer
    free: FreeAllowanceConfig
    paid_max_video_sec: int = Field(gt=0)
    receipt: ReceiptConfig


class PlansConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plans: dict[PlanName, PlanLimits]
    upload: UploadLimits
    billing: BillingConfig

    @model_validator(mode="after")
    def _all_plans_present(self) -> "PlansConfig":
        missing = [name for name in PLAN_NAMES if name not in self.plans]
        if missing:
            raise ValueError(f"В plans.yaml нет тарифов: {', '.join(missing)}")
        return self

    def limits_for(self, plan: str) -> PlanLimits:
        """Лимиты тарифа; неизвестное значение трактуется как free (самый строгий)."""
        for name in PLAN_NAMES:
            if name == plan:
                return self.plans[name]
        return self.plans["free"]


def load_plans(config_dir: Path) -> PlansConfig:
    path = config_dir / "plans.yaml"
    with path.open(encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    return PlansConfig.model_validate(raw)


@lru_cache
def get_plans() -> PlansConfig:
    return load_plans(get_settings().config_dir)
