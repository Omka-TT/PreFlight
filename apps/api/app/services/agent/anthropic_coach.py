"""Тренер на Claude через Anthropic Messages API (официальный SDK anthropic), поток с tool use.

- client.messages.stream(...): события "text" несут дельты текста, итог —
  stream.get_final_message() с блоками content (text, tool_use, thinking) и usage;
- инструмент: {"name", "description", "input_schema"}; вызов — блок tool_use (id, name,
  input); результат — блок tool_result (tool_use_id, content, is_error) в сообщении user;
- ход ассистента возвращается модели блоками из get_final_message без изменений;
- системный промпт помечен cache_control: префикс «инструменты + система» кешируется,
  повторные вызовы внутри ответа и диалога дешевле;
- собственные повторы SDK отключены (max_retries=0): повторы и паузы — в retry.py.

Содержимое запросов и ответов в лог не пишется.
"""

import logging
import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from app.core.agent_config import AgentConfig, AgentProvider
from app.services.agent.model import (
    AssistantMessage,
    Message,
    ModelEvent,
    TextDelta,
    ToolCall,
    ToolResultsMessage,
    ToolSpec,
    TurnEnd,
    TurnUsage,
    UserMessage,
)
from app.services.agent.retry import stream_with_retries
from app.services.external import ExternalServiceError, code_for_status

logger = logging.getLogger(__name__)

SERVICE = "Anthropic"
RETRYABLE_STATUSES = {408, 409, 429, 500, 502, 503, 504, 529}
# Claude требует, чтобы диалог начинался с сообщения пользователя. Если история
# начинается с приветствия тренера, перед ним ставится эта служебная реплика.
OPENING_USER_TEXT = "(Пользователь открыл отчёт и чат с тренером.)"


def history_to_messages(history: Sequence[Message]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []

    def push(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})

    for message in history:
        if isinstance(message, UserMessage):
            push("user", [{"type": "text", "text": message.text}])
        elif isinstance(message, AssistantMessage):
            if message.provider == "anthropic" and isinstance(message.raw, list):
                push("assistant", [block for block in message.raw if isinstance(block, dict)])
            elif message.text:
                push("assistant", [{"type": "text", "text": message.text}])
        elif isinstance(message, ToolResultsMessage):
            push(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": result.call_id,
                        "content": result.content,
                        "is_error": result.is_error,
                    }
                    for result in message.results
                ],
            )
    if messages and messages[0]["role"] != "user":
        messages.insert(
            0, {"role": "user", "content": [{"type": "text", "text": OPENING_USER_TEXT}]}
        )
    return messages


def build_request(
    *,
    model: str,
    system: str,
    history: Sequence[Message],
    tools: Sequence[ToolSpec],
    max_output_tokens: int,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": history_to_messages(history),
    }
    if tools:
        request["tools"] = [
            {"name": tool.name, "description": tool.description, "input_schema": tool.parameters}
            for tool in tools
        ]
    return request


def _status_of(exc: BaseException) -> int | None:
    value = getattr(exc, "status_code", None)
    return value if isinstance(value, int) else None


def to_service_error(exc: BaseException, model: str) -> ExternalServiceError:
    status = _status_of(exc)
    body: Any = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    error_type = error.get("type") if isinstance(error, dict) else None
    raw_message = error.get("message") if isinstance(error, dict) else None
    details: dict[str, str | int | None] = {
        "http_status": status,
        "status": error_type if isinstance(error_type, str) else type(exc).__name__,
        "message": " ".join(raw_message.split())[:500] if isinstance(raw_message, str) else None,
    }
    name = type(exc).__name__
    if status in {401, 403}:
        return ExternalServiceError(
            SERVICE,
            "Ключ Anthropic не подошёл. Проверь ANTHROPIC_API_KEY в .env",
            retryable=False,
            details=details,
            code="configuration",
        )
    if status == 404:
        return ExternalServiceError(
            SERVICE,
            f"Модель {model} не найдена. Проверь AGENT_MODEL в .env",
            retryable=False,
            details=details,
            code="configuration",
        )
    if status == 400:
        return ExternalServiceError(
            SERVICE,
            "Anthropic отклонил запрос тренера",
            retryable=False,
            details=details,
            code="rejected",
        )
    if status is None and ("Timeout" in name or "Connection" in name):
        return ExternalServiceError(
            SERVICE,
            f"Модель {model} не ответила вовремя",
            retryable=True,
            details=details,
            code="timeout" if "Timeout" in name else "network",
        )
    retryable = status is None or status in RETRYABLE_STATUSES
    return ExternalServiceError(
        SERVICE,
        f"Модель {model} временно недоступна",
        retryable=retryable,
        details=details,
        code=code_for_status(status),
    )


