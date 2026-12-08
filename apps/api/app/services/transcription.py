"""Распознавание речи (Whisper у Groq или Cloudflare Workers AI) и метрики речи.

Провайдер — TRANSCRIPTION_PROVIDER в .env (groq по умолчанию; cloudflare — с 08.12.2026: Groq
отвечает 403 «Access denied. Please check your network settings» на адреса DigitalOcean).

Аудио и текст речи в лог не пишутся: только размеры, длительности и коды ответа.
"""

import base64
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from app.core.ai_config import TranscriptionConfig
from app.schemas.review import SpeechMetrics, Transcript, Word
from app.services.external import ExternalServiceError, code_for_status

logger = logging.getLogger(__name__)

SERVICE = "Groq"
CLOUDFLARE = "Cloudflare"
BYTES_IN_MB = 1024 * 1024
# Новая строка транскрипта для Gemini: пауза длиннее этой или слишком много слов.
LINE_GAP_SEC = 0.8
LINE_MAX_WORDS = 12
# Текст ошибки Groq — в лог для диагностики, без ключей (gsk_…) и не длиннее предела.
_GROQ_KEY = re.compile(r"gsk_[0-9A-Za-z]{8,}")
ERROR_DETAIL_MAX_CHARS = 300


class Transcriber(Protocol):
    def transcribe(self, audio_path: Path, language: str | None) -> Transcript: ...


class _HttpTranscriber:
    """Общее: проверка размера, повторы при сети, 429 и 5xx, ошибки по коду ответа."""

    service = SERVICE

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        config: TranscriptionConfig,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._config = config
        self._client = client or httpx.Client(timeout=config.timeout_sec)
        self._sleep = sleep

    @property
    def model(self) -> str:
        return self._model

    def _check_size(self, audio_path: Path) -> None:
        size = audio_path.stat().st_size
        if size > self._config.max_file_mb * BYTES_IN_MB:
            raise ExternalServiceError(
                self.service,
                f"Аудио слишком большое для распознавания: {size / BYTES_IN_MB:.1f} МБ, "
                f"предел {self._config.max_file_mb:g} МБ",
                retryable=False,
                code="input_rejected",
            )

    def _send_with_retries(self, send: Callable[[], httpx.Response]) -> dict[str, Any]:
        attempts = self._config.max_attempts
        for attempt in range(1, attempts + 1):
            wait: float | None = None
            try:
                response = send()
            except httpx.TransportError as exc:
                logger.warning(
                    "Сбой связи с сервисом распознавания",
                    extra={
                        "service": self.service,
                        "attempt": attempt,
                        "error": type(exc).__name__,
                    },
                )
                if attempt == attempts:
                    raise ExternalServiceError(
                        self.service,
                        "Сервис распознавания речи недоступен",
                        retryable=True,
                        code="network",
                    ) from exc
            else:
                status = response.status_code
                logger.info(
                    "Ответ распознавания",
                    extra={"service": self.service, "status": status, "attempt": attempt},
                )
                if status == httpx.codes.OK:
                    return _json_object(response, self.service)
                details = _error_details(response)
                if _is_daily_allocation(details):
                    # Бесплатный суточный объём Cloudflare кончился: до 00:00 UTC повтор не поможет.
                    raise ExternalServiceError(
                        self.service,
                        "Суточный объём распознавания речи исчерпан",
                        retryable=False,
                        code="quota_exceeded",
                        details=details,
                    )
                if status == httpx.codes.TOO_MANY_REQUESTS or status >= 500:
                    if attempt == attempts:
                        raise ExternalServiceError(
                            self.service,
                            "Сервис распознавания речи перегружен. Попробуй позже",
                            retryable=True,
                            code=code_for_status(status),
                            details=details,
                        )
                    wait = _retry_after(response, self._config.max_retry_after_sec)
                else:
                    raise _client_error(status, details, self.service)
            self._sleep(wait if wait is not None else self._config.backoff_sec * 2 ** (attempt - 1))
        raise ExternalServiceError(
            self.service, "Сервис распознавания речи недоступен", retryable=True
        )


