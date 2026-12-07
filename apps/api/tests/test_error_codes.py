"""Коды ошибок внешних сервисов и тексты для пользователя (спринт 08.12.2026).

Пользователь видит текст по коду: без названий моделей и технических причин провайдера;
техническая причина остаётся в message и в логе.
"""

from collections.abc import Iterator
from typing import Any

import pytest

from app.core.agent_config import RequestsConfig
from app.core.messages import translate
from app.services.agent import retry
from app.services.agent.loop import (
    BROKEN_ANSWER,
    COACH_LIMIT,
    COACH_NO_ANSWER,
    COACH_UNAVAILABLE,
    DEADLINE_ANSWER,
    coach_error_message,
)
from app.services.agent.model import ModelEvent, TextDelta
from app.services.external import ExternalServiceError, code_for_status
from app.services.gemini_client import _to_service_error
from app.services.jobs import _fail_reason
from app.services.processing import (
    AI_LIMIT_MESSAGE,
    AI_UNAVAILABLE_MESSAGE,
    ANALYSIS_FAILED_MESSAGE,
    analysis_error,
)

MODEL_NAMES = ("gemini-3.6-flash", "gemini-3.5-flash-lite")


class SdkError(Exception):
    """Ошибка SDK с кодом HTTP (как у google-genai)."""

    def __init__(self, status: int | None, text: str = "", body: Any = None) -> None:
        super().__init__(text)
        self.status_code = status
        self.body = body


class SdkTimeout(Exception):
    pass


@pytest.mark.parametrize(
    ("status", "timed_out", "code"),
    [
        (None, True, "timeout"),
        (None, False, "network"),
        (408, False, "timeout"),
        (429, False, "rate_limited"),
        (400, False, "rejected"),
        (401, False, "configuration"),
        (403, False, "configuration"),
        (404, False, "configuration"),
        (500, False, "unavailable"),
        (503, False, "unavailable"),
    ],
)
def test_code_for_status(status: int | None, timed_out: bool, code: str) -> None:
    assert code_for_status(status, timed_out=timed_out) == code


def test_gemini_errors_get_codes_and_keep_details_for_logs() -> None:
    busy = _to_service_error(SdkError(503, "overloaded"), "анализ", model="gemini-3.6-flash")
    assert busy.code == "unavailable" and busy.retryable
    # Название модели — только в техническом сообщении для лога.
    assert "gemini-3.6-flash" in busy.message

    minute = _to_service_error(SdkError(429, "per minute"), "анализ", model="m")
    assert minute.code == "rate_limited" and minute.retryable

    daily = _to_service_error(
        SdkError(429, "quota", body={"error": {"message": "Quota exceeded for requests per day"}}),
        "анализ",
        model="m",
    )
    assert daily.code == "quota_exceeded"

    timeout = _to_service_error(SdkTimeout("Read timed out"), "анализ", model="m")
    assert timeout.code == "timeout" and timeout.retryable

    rejected = _to_service_error(SdkError(400, "bad field"), "анализ", model="m")
    assert rejected.code == "rejected" and not rejected.retryable

    missing = _to_service_error(SdkError(404), "анализ", model="m")
    assert missing.code == "configuration" and not missing.retryable

    key = _to_service_error(SdkError(403), "анализ", model="m")
    assert key.code == "configuration" and not key.retryable


def test_error_log_fields_carry_the_code() -> None:
    error = ExternalServiceError("Gemini", "x", retryable=True, code="rate_limited")
    assert error.log_fields()["error_code"] == "rate_limited"
    assert ExternalServiceError("Gemini", "x", retryable=True).code == "unavailable"
    assert ExternalServiceError("Gemini", "x", retryable=False).code == "invalid_response"


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("rate_limited", COACH_LIMIT),
        ("quota_exceeded", COACH_LIMIT),
        ("invalid_response", COACH_NO_ANSWER),
        ("rejected", COACH_NO_ANSWER),
        ("interrupted", BROKEN_ANSWER),
        ("timeout", COACH_UNAVAILABLE),
        ("network", COACH_UNAVAILABLE),
        ("unavailable", COACH_UNAVAILABLE),
        ("configuration", COACH_UNAVAILABLE),
    ],
)
def test_coach_error_message_by_code(code: Any, message: str) -> None:
    error = ExternalServiceError(
        "Gemini", "Модель gemini-3.6-flash: 503", retryable=True, code=code
    )
    text = coach_error_message(error)
    assert text == message
    assert not any(name in text for name in MODEL_NAMES)


def test_coach_deadline_keeps_its_text() -> None:
    error = ExternalServiceError("Тренер", DEADLINE_ANSWER, retryable=True, code="timeout")
    assert coach_error_message(error) == DEADLINE_ANSWER


