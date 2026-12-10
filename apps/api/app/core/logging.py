"""JSON-логи в stdout: одна строка на событие."""

import json
import logging
import sys
from datetime import UTC, datetime

# Стандартные атрибуты LogRecord: всё остальное считаем полями из extra={...}.
_RESERVED = frozenset(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(level: str) -> None:
    """Настраивает корневой логгер. Повторный вызов не дублирует обработчики."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


# Поля из extra, которые показываются в консоли ручных скриптов.
_CONSOLE_FIELDS = (
    "model",
    "attempt",
    "status",
    "google_status",
    "action",
    # Причина отказа внешнего сервиса (ExternalServiceError.log_fields): только его ответ.
    "service",
    "error_code",
    "http_status",
    "provider_status",
    "reason",
)


class ConsoleFormatter(logging.Formatter):
    """Короткая строка для ручных скриптов: «  · сообщение (model=…, status=…)»."""

    def format(self, record: logging.LogRecord) -> str:
        fields = [
            f"{name}={record.__dict__[name]}"
            for name in _CONSOLE_FIELDS
            if record.__dict__.get(name) is not None
        ]
        suffix = f" ({', '.join(fields)})" if fields else ""
        return f"  · {record.getMessage()}{suffix}"


def configure_console_logging(level: str = "WARNING") -> None:
    """Логи ручных скриптов в stderr: только сообщения и коды, без содержимого запросов."""
    handler = logging.StreamHandler()
    handler.setFormatter(ConsoleFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    # Библиотеки HTTP пишут адреса запросов на уровне INFO; в консоли они не нужны.
    for noisy in ("httpx", "httpx2", "google_genai"):
        logging.getLogger(noisy).setLevel("WARNING")
