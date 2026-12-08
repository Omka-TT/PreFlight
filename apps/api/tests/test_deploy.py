"""Выкладка: адрес клиента за прокси, обязательные переменные production, документация API."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import ConfigurationError, Settings, get_settings
from app.core.rate_limit import RateLimiter
from app.main import create_app
from app.routers.public import get_public_limiter


class RecordingLimiter(RateLimiter):
    def __init__(self) -> None:
        super().__init__(limit=100, window_sec=60)
        self.keys: list[str] = []

    def allow(self, key: str) -> bool:
        self.keys.append(key)
        return True


def _client_key(app: FastAPI, headers: dict[str, str]) -> str:
    limiter = RecordingLimiter()
    app.dependency_overrides[get_public_limiter] = lambda: limiter
    with TestClient(app) as client:
        client.get("/api/v1/public/reports/нет-такой-ссылки", headers=headers)
    return limiter.keys[-1]


def test_real_client_ip_behind_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "*")
    get_settings.cache_clear()
    app = create_app()
    assert _client_key(app, {"X-Forwarded-For": "203.0.113.7"}) == "203.0.113.7"


def test_forwarded_header_is_ignored_without_trusted_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Без прокси подделанный заголовок не меняет адрес: лимит не обойти.
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "10.0.0.1")
    get_settings.cache_clear()
    app = create_app()
    assert _client_key(app, {"X-Forwarded-For": "203.0.113.7"}) == "testclient"


def _production(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "production",
        "database_url": SecretStr("postgresql://u:p@db:5432/postgres"),
        "supabase_url": "https://x.supabase.co",
        "supabase_service_role_key": SecretStr("k"),
        "free_allowance_salt": SecretStr("s"),
        "groq_api_key": SecretStr("k"),
        "whisper_model": "m",
        "gemini_api_key": SecretStr("k"),
        "gemini_model": "m",
        "agent_provider": "gemini",
        "agent_model": "m",
        "telegram_bot_token": SecretStr("t"),
        "telegram_admin_chat_id": 1,
        "telegram_webhook_secret": SecretStr("w"),
        "cors_origins": "https://preflight.example",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_production_requires_secrets_and_https_origins() -> None:
    _production().check_production()
    with pytest.raises(ConfigurationError) as missing:
        _production(
            free_allowance_salt=SecretStr(" "), telegram_webhook_secret=None
        ).check_production()
    assert "FREE_ALLOWANCE_SALT" in str(missing.value)
    assert "TELEGRAM_WEBHOOK_SECRET" in str(missing.value)
    with pytest.raises(ConfigurationError, match="CORS_ORIGINS"):
        _production(cors_origins="http://localhost:3000").check_production()
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        _production(agent_provider="anthropic", anthropic_api_key=None).check_production()
    # Разработка ничего не требует.
    Settings(app_env="development").check_production()


def test_production_with_cloudflare_speech_needs_cloudflare_not_groq() -> None:
    cloudflare = {
        "transcription_provider": "cloudflare",
        "groq_api_key": None,
        "cloudflare_account_id": "acc",
        "cloudflare_ai_token": SecretStr("t"),
    }
    _production(**cloudflare).check_production()
    with pytest.raises(ConfigurationError) as missing:
        _production(**{**cloudflare, "cloudflare_ai_token": None}).check_production()
    assert "CLOUDFLARE_AI_TOKEN" in str(missing.value)
    assert "GROQ_API_KEY" not in str(missing.value)
    with pytest.raises(ConfigurationError, match="GROQ_API_KEY"):
        _production(groq_api_key=None).check_production()


def test_api_docs_are_hidden_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    production = _production()
    monkeypatch.setattr("app.main.get_settings", lambda: production)
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/api/docs").status_code == 404
        assert client.get("/api/openapi.json").status_code == 404
        assert client.get("/api/v1/health").status_code == 200


def test_telegram_webhook_is_set_with_secret_and_only_buttons() -> None:
    import sys
    from pathlib import Path

    import httpx

    from app.services.telegram import TelegramBot

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import importlib

    webhook_url = importlib.import_module("telegram_webhook").webhook_url

    seen: list[tuple[str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.content))
        return httpx.Response(200, json={"ok": True, "result": True})

    bot = TelegramBot("123:abc", client=httpx.Client(transport=httpx.MockTransport(handler)))
    url = webhook_url(["https://preflight.example", "https://www.preflight.example"])
    bot.set_webhook(url, "s3cret")

    assert url == "https://preflight.example/api/v1/telegram/webhook"
    path, body = seen[0]
    assert path.endswith("/setWebhook")
    assert b"secret_token=s3cret" in body and b"callback_query" in body
    with pytest.raises(ConfigurationError):
        webhook_url(["http://localhost:3000"])
