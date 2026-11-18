"""Ошибки внешних сервисов (Groq, Gemini) с понятным текстом для пользователя."""


class ExternalServiceError(Exception):
    """Внешний сервис не ответил или отказал. message показывается пользователю."""

    def __init__(self, service: str, message: str, *, retryable: bool) -> None:
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.retryable = retryable
