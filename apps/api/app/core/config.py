"""Настройки приложения из переменных окружения и файла .env."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Типизированные настройки. Секреты добавляются на этапах, где они нужны."""

    model_config = SettingsConfigDict(
        # API запускается из apps/api; .env лежит в корне репозитория.
        env_file=("../../.env", ".env"),
        env_file_encoding="utf-8",
        # Пустые значения из .env.example не должны перекрывать значения по умолчанию.
        env_ignore_empty=True,
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Список адресов фронтенда через запятую.
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
