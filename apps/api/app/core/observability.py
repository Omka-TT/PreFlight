"""Отчёты об ошибках в Sentry (API, воркер). Без SENTRY_DSN ничего не включается.

Что не уходит в Sentry (правила проекта: видео, аудио, речь и ответы моделей не логируются,
user_id берётся только из сессии):
- тела запросов, cookies, заголовки авторизации и секрет вебхука Telegram;
- локальные переменные в трассировке (в них бывают тексты речи, ответы моделей и ключи);
- строки запросов в адресах (у подписанных ссылок хранилища там токен), токен бота Telegram
  в пути, токен публичной ссылки на отчёт, JWT, ключи API;
- почта и IP пользователя (send_default_pii=False; от пользователя остаётся только id).
Чистка — scrub_event и scrub_breadcrumb, их проверяют тесты без самого SDK.
"""

import re
import sys
from collections.abc import Callable
from typing import Any, Literal

from app import __version__
from app.core.config import Settings

Component = Literal["api", "worker"]
HIDDEN = "[скрыто]"

# Порядок важен: сначала узнаваемые секреты, потом общие правила для адресов.
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Токен бота в пути: https://api.telegram.org/bot123:ABC/sendMessage
    (re.compile(r"/bot\d+:[\w-]+"), f"/bot{HIDDEN}"),
    # JWT (токен Supabase и подписанные ссылки хранилища).
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), HIDDEN),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]+"), f"Bearer {HIDDEN}"),
    # Ключи API: Groq (gsk_), Anthropic (sk-ant-), Google (AIza).
    (re.compile(r"\b(?:gsk_|sk-ant-|sk-)[\w-]{10,}"), HIDDEN),
    (re.compile(r"\bAIza[\w-]{20,}"), HIDDEN),
    # Публичная ссылка на отчёт: токен в пути.
    (re.compile(r"(/(?:public/reports|r)/)[\w-]{16,}"), rf"\1{HIDDEN}"),
    # Строка запроса в адресе (токены подписанных ссылок, code из входа через Google).
    (re.compile(r"(https?://[^\s?#\"'<>]+)\?[^\s#\"'<>]*"), rf"\1?{HIDDEN}"),
)
_SECRET_HEADERS = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-telegram-bot-api-secret-token",
    "apikey",
    "x-api-key",
}
_SECRET_KEYS = {"password", "secret", "token", "api_key", "apikey", "authorization", "email"}


def scrub_text(value: str) -> str:
    for pattern, replacement in _PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def _scrub(value: Any, depth: int = 0) -> Any:
    if depth > 12:
        return value
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {
            key: HIDDEN
            if isinstance(key, str) and key.lower() in _SECRET_KEYS
            else _scrub(item, depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_scrub(item, depth + 1) for item in value]
    return value


def scrub_event(event: dict[str, Any], _hint: Any = None) -> dict[str, Any]:
    """before_send: убирает личное и секреты из события ошибки."""
    request = event.get("request")
    if isinstance(request, dict):
        for key in ("data", "cookies", "query_string", "env"):
            request.pop(key, None)
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                name: HIDDEN if name.lower() in _SECRET_HEADERS else value
                for name, value in headers.items()
            }
    user = event.get("user")
    if isinstance(user, dict):
        event["user"] = {"id": user["id"]} if "id" in user else {}
    # Локальные переменные кадров не отправляем, даже если SDK их собрал.
    for exception in (event.get("exception") or {}).get("values") or []:
        for frame in (exception.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    return _scrub(event)  # type: ignore[no-any-return]


def scrub_breadcrumb(crumb: dict[str, Any], _hint: Any = None) -> dict[str, Any]:
    """before_breadcrumb: адреса запросов без токенов и строк запроса."""
    data = crumb.get("data")
    if isinstance(data, dict):
        data.pop("http.query", None)
        data.pop("http.fragment", None)
    return _scrub(crumb)  # type: ignore[no-any-return]


def sentry_options(
    settings: Settings, component: Component, *, in_tests: bool | None = None
) -> dict[str, Any] | None:
    """Параметры sentry_sdk.init или None, если Sentry выключен."""
    dsn = settings.sentry_dsn.get_secret_value() if settings.sentry_dsn else ""
    # Тесты никогда не шлют события, даже если SENTRY_DSN задан в .env разработчика.
    if in_tests is None:
        in_tests = "pytest" in sys.modules
    if not dsn.startswith("https://") or in_tests:
        return None
    before_send: Callable[..., Any] = scrub_event
    before_breadcrumb: Callable[..., Any] = scrub_breadcrumb
    return {
        "dsn": dsn,
        "environment": settings.sentry_environment or settings.app_env,
        "release": settings.sentry_release or f"preflight-api@{__version__}",
        "server_name": f"preflight-{component}",
        "traces_sample_rate": settings.sentry_traces_sample_rate,
        "send_default_pii": False,
        "max_request_body_size": "never",
        "include_local_variables": False,
        "before_send": before_send,
        "before_breadcrumb": before_breadcrumb,
    }


def init_sentry(settings: Settings, component: Component) -> bool:
    """Включает Sentry, если задан SENTRY_DSN. True — включён."""
    options = sentry_options(settings, component)
    if options is None:
        return False
    import sentry_sdk

    sentry_sdk.init(**options)
    sentry_sdk.set_tag("component", component)
    return True
