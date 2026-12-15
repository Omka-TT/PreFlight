"""Бот Telegram для подтверждения оплат: сообщение админу с чеком и кнопками, правка сообщения
после решения, ответ на нажатие. Токен — только из `.env` (TELEGRAM_BOT_TOKEN)."""

import json
import logging
from functools import lru_cache
from typing import Any, Protocol

import httpx

from app.core.config import ConfigurationError, get_settings

logger = logging.getLogger(__name__)

API_URL = "https://api.telegram.org"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)


class TelegramError(Exception):
    """Telegram не ответил или отклонил запрос.

    maybe_delivered: запрос мог дойти и выполниться, но ответа нет (таймаут чтения, обрыв
    после отправки, 5xx). Тогда сообщение админу, возможно, уже есть: слепой повтор дал бы
    дубль. False — Telegram точно не выполнил запрос (не подключились или он сам отказал)."""

    def __init__(self, message: str = "", *, maybe_delivered: bool = False) -> None:
        super().__init__(message)
        self.maybe_delivered = maybe_delivered


# Ошибки до отправки запроса: соединения нет или пул занят — Telegram запрос не получил.
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class Telegram(Protocol):
    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        """Сообщение с кнопками (и фото чека, если есть); возвращает message_id."""
        ...

    def close_payment(self, chat_id: int, message_id: int, text: str, *, has_photo: bool) -> None:
        """Заменяет текст (подпись фото) и убирает кнопки."""
        ...

    def answer_callback(self, callback_id: str, text: str) -> None: ...

    def get_updates(self, offset: int | None, timeout_sec: int) -> list[dict[str, Any]]:
        """Режим опроса для разработки (пока вебхук не зарегистрирован)."""
        ...


class TelegramBot:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self._base = f"{API_URL}/bot{token}"
        self._client = client or httpx.Client(timeout=TIMEOUT)

    def _call(self, method: str, *, data: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        try:
            response = self._client.post(f"{self._base}/{method}", data=data, **kwargs)
        except _NOT_SENT_ERRORS as exc:
            raise TelegramError("Telegram недоступен") from exc
        except httpx.TransportError as exc:
            # Запрос ушёл (целиком или частично), ответа нет: результат неизвестен.
            raise TelegramError("Telegram не ответил", maybe_delivered=True) from exc
        server_error = response.status_code >= 500
        try:
            body = response.json()
        except ValueError as exc:
            raise TelegramError(
                f"Telegram ответил кодом {response.status_code}",
                maybe_delivered=server_error or response.is_success,
            ) from exc
        if not isinstance(body, dict) or not body.get("ok"):
            # В описании ошибки нет токена; в лог — только код и описание.
            logger.warning(
                "Telegram отклонил запрос",
                extra={"method": method, "status": response.status_code},
            )
            raise TelegramError(
                str(body.get("description", "")) if isinstance(body, dict) else "",
                maybe_delivered=server_error,
            )
        return body.get("result")

    def send_payment(
        self,
        chat_id: int,
        text: str,
        buttons: list[tuple[str, str]],
        photo: bytes | None,
        photo_name: str | None = None,
    ) -> int:
        markup = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
        data: dict[str, Any] = {"chat_id": str(chat_id), "reply_markup": json.dumps(markup)}
        if photo is not None:
            result = self._call(
                "sendPhoto",
                data={**data, "caption": text},
                files={"photo": (photo_name or "receipt.jpg", photo)},
            )
        else:
            result = self._call("sendMessage", data={**data, "text": text})
        message_id = result.get("message_id") if isinstance(result, dict) else None
        if not isinstance(message_id, int) or message_id <= 0:
            # Telegram ответил «ok»: сообщение, скорее всего, есть, но связать его не с чем.
            raise TelegramError("Telegram не вернул номер сообщения", maybe_delivered=True)
        return message_id

    def close_payment(self, chat_id: int, message_id: int, text: str, *, has_photo: bool) -> None:
        data = {
            "chat_id": str(chat_id),
            "message_id": str(message_id),
            "reply_markup": json.dumps({"inline_keyboard": []}),
        }
        if has_photo:
            self._call("editMessageCaption", data={**data, "caption": text})
        else:
            self._call("editMessageText", data={**data, "text": text})

    def answer_callback(self, callback_id: str, text: str) -> None:
        self._call("answerCallbackQuery", data={"callback_query_id": callback_id, "text": text})

    def get_updates(self, offset: int | None, timeout_sec: int) -> list[dict[str, Any]]:
        data: dict[str, Any] = {
            "timeout": str(timeout_sec),
            "allowed_updates": '["callback_query"]',
        }
        if offset is not None:
            data["offset"] = str(offset)
        result = self._call(
            "getUpdates", data=data, timeout=httpx.Timeout(timeout_sec + 10.0, connect=10.0)
        )
        return (
            [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []
        )

    def set_webhook(self, url: str, secret: str) -> None:
        """Telegram будет присылать нажатия на url с секретом в заголовке (только кнопки)."""
        self._call(
            "setWebhook",
            data={
                "url": url,
                "secret_token": secret,
                "allowed_updates": '["callback_query"]',
                "drop_pending_updates": "false",
            },
        )

    def delete_webhook(self) -> None:
        self._call("deleteWebhook")

    def webhook_info(self) -> dict[str, Any]:
        result = self._call("getWebhookInfo")
        return result if isinstance(result, dict) else {}


@lru_cache
def get_telegram() -> Telegram:
    token = get_settings().telegram_bot_token
    if token is None:
        raise ConfigurationError("Не задана переменная TELEGRAM_BOT_TOKEN")
    return TelegramBot(token.get_secret_value())
