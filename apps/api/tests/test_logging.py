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
