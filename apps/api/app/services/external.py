"""Ошибки внешних сервисов (Groq, Gemini) с понятным текстом для пользователя."""


class ExternalServiceError(Exception):
    """Внешний сервис не ответил или отказал. message показывается пользователю."""

    def __init__(
        self,
        service: str,
        message: str,
        *,
        retryable: bool,
        details: dict[str, str | int | None] | None = None,
    ) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.retryable = retryable
        # Код HTTP, статус и текст ошибки сервиса для диагностики. Без ключей и без
        # содержимого запроса; в лог не пишется, показывается только в ручных скриптах.
        self.details = details or {}

    def log_fields(self) -> dict[str, str | int | None]:
        """Поля для лога. Имена не совпадают с полями LogRecord: ключ «message» в extra
        роняет logging с KeyError (так 25.11.2026 перегрузка Gemini превратилась в
        «Непредвиденный сбой задачи»)."""
        return {
            "service": self.service,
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
        super().__init__(service, message, retryable=True, details=details)
