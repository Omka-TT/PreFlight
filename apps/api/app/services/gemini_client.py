"""Клиент Gemini через официальный SDK google-genai (Interactions API и Files API).

Параметры сверены с исходниками google-genai 3.5.0:
- видео: часть {"type": "video", "uri", "mime_type", "resolution": "low",
  "processing": {"type": "static", "fps"}}; MOV в Interactions называется "video/mov";
- строгий JSON: response_format={"type": "text", "mime_type": "application/json",
  "schema_": ...} и response_mime_type="application/json";
- store=False: Google не хранит запрос и ответ для последующего получения;
- temperature не задаётся: в GenerationConfig этого SDK поле помечено устаревшим.

Загруженный ролик удаляется из Files API при выходе из open_video, даже при ошибке.
Содержимое видео, промптов и ответов в лог не пишется.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from app.core.ai_config import AiReviewConfig
from app.services.ai_review import ModelReply
from app.services.external import ExternalServiceError

logger = logging.getLogger(__name__)

SERVICE = "Gemini"
# MIME-типы части видео в Interactions API (VideoContentMimeType в SDK).
INTERACTIONS_MIME = {"video/mp4": "video/mp4", "video/quicktime": "video/mov"}
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
POLL_INTERVAL_SEC = 2.0
NETWORK_ATTEMPTS = 3
DETAIL_MAX_CHARS = 500
# Ключи Google API начинаются с «AIza»: вычищаются из текста ошибки на всякий случай.
_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def _status_of(exc: Exception) -> int | None:
    """Код HTTP из ошибок SDK: status_code (Interactions) или code (Files API)."""
    for attribute in ("status_code", "code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    return None


def google_error_details(exc: Exception) -> dict[str, str | int | None]:
    """Код HTTP, статус и текст ошибки Google из исключения SDK.

    Interactions API кладёт разобранное тело ответа в exc.body, Files API — в
    exc.details, а статус и текст ещё и в exc.status / exc.message. Берётся только
    ответ сервиса: тело запроса (видео, промпт, транскрипт) здесь не участвует.
    """
    status: str | None = None
    message: str | None = None
    body: Any = getattr(exc, "body", None)
    if body is None:
        body = getattr(exc, "details", None)
    if isinstance(body, bytes | str):
        try:
            body = json.loads(body)
        except ValueError:
            body = None
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            raw_status = error.get("status")
            raw_message = error.get("message")
            status = raw_status if isinstance(raw_status, str) else None
            message = raw_message if isinstance(raw_message, str) else None
    if status is None:
        raw_status = getattr(exc, "status", None)
        status = raw_status if isinstance(raw_status, str) else None
    if message is None:
        raw_message = getattr(exc, "message", None)
        message = raw_message if isinstance(raw_message, str) else str(exc) or None
    if message is not None:
        message = _KEY_PATTERN.sub("[ключ скрыт]", " ".join(message.split()))[:DETAIL_MAX_CHARS]
    return {"http_status": _status_of(exc), "status": status, "message": message}


def _to_service_error(exc: Exception, action: str) -> ExternalServiceError:
    status = _status_of(exc)
    details = google_error_details(exc)
    if status in {401, 403}:
        message = "Ключ Gemini не подошёл. Проверь GEMINI_API_KEY в .env"
        retryable = False
    elif status == 404:
        message = "Модель Gemini не найдена. Проверь GEMINI_MODEL в .env"
        retryable = False
    elif status == 400:
        message = f"Gemini отклонил запрос ({action})"
        retryable = False
    elif status == 429:
        message = "Превышен лимит запросов Gemini. Попробуй позже"
        retryable = True
    else:
        message = f"Gemini временно недоступен ({action})"
        retryable = True
    return ExternalServiceError(SERVICE, message, retryable=retryable, details=details)


def build_interaction_request(
    *,
    model: str,
    file_uri: str,
    mime_type: str,
    prompt: str,
    system_instruction: str,
    response_schema: dict[str, Any],
    config: AiReviewConfig,
) -> dict[str, Any]:
    """Запрос к Interactions API в том виде, в каком его отправляет клиент."""
    return {
        "model": model,
        "input": [
            {
                "type": "video",
                "uri": file_uri,
                "mime_type": mime_type,
                "resolution": "low",
                "processing": {"type": "static", "fps": config.fps},
            },
            {"type": "text", "text": prompt},
        ],
        "system_instruction": system_instruction,
        "generation_config": {
            "max_output_tokens": config.max_output_tokens,
            "seed": config.seed,
            "thinking_level": config.thinking_level,
        },
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema_": response_schema,
        },
        "response_mime_type": "application/json",
        "store": False,
    }


class _GeminiSession:
    def __init__(
        self,
        owner: "GeminiVideoModel",
        file_uri: str,
        mime_type: str,
        response_schema: dict[str, Any],
    ) -> None:
        self._owner = owner
        self._file_uri = file_uri
        self._mime_type = mime_type
        self._schema = response_schema

    @property
    def file_uri(self) -> str:
        return self._file_uri

    def generate(self, *, system_instruction: str, prompt: str) -> ModelReply:
        owner = self._owner
        config = owner.config
        request = build_interaction_request(
            model=owner.model,
            file_uri=self._file_uri,
            mime_type=self._mime_type,
            prompt=prompt,
            system_instruction=system_instruction,
            response_schema=self._schema,
            config=config,
        )
        interaction = owner.call_with_retries(
            lambda: owner.client.interactions.create(**request, timeout=config.request_timeout_sec),
            action="оценка видео",
        )

        status = getattr(interaction, "status", None)
        text = getattr(interaction, "output_text", None)
        logger.info("Ответ Gemini", extra={"status": str(status)})
        if status != "completed" or not isinstance(text, str) or not text.strip():
            raise ExternalServiceError(
                SERVICE,
                f"Модель не завершила ответ (статус {status})",
                retryable=True,
            )

        usage = getattr(interaction, "usage", None)
        input_tokens = getattr(usage, "total_input_tokens", None)
        output = getattr(usage, "total_output_tokens", None)
        thoughts = getattr(usage, "total_thought_tokens", None)
        # Рассуждения тарифицируются как выходные токены.
        output_tokens = None if output is None else output + (thoughts or 0)
        model = getattr(interaction, "model", None)
        return ModelReply(
            text=text,
            input_tokens=input_tokens if isinstance(input_tokens, int) else None,
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            model_version=str(model) if model else owner.model,
        )


class GeminiVideoModel:
    """Реализация VideoModel поверх google-genai."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        config: AiReviewConfig,
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if client is None:
            from google import genai

            client = genai.Client(api_key=api_key)
        self.client = client
        self._model = model
        self.config = config
        self._sleep = sleep
        self._clock = clock

    @property
    def model(self) -> str:
        return self._model

    def call_with_retries(self, call: Callable[[], Any], *, action: str) -> Any:
        """Повтор с нарастающей паузой при сетевых сбоях, 429 и 5xx."""
        last_error: ExternalServiceError | None = None
        for attempt in range(1, NETWORK_ATTEMPTS + 1):
            try:
                return call()
            except ExternalServiceError:
                raise
            except Exception as exc:  # SDK бросает разные классы для Files и Interactions
                error = _to_service_error(exc, action)
                logger.warning(
                    "Сбой запроса к Gemini",
                    extra={
                        "action": action,
                        "attempt": attempt,
                        "status": _status_of(exc),
                        "google_status": error.details.get("status"),
                        "error": type(exc).__name__,
                    },
                )
                if not error.retryable or _status_of(exc) not in RETRYABLE_STATUSES | {None}:
                    raise error from exc
                last_error = error
                if attempt < NETWORK_ATTEMPTS:
                    self._sleep(self.config.backoff_sec * 2 ** (attempt - 1))
        assert last_error is not None
        raise last_error

    @contextmanager
    def open_video(
        self, video_path: Path, mime_type: str, *, response_schema: dict[str, Any]
    ) -> Iterator[_GeminiSession]:
        interactions_mime = INTERACTIONS_MIME.get(mime_type)
        if interactions_mime is None:
            raise ExternalServiceError(
                SERVICE, "Поддерживаются только видео MP4 и MOV", retryable=False
            )

        uploaded = self.call_with_retries(
            lambda: self.client.files.upload(file=str(video_path), config={"mime_type": mime_type}),
            action="загрузка видео",
        )
        name = getattr(uploaded, "name", None)
        try:
            active = self._wait_until_active(uploaded)
            uri = getattr(active, "uri", None)
            if not isinstance(uri, str) or not uri:
                raise ExternalServiceError(
                    SERVICE, "Gemini не вернул ссылку на загруженное видео", retryable=True
                )
            yield _GeminiSession(self, uri, interactions_mime, response_schema)
        finally:
            if name:
                self._delete_quietly(name)

    def _wait_until_active(self, uploaded: Any) -> Any:
        deadline = self._clock() + self.config.file_ready_timeout_sec
        current = uploaded
        while True:
            state = _state_name(current)
            if state == "ACTIVE":
                return current
            if state == "FAILED":
                raise ExternalServiceError(
                    SERVICE, "Gemini не смог обработать видео", retryable=False
                )
            if self._clock() >= deadline:
                raise ExternalServiceError(
                    SERVICE, "Gemini слишком долго обрабатывает видео", retryable=True
                )
            self._sleep(POLL_INTERVAL_SEC)
            current = self.call_with_retries(
                partial(self.client.files.get, name=getattr(current, "name", None)),
                action="проверка видео",
            )

    def _delete_quietly(self, name: str) -> None:
        try:
            self.client.files.delete(name=name)
        except Exception as exc:  # удаление не должно скрывать основную ошибку
            # Файлы Files API Google удаляет и сам по истечении срока хранения.
            logger.warning(
                "Не удалось удалить видео из Gemini",
                extra={"status": _status_of(exc), "error": type(exc).__name__},
            )


def _state_name(file: Any) -> str:
    state = getattr(file, "state", None)
    name = getattr(state, "name", state)
    return str(name).upper() if name is not None else "STATE_UNSPECIFIED"
