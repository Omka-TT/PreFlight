"""Параметры видео-пайплайна из config/pipeline.yaml."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Orientation = Literal["vertical", "square", "horizontal"]
PipelineMode = Literal["review", "clipping"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModeValidation(_Strict):
    min_duration_sec: float = Field(ge=0)
    max_duration_sec: float = Field(gt=0)
    allowed_orientations: tuple[Orientation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _range_is_ordered(self) -> Self:
        if self.max_duration_sec <= self.min_duration_sec:
            raise ValueError("max_duration_sec должен быть больше min_duration_sec")
        return self


class ValidationConfig(_Strict):
    allowed_formats: tuple[str, ...] = Field(min_length=1)
    square_tolerance: float = Field(ge=0, lt=1)
    review: ModeValidation
    clipping: ModeValidation

    def for_mode(self, mode: PipelineMode) -> ModeValidation:
        return self.review if mode == "review" else self.clipping


class ExtractionConfig(_Strict):
    hook_seconds: float = Field(gt=0)
    frames_min: int = Field(ge=1)
    frames_max: int = Field(ge=1)
    seconds_per_frame: float = Field(gt=0)
    frame_max_side_px: int = Field(ge=64)
    audio_sample_rate: int = Field(ge=8000)
    # Короткая сторона копии для ИИ, если ролик не MP4 с H.264 (например, HEVC с iPhone).
    model_copy_side_px: int = Field(ge=240, multiple_of=2)

    @model_validator(mode="after")
    def _frames_range_is_ordered(self) -> Self:
        if self.frames_max < self.frames_min:
            raise ValueError("frames_max не может быть меньше frames_min")
        return self


class MetricsConfig(_Strict):
    silence_noise_db: float = Field(lt=0)
    silence_min_duration_sec: float = Field(gt=0)
    scene_threshold: float = Field(gt=0)
    true_peak_limit_dbtp: float = Field(le=0)
    motion_sample_fps: float = Field(gt=0)
    motion_frame_width_px: int = Field(ge=16)
    # Ширина уменьшенной копии для поиска склеек; 0 — искать по исходнику.
    cuts_proxy_width: int = Field(ge=0)


class TimeoutsConfig(_Strict):
    probe_sec: float = Field(gt=0)
    base_sec: float = Field(gt=0)
    per_media_second: float = Field(ge=0)

    def for_duration(self, duration_sec: float) -> float:
        return self.base_sec + max(duration_sec, 0) * self.per_media_second


class PipelineConfig(_Strict):
    validation: ValidationConfig
    extraction: ExtractionConfig
    metrics: MetricsConfig
    timeouts: TimeoutsConfig


def load_pipeline_config(config_dir: Path) -> PipelineConfig:
    with (config_dir / "pipeline.yaml").open(encoding="utf-8") as file:
        raw = yaml.safe_load(file)
    return PipelineConfig.model_validate(raw)


@lru_cache
def get_pipeline_config() -> PipelineConfig:
    # Импорт здесь, чтобы модуль можно было использовать без настроек приложения.
    from app.core.config import get_settings

    return load_pipeline_config(get_settings().config_dir)