@pytest.mark.parametrize(
    ("code", "message", "reason"),
    [
        ("rate_limited", AI_LIMIT_MESSAGE, "ai_rate_limited"),
        ("quota_exceeded", AI_LIMIT_MESSAGE, "ai_rate_limited"),
        ("invalid_response", ANALYSIS_FAILED_MESSAGE, "analysis_failed"),
        ("rejected", ANALYSIS_FAILED_MESSAGE, "analysis_failed"),
        ("timeout", AI_UNAVAILABLE_MESSAGE, "ai_unavailable"),
        ("unavailable", AI_UNAVAILABLE_MESSAGE, "ai_unavailable"),
        ("configuration", AI_UNAVAILABLE_MESSAGE, "ai_unavailable"),
    ],
)
def test_analysis_error_by_code(code: Any, message: str, reason: str) -> None:
    error = ExternalServiceError(
        "Gemini", "Модель gemini-3.6-flash: сбой", retryable=True, code=code
    )
    assert analysis_error(error) == (message, reason)
    assert _fail_reason(reason) == reason


def test_analysis_error_about_the_file_is_shown_as_is() -> None:
    error = ExternalServiceError(
        "Groq", "Файл слишком большой", retryable=False, code="input_rejected"
    )
    assert analysis_error(error) == ("Файл слишком большой", None)


def test_unknown_fail_reason_is_dropped() -> None:
    assert _fail_reason("something") is None
    assert _fail_reason("overloaded") == "overloaded"


@pytest.mark.parametrize(
    "message",
    [
        COACH_UNAVAILABLE,
        COACH_LIMIT,
        COACH_NO_ANSWER,
        AI_UNAVAILABLE_MESSAGE,
        AI_LIMIT_MESSAGE,
        ANALYSIS_FAILED_MESSAGE,
    ],
)
@pytest.mark.parametrize("locale", ["en", "ky"])
def test_user_messages_are_translated(message: str, locale: Any) -> None:
    translated = translate(message, locale)
    assert translated and translated != message


# --- Запасные модели тренера ---------------------------------------------------------


CONFIG = RequestsConfig(request_timeout_sec=10, retry_delays_sec=(1,), total_time_budget_sec=60)


def _to_error(exc: Exception, model: str) -> ExternalServiceError:
    return _to_service_error(exc, "ответ тренера", model=model)


def _run(failures: dict[str, list[Exception]]) -> tuple[list[str], list[ModelEvent]]:
    calls: list[str] = []

    def open_stream(model: str, _timeout: float) -> Iterator[ModelEvent]:
        calls.append(model)
        queue = failures.get(model, [])
        if queue:
            raise queue.pop(0)
        yield TextDelta(text=f"ответ {model}")

    events = list(
        retry.stream_with_retries(
            service="Gemini",
            models=MODEL_NAMES,
            open_stream=open_stream,
            to_error=_to_error,
            retry_after=lambda _exc: None,
            config=CONFIG,
            clock=lambda: 0.0,
            sleep=lambda _sec: None,
        )
    )
    return calls, events


@pytest.mark.parametrize("status", [400, 404])
def test_rejected_by_one_model_goes_to_the_fallback(status: int) -> None:
    calls, events = _run({MODEL_NAMES[0]: [SdkError(status)]})
    # На той же модели не повторяется, запасная отвечает.
    assert calls == [MODEL_NAMES[0], MODEL_NAMES[1]]
    assert events == [TextDelta(text=f"ответ {MODEL_NAMES[1]}")]


@pytest.mark.parametrize("status", [401, 403])
def test_bad_key_does_not_try_the_fallback(status: int) -> None:
    with pytest.raises(ExternalServiceError) as error:
        _run({MODEL_NAMES[0]: [SdkError(status)]})
    assert error.value.code == "configuration"


def test_busy_model_is_retried_once_then_fallback() -> None:
    calls, _ = _run({MODEL_NAMES[0]: [SdkError(503), SdkError(503)]})
    assert calls == [MODEL_NAMES[0], MODEL_NAMES[0], MODEL_NAMES[1]]


def test_timeout_goes_straight_to_the_fallback() -> None:
    calls, _ = _run({MODEL_NAMES[0]: [SdkTimeout("Read timed out")]})
    assert calls == [MODEL_NAMES[0], MODEL_NAMES[1]]


def test_all_models_failed_keeps_the_last_code_without_model_names() -> None:
    limit = [SdkError(429, "per minute"), SdkError(429, "per minute")]
    with pytest.raises(ExternalServiceError) as error:
        _run({MODEL_NAMES[0]: list(limit), MODEL_NAMES[1]: list(limit)})
    assert error.value.code == "rate_limited"
    assert error.value.retryable
    assert not any(name in error.value.message for name in MODEL_NAMES)
    assert coach_error_message(error.value) == COACH_LIMIT


def test_no_endless_retries() -> None:
    always: dict[str, list[Exception]] = {
        model: [SdkError(503) for _ in range(20)] for model in MODEL_NAMES
    }
    with pytest.raises(ExternalServiceError):
        _run(always)
    remaining = sum(len(queue) for queue in always.values())
    # Две модели по (1 + число пауз) попыток.
    assert 40 - remaining == len(MODEL_NAMES) * (len(CONFIG.retry_delays_sec) + 1)