def retry_after(exc: BaseException) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    value = headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _block_dict(block: Any) -> dict[str, Any]:
    if isinstance(block, dict):
        return block
    dump = getattr(block, "model_dump", None)
    if callable(dump):
        result = dump(mode="json", exclude_none=True)
        if isinstance(result, dict):
            return result
    return {}


def final_to_turn_end(final: Any, model: str) -> TurnEnd:
    blocks = [_block_dict(block) for block in getattr(final, "content", None) or []]
    text = "".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text")
    calls = tuple(
        ToolCall(
            id=str(block.get("id", "")),
            name=str(block.get("name", "")),
            arguments=block["input"] if isinstance(block.get("input"), dict) else {},
        )
        for block in blocks
        if block.get("type") == "tool_use"
    )
    usage = getattr(final, "usage", None)

    def count(name: str) -> int:
        value = getattr(usage, name, None)
        return value if isinstance(value, int) else 0

    reason = getattr(final, "stop_reason", None)
    stop = {"tool_use": "tool_calls", "end_turn": "end", "max_tokens": "max_tokens"}.get(
        str(reason), "other"
    )
    return TurnEnd(
        message=AssistantMessage(text=text, tool_calls=calls, raw=blocks, provider="anthropic"),
        usage=TurnUsage(
            input_tokens=count("input_tokens"),
            output_tokens=count("output_tokens"),
            cache_read_tokens=count("cache_read_input_tokens"),
            cache_write_tokens=count("cache_creation_input_tokens"),
        ),
        model=model,
        stop_reason=stop if not calls else "tool_calls",
    )


def make_anthropic_client(api_key: str, config: AgentConfig) -> Any:
    import anthropic

    return anthropic.Anthropic(
        api_key=api_key, max_retries=0, timeout=config.requests.request_timeout_sec
    )


class AnthropicCoachModel:
    provider: AgentProvider = "anthropic"

    def __init__(
        self,
        *,
        client: Any,
        model: str,
        config: AgentConfig,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.client = client
        self._model = model
        self._config = config
        self._sleep = sleep

    @property
    def model(self) -> str:
        return self._model

    @property
    def models(self) -> list[str]:
        return [self._model]

    def stream_turn(
        self,
        *,
        system: str,
        history: Sequence[Message],
        tools: Sequence[ToolSpec],
        max_output_tokens: int,
        budget_sec: float | None = None,
    ) -> Iterator[ModelEvent]:
        def open_stream(model: str, timeout: float) -> Iterator[ModelEvent]:
            request = build_request(
                model=model,
                system=system,
                history=history,
                tools=tools,
                max_output_tokens=max_output_tokens,
            )
            with self.client.messages.stream(**request, timeout=timeout) as stream:
                for event in stream:
                    if getattr(event, "type", None) == "text":
                        text = getattr(event, "text", "")
                        if isinstance(text, str) and text:
                            yield TextDelta(text)
                final = stream.get_final_message()
            yield final_to_turn_end(final, model)

        yield from stream_with_retries(
            service=SERVICE,
            models=self.models,
            open_stream=open_stream,
            to_error=to_service_error,
            retry_after=retry_after,
            config=self._config.requests,
            sleep=self._sleep or time.sleep,
            budget_sec=budget_sec,
        )
