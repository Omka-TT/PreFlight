"""Параметры внешних сервисов ИИ из config/ai.yaml."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.pricing import PriceTable


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TranscriptionConfig(_Strict):
    endpoint: str = Field(min_length=1)
    # Cloudflare Workers AI: {account_id} и {model} подставляются из .env.
    cloudflare_endpoint: str = Field(min_length=1)
    max_file_mb: float = Field(gt=0)
    timeout_sec: float = Field(gt=0)
    max_attempts: int = Field(ge=1, le=10)
    backoff_sec: float = Field(ge=0)
    max_retry_after_sec: float = Field(ge=0)


class AiReviewConfig(_Strict):
    api_version: str = Field(min_length=1)
    max_video_sec: float = Field(gt=0)
    fps: float = Field(gt=0, le=10)
    seed: int
    thinking_level: Literal["minimal", "low", "medium", "high", "xhigh"]
    max_output_tokens: int = Field(ge=256)
    max_attempts: int = Field(ge=1, le=5)
    request_timeout_sec: float = Field(gt=0)
    files_timeout_sec: float = Field(gt=0)
    file_ready_timeout_sec: float = Field(gt=0)
    retry_delays_sec: tuple[float, ...] = Field(max_length=10)
    model_time_budget_sec: float = Field(gt=0)
    total_time_budget_sec: float = Field(gt=0)
    unavailable_cooldown_sec: float = Field(ge=0)
    quota_cooldown_sec: float = Field(ge=0)
    sticky_model_sec: float = Field(ge=0)
    cooling_request_timeout_sec: float = Field(gt=0)
    backoff_sec: float = Field(ge=0)


class TranscriptionPrice(_Strict):
    usd_per_minute: float = Field(ge=0)
    min_billed_sec: float = Field(ge=0)


class CostConfig(_Strict):
    # Оценка до запуска (консервативная): Groq и цена Gemini 2027 года.
    whisper_usd_per_hour: float = Field(ge=0)
    whisper_min_billed_sec: float = Field(ge=0)
    gemini_input_usd_per_million: float = Field(ge=0)
    gemini_output_usd_per_million: float = Field(ge=0)
    gemini_tokens_per_frame_low: int = Field(ge=0)
    gemini_tokens_per_image_low: int = Field(ge=0)
    gemini_audio_tokens_per_sec: int = Field(ge=0)
    gemini_prompt_tokens_estimate: int = Field(ge=0)
    gemini_output_tokens_estimate: int = Field(ge=0)
    # Фактический расход (reports.report.usage): по провайдеру речи и ответившей модели.
    transcription_prices: dict[str, TranscriptionPrice]
    gemini_prices: PriceTable


class ModelLimit(_Strict):
    # Запросов в минуту и в сутки на бесплатном уровне (по каждой модели отдельно).
    rpm: int = Field(ge=1)
    rpd: int = Field(ge=1)


class QuotaConfig(_Strict):
    # Часовой пояс суточного сброса квот Google.
    reset_timezone: str = Field(min_length=1)
    # Файл состояния квот относительно корня репозитория (общий для API и воркера).
    state_file: str = Field(min_length=1)
    # Сколько ждать места в минутном лимите, прежде чем идти к следующей модели.
    rpm_max_wait_sec: float = Field(ge=0)
    models: dict[str, ModelLimit]

    @field_validator("reset_timezone")
    @classmethod
    def _zone_exists(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Неизвестный часовой пояс: {value}") from exc
        return value


class AiConfig(_Strict):
    transcription: TranscriptionConfig
    ai_review: AiReviewConfig
    forbidden_phrases: tuple[str, ...] = Field(min_length=1)
    loudness_patterns: tuple[str, ...] = ()
    cost: CostConfig
    quotas: QuotaConfig

    @field_validator("forbidden_phrases", "loudness_patterns")
    @classmethod
    def _patterns_compile(cls, phrases: tuple[str, ...]) -> tuple[str, ...]:
        for phrase in phrases:
            re.compile(phrase)
        return phrases


def load_ai_config(config_dir: Path) -> AiConfig:
    with (config_dir / "ai.yaml").open(encoding="utf-8") as file:
        return AiConfig.model_validate(yaml.safe_load(file))


@lru_cache
def get_ai_config() -> AiConfig:
    from app.core.config import get_settings

    return load_ai_config(get_settings().config_dir)
