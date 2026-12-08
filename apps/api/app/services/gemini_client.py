"""Клиент Gemini через официальный SDK google-genai (Interactions API и Files API).

Параметры сверены с исходниками google-genai 3.5.0:
- версия API задаётся на уровне клиента: HttpOptions(api_version="v1beta"). По умолчанию
  SDK ходит в v1, где поле response_mime_type не принимается (ответ 400);
- собственные повторы SDK отключены: HttpRetryOptions(attempts=1). Иначе SDK сам
  повторяет 429/5xx до 4 раз, и вместе с нашими повторами запрос висел десятки минут;
- create(timeout=...) ограничивает весь вызов по времени, HttpOptions.timeout — каждый
  HTTP-запрос (в том числе к Files API);
- видео: часть {"type": "video", "uri", "mime_type", "resolution": "low",
  "processing": {"type": "static", "fps"}}; MOV в Interactions называется "video/mov";
- кадры: перед каждым текст «Кадр N: X с», затем {"type": "image", "data": <base64>,
  "mime_type": "image/jpeg", "resolution": "low"} (ImageContentParam в SDK). Кадры
  читаются из временного каталога в память и никуда не сохраняются;
- строгий JSON: response_format={"type": "text", "mime_type": "application/json",
  "schema_": ...} и response_mime_type="application/json";
- store=False: Google не хранит запрос и ответ;
- temperature не задаётся: в GenerationConfig этого SDK поле помечено устаревшим.

При перегрузке модели (429, 5xx, таймаут) запрос повторяется с паузами из конфига,
затем пробуются запасные модели по порядку. Какая модель ответила — в ModelReply.
Загруженный ролик удаляется при выходе из open_video, в том числе при ошибке и Ctrl+C;
если удалить не удалось, имя файла остаётся в undeleted_files (Google удалит его сам
через 48 часов). Содержимое видео, промптов и ответов в лог не пишется.
"""

import base64
import json
import logging
import math
import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from app.core.ai_config import AiReviewConfig
from app.services.ai_review import FrameImage, ModelReply
from app.services.external import ExternalServiceError, ServiceOverloadedError, code_for_status
from app.services.model_quota import ModelQuota
from app.services.timings import record_gemini_attempt
from app.services.timings import step as timed

logger = logging.getLogger(__name__)

SERVICE = "Gemini"
# MIME-типы части видео в Interactions API (VideoContentMimeType в SDK).
INTERACTIONS_MIME = {"video/mp4": "video/mp4", "video/quicktime": "video/mov"}
# Перегрузка или временный сбой: повторяем и при необходимости берём запасную модель.
RETRYABLE_STATUSES = {408, 429, 500, 502, 503, 504}
POLL_INTERVAL_SEC = 2.0
FILES_ATTEMPTS = 3
DETAIL_MAX_CHARS = 500
# Ключи Google API начинаются с «AIza»: вычищаются из текста ошибки на всякий случай.
_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")
# «Please retry in 2h22m53s» / «retry in 41.5s» в тексте ошибки 429.
_RETRY_IN = re.compile(r"retry in\s+((?:\d+(?:\.\d+)?\s*[hms]\s*)+)", re.IGNORECASE)
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([hms])", re.IGNORECASE)
_UNIT_SECONDS = {"h": 3600.0, "m": 60.0, "s": 1.0}


