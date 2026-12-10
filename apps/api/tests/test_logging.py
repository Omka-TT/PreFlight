import json
import logging

from app.core.logging import JsonFormatter


def test_json_formatter_outputs_valid_json_with_extra_fields() -> None:
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Привет, %s",
        args=("мир",),
        exc_info=None,
    )
    record.__dict__["project_id"] = "abc"

    payload = json.loads(JsonFormatter().format(record))

    assert payload["message"] == "Привет, мир"
    assert payload["level"] == "INFO"
    assert payload["project_id"] == "abc"


def test_console_formatter_shows_codes_only() -> None:
    from app.core.logging import ConsoleFormatter

    record = logging.LogRecord(
        name="test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Сбой запроса к Gemini",
        args=(),
        exc_info=None,
    )
    record.__dict__.update({"model": "gemini-3.8-flash", "attempt": 2, "status": 503})

    line = ConsoleFormatter().format(record)

    assert line == "  · Сбой запроса к Gemini (model=gemini-3.8-flash, attempt=2, status=503)"


def test_console_formatter_shows_why_a_service_refused() -> None:
    """Без причины в журнале воркера отказ Gemini на MOV (10.12.2026) был виден только кодом."""
    from app.core.logging import ConsoleFormatter
    from app.services.external import ExternalServiceError

    error = ExternalServiceError(
        "Gemini",
        "Gemini отклонил запрос",
        retryable=False,
        details={"http_status": 400, "status": "INVALID_ARGUMENT", "message": "Bad mime type"},
        code="rejected",
    )
    record = logging.makeLogRecord({"msg": "Внешний сервис отказал", **error.log_fields()})

    line = ConsoleFormatter().format(record)

    assert "service=Gemini, error_code=rejected, http_status=400" in line
    assert "reason=Bad mime type" in line
