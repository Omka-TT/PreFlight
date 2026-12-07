"""Ошибки внешних сервисов (Groq, Gemini, Anthropic): код для кода, текст для лога.

С 08.12.2026 message — техническое описание для лога и ручных скриптов (в нём бывают названия
моделей и действия: «Модель gemini-… временно недоступна (загрузка видео)»). Пользователю оно
не показывается: тренер и воркер выбирают свой локализованный текст по code. Исключение —
code="input_rejected": текст о самом файле пользователя (формат, размер), без названий моделей.
"""

from typing import Literal

ErrorCode = Literal[
    # Временные: сеть, перегрузка, таймаут, обрыв потока — можно повторить.
    "timeout",
    "network",
    "unavailable",
    "interrupted",
    "overloaded",
    # Лимиты провайдера: минутный (rate_limited) и суточный (quota_exceeded).
    "rate_limited",
    "quota_exceeded",
    # Ответ не годится или запрос отклонён: повтор того же запроса не поможет.
    "invalid_response",
    "rejected",
    # Ключ или модель не настроены (401, 403, 404) — ошибка настройки сервера.
    "configuration",
    # Сам файл пользователя не подходит (формат, размер, длина); message — для пользователя.
    "input_rejected",
]


def code_for_status(status: int | None, *, timed_out: bool = False) -> ErrorCode:
    """Код по ответу HTTP: 429 — лимит, 400 — отклонён, 401/403/404 — настройка, 5xx и прочие —
    недоступен; без ответа — таймаут или сеть."""
    if status is None:
        return "timeout" if timed_out else "network"
    if status == 429:
        return "rate_limited"
    if status == 400:
        return "rejected"
    if status in {401, 403, 404}:
        return "configuration"
    if status == 408:
        return "timeout"
    return "unavailable"


class ExternalServiceError(Exception):
    """Внешний сервис не ответил или отказал. message — для лога, code — для пользователя."""

    def __init__(
        self,
        service: str,
        message: str,
        *,
        retryable: bool,
        details: dict[str, str | int | None] | None = None,
        code: ErrorCode | None = None,
    ) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.retryable = retryable
        # Без явного кода: временная ошибка — «недоступен», постоянная — «ответ не годится».
        self.code: ErrorCode = code or ("unavailable" if retryable else "invalid_response")
        # Код HTTP, статус и текст ошибки сервиса для диагностики. Без ключей и без
        # содержимого запроса; в лог не пишется, показывается только в ручных скриптах.
        self.details = details or {}

    def log_fields(self) -> dict[str, str | int | None]:
        """Поля для лога. Имена не совпадают с полями LogRecord: ключ «message» в extra
        роняет logging с KeyError (так 25.11.2026 перегрузка Gemini превратилась в
        «Непредвиденный сбой задачи»)."""
        return {
            "service": self.service,
            "error_code": self.code,
            "http_status": self.details.get("http_status"),
            "provider_status": self.details.get("status"),
            "reason": self.details.get("message"),
            "retryable": self.retryable,
        }

    def describe(self) -> str:
        """Сообщение с подробностями ответа сервиса, если они есть."""
        parts = [self.message]
        http = self.details.get("http_status")
        status = self.details.get("status")
        text = self.details.get("message")
        code = ", ".join(str(item) for item in (f"HTTP {http}" if http else None, status) if item)
        if code:
            parts.append(code)
        if text:
            parts.append(f"ответ сервиса: {text}")
        return ". ".join(parts)


class ServiceOverloadedError(ExternalServiceError):
    """Все модели сервиса перегружены, исчерпаны или пропускаются. Ожидаемый исход:
    задача сразу завершается понятной ошибкой, автоматически не повторяется."""

    def __init__(
        self,
        service: str,
        message: str,
        *,
        details: dict[str, str | int | None] | None = None,
    ) -> None:
        super().__init__(service, message, retryable=True, details=details, code="overloaded")