def _status_of(exc: BaseException) -> int | None:
    """Код HTTP из ошибок SDK: status_code (Interactions) или code (Files API)."""
    for attribute in ("status_code", "code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            return value
    return None


def _is_timeout(exc: BaseException) -> bool:
    """Таймаут SDK: APITimeoutError, TimeoutError или он же в причине исключения."""
    current: BaseException | None = exc
    while current is not None:
        if isinstance(current, TimeoutError) or "Timeout" in type(current).__name__:
            return True
        current = current.__cause__
    return False


def _duration_seconds(text: str) -> float:
    return sum(
        float(value) * _UNIT_SECONDS[unit.lower()] for value, unit in _DURATION_PART.findall(text)
    )


def server_retry_after(exc: BaseException) -> float | None:
    """Через сколько секунд Google просит повторить (429), если он это сообщил.

    Источники по порядку: google.rpc.RetryInfo.retryDelay в error.details, фраза
    «retry in …» в тексте ошибки. Дневной лимит без срока — бесконечность: ждать нет смысла.
    """
    body: Any = getattr(exc, "body", None)
    if body is None:
        body = getattr(exc, "details", None)
    error = body.get("error", body) if isinstance(body, dict) else None
    if isinstance(error, dict):
        for item in error.get("details") or []:
            delay = item.get("retryDelay") if isinstance(item, dict) else None
            if isinstance(delay, str) and _DURATION_PART.search(delay):
                return _duration_seconds(delay)
    message = str(google_error_details(exc).get("message") or "")
    match = _RETRY_IN.search(message)
    if match:
        return _duration_seconds(match.group(1))
    if "per day" in message.lower() or "per-day" in message.lower():
        return math.inf
    return None


_DAILY_QUOTA = re.compile(r"per[ _-]?day|\bRPD\b", re.IGNORECASE)


def is_daily_quota(exc: BaseException) -> bool:
    """429 из-за суточной квоты: «per day» в тексте или PerDay в quotaId деталей ошибки."""
    if _status_of(exc) != 429:
        return False
    body: Any = getattr(exc, "body", None)
    if body is None:
        body = getattr(exc, "details", None)
    try:
        raw = json.dumps(body, ensure_ascii=False, default=str) if body is not None else ""
    except (TypeError, ValueError):
        raw = str(body)
    message = str(google_error_details(exc).get("message") or "")
    return bool(_DAILY_QUOTA.search(raw) or _DAILY_QUOTA.search(message))


def google_error_details(exc: BaseException) -> dict[str, str | int | None]:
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


def _to_service_error(
    exc: BaseException, action: str, *, model: str | None = None
) -> ExternalServiceError:
    """Ошибка SDK → ExternalServiceError. message с моделью и действием — только для лога;
    пользователь видит текст по code (тренер — loop.coach_error_message, воркер —
    processing.analysis_error)."""
    status = _status_of(exc)
    details = google_error_details(exc)
    timed_out = status is None and _is_timeout(exc)
    code = code_for_status(status, timed_out=timed_out)
    subject = f"Модель {model}" if model else "Gemini"
    if status in {401, 403}:
        message = "Ключ Gemini не подошёл. Проверь GEMINI_API_KEY в .env"
        retryable = False
    elif status == 404:
        message = f"Модель {model or ''} не найдена. Проверь GEMINI_MODEL в .env".replace("  ", " ")
        retryable = False
    elif status == 400:
        message = f"Gemini отклонил запрос ({action})"
        retryable = False
    elif status == 429:
        message = f"{subject}: превышен лимит запросов ({action})"
        retryable = True
        if is_daily_quota(exc):
            code = "quota_exceeded"
    elif timed_out:
        message = f"{subject} не ответила вовремя ({action})"
        retryable = True
    else:
        message = f"{subject} временно недоступна ({action})"
        retryable = status is None or status in RETRYABLE_STATUSES
    return ExternalServiceError(SERVICE, message, retryable=retryable, details=details, code=code)


@dataclass(frozen=True)
class EncodedFrame:
    number: int
    time_sec: float
    data_base64: str


def encode_frames(frames: Sequence[FrameImage]) -> list[EncodedFrame]:
    """Кадры JPEG в base64 для частей image; файлы остаются во временном каталоге."""
    return [
        EncodedFrame(
            number=frame.number,
            time_sec=frame.time_sec,
            data_base64=base64.b64encode(frame.path.read_bytes()).decode("ascii"),
        )
        for frame in frames
    ]


def build_interaction_request(
    *,
    model: str,
    file_uri: str,
    mime_type: str,
    prompt: str,
    system_instruction: str,
    response_schema: dict[str, Any],
    config: AiReviewConfig,
    frames: Sequence[EncodedFrame] = (),
) -> dict[str, Any]:
    """Запрос к Interactions API в том виде, в каком его отправляет клиент."""
    parts: list[dict[str, Any]] = [
        {
            "type": "video",
            "uri": file_uri,
            "mime_type": mime_type,
            "resolution": "low",
            "processing": {"type": "static", "fps": config.fps},
        }
    ]
    for frame in frames:
        parts.append({"type": "text", "text": f"Кадр {frame.number}: {frame.time_sec:.1f} с"})
        parts.append(
            {
                "type": "image",
                "data": frame.data_base64,
                "mime_type": "image/jpeg",
                "resolution": "low",
            }
        )
    parts.append({"type": "text", "text": prompt})
    return {
        "model": model,
        "input": parts,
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


def make_sdk_client(api_key: str, config: AiReviewConfig) -> Any:
    """Клиент google-genai: нужная версия API, таймаут HTTP, без повторов внутри SDK."""
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            api_version=config.api_version,
            # Каждый HTTP-запрос, включая загрузку ролика в Files API. Запрос к модели
            # ограничивается отдельно: create(timeout=request_timeout_sec).
            timeout=int(config.files_timeout_sec * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


class _GeminiSession:
    def __init__(
        self,
        owner: "GeminiVideoModel",
        file_uri: str,
        mime_type: str,
        response_schema: dict[str, Any],
        frames: Sequence[EncodedFrame] = (),
    ) -> None:
        self._owner = owner
        self._file_uri = file_uri
        self._mime_type = mime_type
        self._schema = response_schema
        self._frames = list(frames)
        self._frames_key: tuple[tuple[int, Path], ...] | None = None

    @property
    def file_uri(self) -> str:
        return self._file_uri

    def generate(
        self,
        *,
        system_instruction: str,
        prompt: str,
        frames: Sequence[FrameImage] | None = None,
    ) -> ModelReply:
        owner = self._owner
        if frames is not None:
            # Кадры готовы позже загрузки ролика: кодируем один раз и запоминаем.
            key = tuple((frame.number, frame.path) for frame in frames)
            if key != self._frames_key:
                self._frames = encode_frames(frames)
                self._frames_key = key

        def request_for(model: str) -> dict[str, Any]:
            return build_interaction_request(
                model=model,
                file_uri=self._file_uri,
                mime_type=self._mime_type,
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=self._schema,
                config=owner.config,
                frames=self._frames,
            )

        interaction, model = owner.create_with_fallback(request_for)
        status = getattr(interaction, "status", None)
        text = getattr(interaction, "output_text", None)
        logger.info("Ответ Gemini", extra={"status": str(status), "model": model})
        if status != "completed" or not isinstance(text, str) or not text.strip():
            raise ExternalServiceError(
                SERVICE,
                f"Модель {model} не завершила ответ (статус {status})",
                retryable=False,
            )

        usage = getattr(interaction, "usage", None)
        input_tokens = getattr(usage, "total_input_tokens", None)
        output = getattr(usage, "total_output_tokens", None)
        thoughts = getattr(usage, "total_thought_tokens", None)
        # Рассуждения тарифицируются как выходные токены.
        output_tokens = None if output is None else output + (thoughts or 0)
        answered = getattr(interaction, "model", None)
        return ModelReply(
            text=text,
            input_tokens=input_tokens if isinstance(input_tokens, int) else None,
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            model_version=str(answered) if answered else model,
        )


class GeminiVideoModel:
    """Реализация VideoModel поверх google-genai с повторами и запасными моделями."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        config: AiReviewConfig,
        fallback_models: Sequence[str] = (),
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        quota: ModelQuota | None = None,
    ) -> None:
        self.client = client if client is not None else make_sdk_client(api_key, config)
        # Лимиты бесплатного уровня по моделям (минута — в памяти, сутки — файл).
        self.quota = quota
        self._models = [model, *[name for name in fallback_models if name and name != model]]
        self.config = config
        # Память процесса (воркер живёт долго): кто последним ответил и кто недавно отказал.
        self._last_success: tuple[str, float] | None = None
        self._unavailable_until: dict[str, float] = {}
        self._sleep = sleep
        self._clock = clock
        self.uploaded_files: list[str] = []
        self.undeleted_files: list[str] = []

    @property
    def model(self) -> str:
        """Основная модель (из GEMINI_MODEL)."""
        return self._models[0]

    @property
    def models(self) -> list[str]:
        return list(self._models)

    # ---------- Interactions API: повторы и запасные модели ----------

    def model_order(self) -> list[str]:
        """Модели для следующего запроса, по порядку.

        Первой идёт модель, ответившая успешно не дольше sticky_model_sec назад, затем
        остальные в порядке из .env. Исчерпавшие суточную квоту и недавно отказавшие (503,
        429, таймаут) пропускаются: ждать их таймаута незачем. Если пропускаются все, но
        квота есть, пробуем одну — ту, чей срок пропуска кончается раньше.
        """
        now = self._clock()
        order = [name for name in self._models if not self._exhausted(name)]
        if self._last_success is not None:
            name, moment = self._last_success
            if now - moment <= self.config.sticky_model_sec and name in order:
                order = [name, *[item for item in order if item != name]]
        ready = [name for name in order if self._unavailable_until.get(name, 0.0) <= now]
        if ready or not order:
            return ready
        return [min(order, key=lambda name: self._unavailable_until[name])]

    def _exhausted(self, model: str) -> bool:
        return self.quota is not None and self.quota.is_exhausted(model)

    def ensure_available(self) -> None:
        """До платных шагов: если суточная квота кончилась у всех моделей, проверка не
        начинается (иначе впустую уходят Groq, загрузка ролика и минута ожидания)."""
        if all(self._exhausted(name) for name in self._models):
            raise self._overloaded(None)

    def _overloaded(self, last_error: ExternalServiceError | None) -> ServiceOverloadedError:
        tried = ", ".join(self._models)
        return ServiceOverloadedError(
            SERVICE,
            f"Все модели Gemini недоступны или перегружены ({tried}). Попробуй позже",
            details=last_error.details if last_error else None,
        )

    def unavailable_models(self) -> dict[str, float]:
        """Сколько секунд ещё пропускается каждая недавно отказавшая модель."""
        now = self._clock()
        return {
            name: round(until - now, 1)
            for name, until in self._unavailable_until.items()
            if until > now
        }

    def _mark_unavailable(self, model: str, seconds: float) -> None:
        self._unavailable_until[model] = self._clock() + seconds
        logger.warning(
            "Модель Gemini временно пропускается", extra={"model": model, "seconds": seconds}
        )

    def create_with_fallback(self, request_for: Callable[[str], dict[str, Any]]) -> tuple[Any, str]:
        """Пробует модели по порядку model_order() в пределах общего лимита времени."""
        total_deadline = self._clock() + self.config.total_time_budget_sec
        order = self.model_order()
        last_error: ExternalServiceError | None = None
        for model in self._models:
            if self._exhausted(model):
                # Суточная квота кончилась (отметка из файла переживает перезапуск).
                record_gemini_attempt(model=model, attempt=0, sec=0.0, result="quota_day")
        for model in order:
            if self._clock() >= total_deadline:
                break
            cooling = self._unavailable_until.get(model, 0.0) > self._clock()
            try:
                interaction = self._create_with_retries(
                    model, request_for(model), total_deadline, single_attempt=cooling
                )
            except ExternalServiceError as error:
                if not error.retryable:
                    raise
                last_error = error
                logger.warning(
                    "Модель Gemini недоступна, пробуем следующую",
                    extra={"model": model, "google_status": error.details.get("status")},
                )
                continue
            if model != self.model:
                logger.warning(
                    "Ответила запасная модель Gemini",
                    extra={"model": model, "primary": self.model},
                )
            self._unavailable_until.pop(model, None)
            self._last_success = (model, self._clock())
            return interaction, model

        raise self._overloaded(last_error)

    def _create_with_retries(
        self,
        model: str,
        request: dict[str, Any],
        total_deadline: float,
        *,
        single_attempt: bool = False,
    ) -> Any:
        """Запрос к одной модели: не больше len(retry_delays_sec) быстрых повторов.

        Сразу к следующей модели (а эта пропускается unavailable_cooldown_sec):
        таймаут (зависший запрос повторять дорого), просьба Google подождать дольше
        быстрой паузы (дневной лимит — на quota_cooldown_sec), исчерпанные повторы.
        """
        delays = () if single_attempt else self.config.retry_delays_sec
        deadline = min(self._clock() + self.config.model_time_budget_sec, total_deadline)
        for attempt in range(len(delays) + 1):
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise ExternalServiceError(
                    SERVICE,
                    f"Модель {model}: исчерпан лимит времени",
                    retryable=True,
                    code="timeout",
                )
            per_minute: int | None = None
            if self.quota is not None:
                wait = min(self.quota.max_wait_sec, max(remaining - 1.0, 0.0))
                with timed("gemini.rpm_wait"):
                    allowed = self.quota.acquire(model, wait)
                if not allowed:
                    record_gemini_attempt(
                        model=model,
                        attempt=attempt + 1,
                        sec=0.0,
                        result="rpm_full",
                        minute_requests=self.quota.minute_count(model),
                    )
                    raise ExternalServiceError(
                        SERVICE,
                        f"Модель {model}: занят минутный лимит",
                        retryable=True,
                        code="rate_limited",
                    )
                per_minute = self.quota.minute_count(model)
                remaining = deadline - self._clock()
            limit = (
                self.config.cooling_request_timeout_sec
                if single_attempt
                else self.config.request_timeout_sec
            )
            timeout = min(limit, remaining)
            started = self._clock()
            try:
                with timed("gemini.generate"):
                    interaction = self.client.interactions.create(**request, timeout=timeout)
            except Exception as exc:  # SDK бросает разные классы ошибок
                error = _to_service_error(exc, "оценка видео", model=model)
                record_gemini_attempt(
                    model=model,
                    attempt=attempt + 1,
                    sec=self._clock() - started,
                    result=_attempt_result(exc),
                    google_status=_as_str(error.details.get("status")),
                    minute_requests=per_minute,
                )
                logger.warning(
                    "Сбой запроса к Gemini",
                    extra={
                        "model": model,
                        "attempt": attempt + 1,
                        "status": _status_of(exc),
                        "google_status": error.details.get("status"),
                        "error": type(exc).__name__,
                    },
                )
                if not error.retryable:
                    raise error from exc
                requested = server_retry_after(exc)
                if is_daily_quota(exc) or (requested is not None and math.isinf(requested)):
                    # Суточная квота: до ближайшего сброса, а не на несколько минут.
                    if self.quota is not None:
                        self.quota.mark_daily_exhausted(model)
                    else:
                        self._mark_unavailable(model, self.config.quota_cooldown_sec)
                    raise error from exc
                if (
                    attempt == len(delays)
                    or _is_timeout(exc)
                    or (requested is not None and requested > delays[attempt])
                ):
                    self._mark_unavailable(
                        model, max(self.config.unavailable_cooldown_sec, requested or 0.0)
                    )
                    raise error from exc
                delay = delays[attempt]
                if self._clock() + delay >= deadline:
                    self._mark_unavailable(model, self.config.unavailable_cooldown_sec)
                    raise error from exc
                with timed("gemini.retry_sleep"):
                    self._sleep(delay)
                continue
            record_gemini_attempt(
                model=model,
                attempt=attempt + 1,
                sec=self._clock() - started,
                result="ok",
                minute_requests=per_minute,
            )
            if self.quota is not None:
                self.quota.record_success(model)
            return interaction
        raise ExternalServiceError(
            SERVICE, f"Модель {model} недоступна", retryable=True, code="unavailable"
        )

    # ---------- Files API ----------

    def call_with_retries(self, call: Callable[[], Any], *, action: str) -> Any:
        """Повтор запросов к Files API с нарастающей паузой при сетевых сбоях, 429 и 5xx."""
        last_error: ExternalServiceError | None = None
        for attempt in range(1, FILES_ATTEMPTS + 1):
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
                if not error.retryable:
                    raise error from exc
                last_error = error
                if attempt < FILES_ATTEMPTS:
                    self._sleep(self.config.backoff_sec * 2 ** (attempt - 1))
        assert last_error is not None
        raise last_error

    @contextmanager
    def open_video(
        self,
        video_path: Path,
        mime_type: str,
        *,
        response_schema: dict[str, Any],
        frames: Sequence[FrameImage] = (),
    ) -> Iterator[_GeminiSession]:
        interactions_mime = INTERACTIONS_MIME.get(mime_type)
        if interactions_mime is None:
            raise ExternalServiceError(
                SERVICE,
                "Поддерживаются только видео MP4 и MOV",
                retryable=False,
                code="input_rejected",
            )

        with timed("gemini.upload"):
            uploaded = self.call_with_retries(
                lambda: self.client.files.upload(
                    file=str(video_path), config={"mime_type": mime_type}
                ),
                action="загрузка видео",
            )
        name = getattr(uploaded, "name", None)
        if name:
            self.uploaded_files.append(name)
        try:
            with timed("gemini.wait_active"):
                active = self._wait_until_active(uploaded)
            uri = getattr(active, "uri", None)
            if not isinstance(uri, str) or not uri:
                raise ExternalServiceError(
                    SERVICE,
                    "Gemini не вернул ссылку на загруженное видео",
                    retryable=True,
                    code="invalid_response",
                )
            yield _GeminiSession(
                self, uri, interactions_mime, response_schema, encode_frames(frames)
            )
        finally:
            # Выполняется и при ошибке, и при Ctrl+C (KeyboardInterrupt).
            if name:
                with timed("gemini.delete"):
                    self._delete(name)

    def _wait_until_active(self, uploaded: Any) -> Any:
        timeout = self.config.file_ready_timeout_sec
        deadline = self._clock() + timeout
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
                    SERVICE,
                    f"Gemini не обработал видео за {timeout:.0f} с",
                    retryable=True,
                    code="timeout",
                )
            self._sleep(POLL_INTERVAL_SEC)
            current = self.call_with_retries(
                partial(self.client.files.get, name=getattr(current, "name", None)),
                action="проверка видео",
            )

    def _delete(self, name: str) -> None:
        """Удаляет файл; неудача не скрывает основную ошибку, но запоминается."""
        try:
            self.client.files.delete(name=name)
        except BaseException as exc:  # и Ctrl+C во время удаления
            self.undeleted_files.append(name)
            logger.warning(
                "Не удалось удалить видео из Gemini",
                extra={"status": _status_of(exc), "error": type(exc).__name__},
            )
            if not isinstance(exc, Exception):
                raise


def _attempt_result(exc: BaseException) -> str:
    """Итог неудачной попытки для замера: HTTP-код, timeout или error."""
    status = _status_of(exc)
    if status is not None:
        return str(status)
    return "timeout" if _is_timeout(exc) else "error"


def _as_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _state_name(file: Any) -> str:
    state = getattr(file, "state", None)
    name = getattr(state, "name", state)
    return str(name).upper() if name is not None else "STATE_UNSPECIFIED"
