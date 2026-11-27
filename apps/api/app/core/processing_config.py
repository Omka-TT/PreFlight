"""Параметры очереди и обработки из config/processing.yaml."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkerConfig(_Strict):
    poll_interval_sec: float = Field(gt=0)
    heartbeat_interval_sec: float = Field(gt=0)
    stale_after_sec: float = Field(gt=0)
    max_attempts: int = Field(ge=1, le=5)
    cleanup_interval_sec: float = Field(gt=0)
    persist_retry_delays_sec: tuple[float, ...] = Field(max_length=10)


class RetentionConfig(_Strict):
    source_hours: float = Field(gt=0)
    orphan_upload_hours: float = Field(gt=0)


class PlaybackConfig(_Strict):
    url_ttl_sec: int = Field(ge=60, le=86_400)


class DownloadConfig(_Strict):
    max_bytes: int = Field(gt=0)


class EtaConfig(_Strict):
    base_sec: float = Field(ge=0)
    per_video_sec: float = Field(ge=0)
    default_video_sec: float = Field(gt=0)
    samples: int = Field(ge=1, le=200)
    min_samples: int = Field(ge=1)
    cache_sec: float = Field(ge=0)


class CoverConfig(_Strict):
    # Моменты ролика, из которых берётся первый не тёмный кадр.
    times_sec: list[float] = Field(min_length=1)
    # Средняя яркость кадра 0-255, ниже которой кадр считается тёмным.
    min_brightness: float = Field(ge=0, le=255)
    max_side_px: int = Field(ge=64, le=1920)
    # Качество JPEG по шкале ffmpeg (меньше — лучше); следующее — если файл больше max_bytes.
    qualities: list[int] = Field(min_length=1)
    max_bytes: int = Field(gt=0)
    timeout_sec: float = Field(gt=0)
    # Срок жизни подписанной ссылки на обложку в списке проектов.
    url_ttl_sec: int = Field(ge=60, le=86_400)


class ProcessingConfig(_Strict):
    worker: WorkerConfig
    retention: RetentionConfig
    playback: PlaybackConfig
    download: DownloadConfig
    eta: EtaConfig
    cover: CoverConfig


def load_processing_config(config_dir: Path) -> ProcessingConfig:
    with (config_dir / "processing.yaml").open(encoding="utf-8") as file:
        return ProcessingConfig.model_validate(yaml.safe_load(file))


@lru_cache
def get_processing_config() -> ProcessingConfig:
    from app.core.config import get_settings

    return load_processing_config(get_settings().config_dir)