class GroqTranscriber(_HttpTranscriber):
    """Groq Speech-to-Text (совместим с OpenAI): verbose_json со словами и тайм-кодами."""

    def transcribe(self, audio_path: Path, language: str | None) -> Transcript:
        self._check_size(audio_path)
        data: dict[str, Any] = {
            "model": self._model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["word", "segment"],
            "temperature": "0",
        }
        if language:
            data["language"] = language

        def send() -> httpx.Response:
            with audio_path.open("rb") as audio:
                return self._client.post(
                    self._config.endpoint,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    data=data,
                    files={"file": (audio_path.name, audio, "audio/wav")},
                )

        return _parse_transcript(self._send_with_retries(send), self.service)


class CloudflareTranscriber(_HttpTranscriber):
    """Cloudflare Workers AI (@cf/openai/whisper-large-v3-turbo): аудио base64 в JSON, слова —
    внутри segments[].words, ответ в обёртке {"result", "success", "errors"}."""

    service = CLOUDFLARE

    def __init__(
        self,
        *,
        account_id: str,
        api_key: str,
        model: str,
        config: TranscriptionConfig,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(api_key=api_key, model=model, config=config, client=client, sleep=sleep)
        self._url = config.cloudflare_endpoint.format(account_id=account_id, model=model)

    def transcribe(self, audio_path: Path, language: str | None) -> Transcript:
        self._check_size(audio_path)
        payload: dict[str, Any] = {
            "audio": base64.b64encode(audio_path.read_bytes()).decode("ascii"),
            "task": "transcribe",
        }
        if language:
            payload["language"] = language

        def send() -> httpx.Response:
            return self._client.post(
                self._url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
            )

        body = self._send_with_retries(send)
        result = body.get("result")
        if body.get("success") is False or not isinstance(result, dict):
            raise ExternalServiceError(
                self.service,
                "Сервис вернул неожиданный ответ",
                retryable=True,
                code="invalid_response",
            )
        info = result.get("transcription_info")
        info = info if isinstance(info, dict) else {}
        segments = result.get("segments")
        words = [
            word
            for segment in (segments if isinstance(segments, list) else [])
            if isinstance(segment, dict) and isinstance(segment.get("words"), list)
            for word in segment["words"]
        ]
        return _parse_transcript(
            {
                "text": result.get("text"),
                "language": info.get("language"),
                "duration": info.get("duration"),
                "words": words,
            },
            self.service,
        )


def _error_details(response: httpx.Response) -> dict[str, str | int | None]:
    """Код, тип и текст ошибки из ответа Groq ({"error": {"message", "type", "code"}})
    или Cloudflare ({"errors": [{"code", "message"}]}).

    Только ответ сервиса: аудио и текст речи сюда не попадают. Ключи вырезаются."""
    status: str | None = None
    message: str | None = None
    try:
        body = response.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    errors = body.get("errors") if isinstance(body, dict) else None
    if error is None and isinstance(errors, list) and errors and isinstance(errors[0], dict):
        # Cloudflare: {"errors": [{"code": 1234, "message": "…"}], "success": false}.
        error = errors[0]
    if isinstance(error, dict):
        raw_code = error.get("code") or error.get("type")
        status = str(raw_code) if raw_code else None
        raw_message = error.get("message")
        message = raw_message if isinstance(raw_message, str) else None
    elif response.text:
        # Не JSON: например, страница блокировки сети перед API.
        message = response.text
    if message is not None:
        message = _GROQ_KEY.sub("[ключ скрыт]", " ".join(message.split()))[:ERROR_DETAIL_MAX_CHARS]
    return {"http_status": response.status_code, "status": status, "message": message}


_DAILY_ALLOCATION = re.compile(r"neuron|daily (free )?allocation|free allocation", re.IGNORECASE)


def _is_daily_allocation(details: dict[str, str | int | None]) -> bool:
    message = details.get("message")
    return isinstance(message, str) and bool(_DAILY_ALLOCATION.search(message))


def _client_error(
    status: int,
    details: dict[str, str | int | None] | None = None,
    service: str = SERVICE,
) -> ExternalServiceError:
    key_name = "CLOUDFLARE_AI_TOKEN" if service == CLOUDFLARE else "GROQ_API_KEY"
    if status == httpx.codes.UNAUTHORIZED:
        message = f"Ключ {service} не подошёл. Проверь {key_name} в .env"
    elif status == httpx.codes.FORBIDDEN:
        message = f"{service} отказал в доступе (403): ограничение аккаунта, ключа или сети сервера"
    elif status == httpx.codes.REQUEST_ENTITY_TOO_LARGE:
        return ExternalServiceError(
            service,
            "Аудио слишком большое для распознавания",
            retryable=False,
            code="input_rejected",
        )
    elif status == httpx.codes.NOT_FOUND:
        message = "Модель распознавания не найдена. Проверь WHISPER_MODEL в .env"
    else:
        message = f"Сервис распознавания речи отклонил запрос (код {status})"
    return ExternalServiceError(
        service, message, retryable=False, code=code_for_status(status), details=details
    )


def _retry_after(response: httpx.Response, cap: float) -> float | None:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return min(max(seconds, 0.0), cap)


def _json_object(response: httpx.Response, service: str = SERVICE) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as exc:
        raise ExternalServiceError(
            service, "Сервис вернул не JSON", retryable=True, code="invalid_response"
        ) from exc
    if not isinstance(body, dict):
        raise ExternalServiceError(
            service, "Сервис вернул неожиданный ответ", retryable=True, code="invalid_response"
        )
    return body


def _parse_transcript(body: dict[str, Any], service: str = SERVICE) -> Transcript:
    """Слова берутся из words; если их нет, транскрипт считается пустым по словам."""
    raw_words = body.get("words")
    words_source = raw_words if isinstance(raw_words, list) else []
    try:
        words = [
            Word(word=str(item["word"]).strip(), start=item["start"], end=item["end"])
            for item in words_source
            if isinstance(item, dict) and str(item.get("word", "")).strip()
        ]
        duration = body.get("duration")
        return Transcript(
            language=body.get("language") if isinstance(body.get("language"), str) else None,
            text=str(body.get("text") or "").strip(),
            words=sorted(words, key=lambda word: word.start),
            duration_sec=float(duration) if isinstance(duration, int | float) else None,
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ExternalServiceError(
            service,
            "Не удалось разобрать ответ распознавания",
            retryable=True,
            code="invalid_response",
        ) from exc


def speech_metrics(
    transcript: Transcript | None, duration_sec: float, hook_seconds: float
) -> SpeechMetrics:
    """Слов в минуту, первое слово, доля времени с речью, слова в хуке."""
    words = transcript.words if transcript else []
    if not words or duration_sec <= 0:
        return SpeechMetrics(
            word_count=0,
            words_per_minute=None,
            first_word_sec=None,
            speech_ratio=0.0,
            words_in_hook=0,
        )

    spoken = 0.0
    current_start, current_end = words[0].start, words[0].end
    for word in words[1:]:
        if word.start <= current_end:
            current_end = max(current_end, word.end)
        else:
            spoken += current_end - current_start
            current_start, current_end = word.start, word.end
    spoken += current_end - current_start

    return SpeechMetrics(
        word_count=len(words),
        words_per_minute=round(len(words) / (duration_sec / 60), 1),
        first_word_sec=round(words[0].start, 2),
        speech_ratio=round(min(spoken / duration_sec, 1.0), 3),
        words_in_hook=sum(1 for word in words if word.start < hook_seconds),
    )


def transcript_lines(transcript: Transcript | None) -> list[str]:
    """Строки «[12.3] текст» для запроса к Gemini."""
    if transcript is None or not transcript.words:
        return []
    lines: list[str] = []
    current: list[Word] = []
    for word in transcript.words:
        gap = word.start - current[-1].end if current else 0.0
        if current and (gap > LINE_GAP_SEC or len(current) >= LINE_MAX_WORDS):
            lines.append(_line(current))
            current = []
        current.append(word)
    if current:
        lines.append(_line(current))
    return lines


def _line(words: list[Word]) -> str:
    return f"[{words[0].start:.1f}] " + " ".join(word.word for word in words)
