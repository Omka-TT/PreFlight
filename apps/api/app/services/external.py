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

    def describe(self) -> str:
        """Сообщение с подробностями ответа сервиса, если они есть."""
        parts = [self.message]
        http = self.details.get("http_status")
        status = self.details.get("status")
        text = self.details.get("message")
        if http is not None or status:
            parts.append(f"HTTP {http if http is not None else '?'}, {status or 'без статуса'}")
        if text:
            parts.append(f"ответ сервиса: {text}")
        return ". ".join(parts)
