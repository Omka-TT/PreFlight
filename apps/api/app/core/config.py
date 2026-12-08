"""Настройки приложения из переменных окружения и файла .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigurationError(RuntimeError):
    """Не задана обязательная настройка."""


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
    # Переключатель для разработки: дневной лимит сообщений тренера и лимит минут
    # (проверок) не действуют. Только при APP_ENV=development, иначе API и воркер не
    # запускаются (check_limits_switch). Второе имя переменной — DEV_NO_LIMITS.
    limits_disabled: bool = Field(
        default=False, validation_alias=AliasChoices("LIMITS_DISABLED", "DEV_NO_LIMITS")
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Список адресов фронтенда через запятую.
    cors_origins: str = "http://localhost:3000"
    # Адреса прокси, которым API верит в X-Forwarded-For (через запятую; «*» — любой).
    # На сервере API доступен только Caddy внутри сети Docker, поэтому там «*».
    # Пусто — заголовок не читается (разработка без прокси).
    trusted_proxy_ips: str = ""
    # Каталог с YAML-конфигами (тарифы, веса оценки) относительно apps/api.
    config_dir: Path = Path("../../config")

    # Supabase
    supabase_url: str | None = None
    # Нужен только проектам со старой схемой подписи (HS256). При JWKS оставить пустым.
    supabase_jwt_secret: SecretStr | None = None
    supabase_jwt_audience: str = "authenticated"
    # Ключ service role / secret: только для бэкенда, даёт полный доступ к Storage.
    supabase_service_role_key: SecretStr | None = None
    storage_bucket: str = "videos"
    # Обложки проектов (миграция 0007): отдельный приватный бакет.
    covers_bucket: str = "covers"
    # Чеки об оплате (миграция 0008): приватный бакет.
    receipts_bucket: str = "receipts"
    # Оплата: сейчас только QR с подтверждением админа в Telegram (docs/payments-qr-telegram.md).
    billing_provider: Literal["manual_qr"] = "manual_qr"
    telegram_bot_token: SecretStr | None = None
    # Кому бот пишет о платежах и чьи нажатия «Подтвердить»/«Отклонить» принимаются.
    telegram_admin_chat_id: int | None = None
    # Секрет вебхука: Telegram присылает его в заголовке X-Telegram-Bot-Api-Secret-Token.
    telegram_webhook_secret: SecretStr | None = None
    # Соль хеша почты для счёта бесплатных проверок (free_allowances). В production
    # обязательна и не меняется: со сменой соли счётчики начнутся заново.
    free_allowance_salt: SecretStr | None = None
    # Отчёты об ошибках (Sentry): без DSN выключено. Окружение по умолчанию — APP_ENV.
    sentry_dsn: SecretStr | None = None
    sentry_environment: str | None = None
    sentry_release: str | None = None
    # Доля запросов с замером скорости (0 — только ошибки; на бесплатном тарифе бережём квоту).
    sentry_traces_sample_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    # Распознавание речи (Groq или Cloudflare Workers AI) и оценка видео (Gemini). Названия
    # моделей только из .env; у Cloudflare WHISPER_MODEL — @cf/openai/whisper-large-v3-turbo.
    transcription_provider: Literal["groq", "cloudflare"] = "groq"
    groq_api_key: SecretStr | None = None
    cloudflare_account_id: str | None = None
    # Токен API с правами Workers AI Read и Edit (шаблон «Workers AI» в панели Cloudflare).
    cloudflare_ai_token: SecretStr | None = None
    whisper_model: str | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    # Запасные модели через запятую: пробуются по порядку, если основная перегружена.
    gemini_fallback_models: str | None = None
    # ИИ-тренер (этап 6): провайдер gemini или anthropic, модели только из .env.
    agent_provider: Literal["gemini", "anthropic"] | None = None
    agent_model: str | None = None
    # Запасные модели через запятую (Gemini): пробуются по порядку при перегрузке.
    agent_fallback_models: str | None = None
    anthropic_api_key: SecretStr | None = None
    # Строка подключения Session pooler (порт 5432).
    database_url: SecretStr | None = None
    # Пулы соединений (Supabase Session pooler: общий лимит клиентов, на Free — 15).
    # Сумма по процессам: API 3+2, воркер 2+0, Alembic 1 (NullPool) = 8, остальное —
    # запас на перезапуск uvicorn --reload (старый и новый процесс), psql и скрипты.
    db_pool_size: int = Field(default=3, ge=1, le=20)
    db_max_overflow: int = Field(default=2, ge=0, le=20)
    worker_db_pool_size: int = Field(default=2, ge=1, le=10)
    worker_db_max_overflow: int = Field(default=0, ge=0, le=10)
    # Сколько ждать свободного соединения, прежде чем ответить «база занята».
    db_pool_timeout_sec: float = Field(default=10, gt=0, le=60)
    # Соединение старше этого пересоздаётся: пулер может закрыть простаивающее.
    db_pool_recycle_sec: int = Field(default=300, ge=30, le=3600)
    # Соединение, вернувшееся в пул раньше этого срока, отдаётся без проверки SELECT 1:
    # каждая проверка — обращение к далёкой базе (около 440 мс, замер 24.11.2026).
    db_ping_idle_sec: float = Field(default=30, ge=0, le=600)
    # Подключение к далёкой базе занимает 2-7 с (замеры 24-25.11.2026).
    db_connect_timeout_sec: int = Field(default=20, ge=5, le=60)
    # Предел одного SQL-запроса (аудит 01.12.2026): медленная база не держит запрос API
    # бесконечно — через 30 с ответ 503 «База данных сейчас перегружена». У воркера 60 с.
    db_statement_timeout_sec: int = Field(default=30, ge=5, le=300)
    worker_db_statement_timeout_sec: int = Field(default=60, ge=5, le=600)

    def check_limits_switch(self) -> None:
        """Лимиты можно выключить только при разработке: иначе запуск прерывается."""
        if self.limits_disabled and self.app_env != "development":
            raise ConfigurationError(
                "LIMITS_DISABLED (DEV_NO_LIMITS) включён при APP_ENV="
                f"{self.app_env}: выключать лимиты можно только при APP_ENV=development. "
                "Уберите переменную из .env"
            )

    def check_production(self) -> None:
        """При APP_ENV=production API и воркер не стартуют без обязательных переменных."""
        if self.app_env != "production":
            return
        required: dict[str, object] = {
            "DATABASE_URL": self.database_url,
            "SUPABASE_URL": self.supabase_url,
            "SUPABASE_SERVICE_ROLE_KEY": self.supabase_service_role_key,
            "FREE_ALLOWANCE_SALT": self.free_allowance_salt,
            "WHISPER_MODEL": self.whisper_model,
            "GEMINI_API_KEY": self.gemini_api_key,
            "GEMINI_MODEL": self.gemini_model,
            "AGENT_PROVIDER": self.agent_provider,
            "AGENT_MODEL": self.agent_model,
            "TELEGRAM_BOT_TOKEN": self.telegram_bot_token,
            "TELEGRAM_ADMIN_CHAT_ID": self.telegram_admin_chat_id,
            "TELEGRAM_WEBHOOK_SECRET": self.telegram_webhook_secret,
        }
        if self.transcription_provider == "cloudflare":
            required["CLOUDFLARE_ACCOUNT_ID"] = self.cloudflare_account_id
            required["CLOUDFLARE_AI_TOKEN"] = self.cloudflare_ai_token
        else:
            required["GROQ_API_KEY"] = self.groq_api_key
        if self.agent_provider == "anthropic":
            required["ANTHROPIC_API_KEY"] = self.anthropic_api_key
        missing = [name for name, value in required.items() if not _filled(value)]
        problems = [f"не заданы: {', '.join(missing)}"] if missing else []
        origins = self.cors_origin_list
        if not origins or any(
            not origin.startswith("https://") or "localhost" in origin for origin in origins
        ):
            problems.append("CORS_ORIGINS — только адреса https:// своего домена")
        if problems:
            raise ConfigurationError(
                "APP_ENV=production, но "
                + "; ".join(problems)
                + ". Образец — .env.production.example"
            )

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [item.strip() for item in self.trusted_proxy_ips.split(",") if item.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_base_url(self) -> str:
        if not self.supabase_url:
            raise ConfigurationError("Не задана переменная SUPABASE_URL")
        return self.supabase_url.rstrip("/")

    @property
    def supabase_issuer(self) -> str:
        return f"{self.supabase_base_url}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_issuer}/.well-known/jwks.json"

    def require_secret(self, name: str) -> str:
        """Значение секрета или понятная ошибка, если он не задан в .env."""
        value = getattr(self, name)
        if not isinstance(value, SecretStr) or not value.get_secret_value().strip():
            raise ConfigurationError(f"Не задана переменная {name.upper()} в .env")
        return value.get_secret_value().strip()

    def require_model(self, name: str) -> str:
        """Название модели из .env. Значений по умолчанию в коде нет намеренно."""
        value = getattr(self, name)
        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(
                f"Не задана переменная {name.upper()} в .env (рекомендуемое значение — в README)"
            )
        return value.strip()

    @property
    def gemini_fallback_model_list(self) -> list[str]:
        raw = self.gemini_fallback_models or ""
        return [name.strip() for name in raw.split(",") if name.strip()]

    @property
    def agent_fallback_model_list(self) -> list[str]:
        raw = self.agent_fallback_models or ""
        return [name.strip() for name in raw.split(",") if name.strip()]

    def require_agent_provider(self) -> Literal["gemini", "anthropic"]:
        if self.agent_provider is None:
            raise ConfigurationError(
                "Не задана переменная AGENT_PROVIDER в .env (gemini или anthropic)"
            )
        return self.agent_provider

    @property
    def sqlalchemy_database_url(self) -> str:
        """Строка подключения с драйвером psycopg 3 (Supabase выдаёт её без драйвера)."""
        if self.database_url is None:
            raise ConfigurationError("Не задана переменная DATABASE_URL")
        url = self.database_url.get_secret_value()
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.check_limits_switch()
    settings.check_production()
    return settings


def _filled(value: object) -> bool:
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value().strip())
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None


def limits_disabled() -> bool:
    """Лимиты выключены переключателем разработки (проверено при запуске)."""
    return get_settings().limits_disabled
