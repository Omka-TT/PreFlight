"""Тренер на Gemini через Interactions API (google-genai), потоковый ответ с инструментами.

Сверено с исходниками google-genai 3.5.0 (_gaos/types/interactions):
- инструмент: {"type": "function", "name", "description", "parameters": <JSON Schema>};
- вызов приходит шагом function_call (id, name, arguments), результат отправляется шагом
  function_result (call_id, name, result, is_error);
- поток: события step.start (index, step), step.delta (index, delta: text / arguments_delta /
  thought_signature / …), step.stop, interaction.completed (interaction.steps, usage), error;
- store=False: история не хранится у Google, поэтому каждый вызов несёт её целиком
  (previous_interaction_id с store=False недоступен).

Не подтверждено документацией: нужно ли возвращать шаг thought с подписью вместе с
function_call. Клиент возвращает его, если подпись пришла; проверка — scripts/coach_check.py.
Содержимое запросов и ответов в лог не пишется.
"""

import json
import logging
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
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
from app.services.external import ExternalServiceError
from app.services.gemini_client import (
    _KEY_PATTERN,
    _to_service_error,
    is_daily_quota,
    server_retry_after,
)
from app.services.model_quota import ModelQuota

logger = logging.getLogger(__name__)

SERVICE = "Gemini"
ACTION = "ответ тренера"


def as_dict(value: Any) -> dict[str, Any]:
    """Событие SDK (pydantic) или словарь → словарь с именами полей API."""
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        result = dump(mode="json", by_alias=True, exclude_none=True)
        if isinstance(result, dict):
            return result
    return {}


def history_to_steps(history: Sequence[Message]) -> list[dict[str, Any]]:
    """Нейтральная история → шаги Interactions API."""
    steps: list[dict[str, Any]] = []
    for message in history:
        if isinstance(message, UserMessage):
            steps.append(
                {"type": "user_input", "content": [{"type": "text", "text": message.text}]}
            )
        elif isinstance(message, AssistantMessage):
            if message.provider == "gemini" and isinstance(message.raw, list):
                steps.extend(step for step in message.raw if isinstance(step, dict))
            elif message.text:
                steps.append(
                    {"type": "model_output", "content": [{"type": "text", "text": message.text}]}
                )
        elif isinstance(message, ToolResultsMessage):
            for result in message.results:
                step: dict[str, Any] = {
                    "type": "function_result",
                    "call_id": result.call_id,
                    "name": result.name,
                    "result": result.content,
                }
                if result.is_error:
                    step["is_error"] = True
                steps.append(step)
    return steps


def build_request(
    *,
    model: str,
    system: str,
    history: Sequence[Message],
    tools: Sequence[ToolSpec],
    max_output_tokens: int,
    config: AgentConfig,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": model,
        "input": history_to_steps(history),
        "system_instruction": system,
        "generation_config": {
            "max_output_tokens": max_output_tokens,
            "thinking_level": config.gemini.thinking_level_for(model),
        },
        "store": False,
    }
    if tools:
        request["tools"] = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            }
            for tool in tools
        ]
    return request


@dataclass
class _Step:
    type: str
    data: dict[str, Any]
    text: list[str] = field(default_factory=list)
    arguments: list[str] = field(default_factory=list)
    signature: str | None = None


class StreamAccumulator:
    """Собирает шаги ответа из событий потока: текст, вызовы инструментов, подписи мыслей."""

    def __init__(self) -> None:
        self._steps: dict[int, _Step] = {}
        self._usage: dict[str, Any] = {}
        self._completed_steps: list[dict[str, Any]] = []
        self.status: str | None = None
        self.used_completed_steps = False

    def feed(self, event: dict[str, Any]) -> str:
        """Обрабатывает событие и возвращает новый текст для пользователя (или '')."""
        kind = event.get("event_type")
        if kind == "step.start":
            step = event.get("step") or {}
            self._steps[int(event.get("index", len(self._steps)))] = _Step(
                type=str(step.get("type", "")), data=dict(step)
            )
            if step.get("type") == "model_output":
                return "".join(
                    str(part.get("text", ""))
                    for part in step.get("content") or []
                    if isinstance(part, dict) and part.get("type") == "text"
                )
            return ""
        if kind == "step.delta":
            current = self._steps.get(int(event.get("index", -1)))
            delta = event.get("delta") or {}
            delta_type = delta.get("type")
            if current is None:
                return ""
            if delta_type == "text" and current.type == "model_output":
                text = str(delta.get("text", ""))
                current.text.append(text)
                return text
            if delta_type == "arguments_delta":
                current.arguments.append(str(delta.get("arguments", "")))
            elif delta_type == "thought_signature" and delta.get("signature"):
                current.signature = str(delta["signature"])
            return ""
        if kind == "step.stop":
            usage = event.get("usage")
            if isinstance(usage, dict):
                self._usage = usage
            return ""
        if kind == "interaction.completed":
            interaction = event.get("interaction") or {}
            self.status = interaction.get("status")
            if isinstance(interaction.get("usage"), dict):
                self._usage = interaction["usage"]
            steps = interaction.get("steps")
            if isinstance(steps, list):
                self._completed_steps = [step for step in steps if isinstance(step, dict)]
            return ""
        if kind == "error":
            error = event.get("error") or {}
            raise ExternalServiceError(
                SERVICE,
                "Gemini прервал ответ тренера",
                retryable=True,
                code="interrupted",
                details={
                    "http_status": error.get("code")
                    if isinstance(error.get("code"), int)
                    else None,
                    "status": error.get("status") if isinstance(error.get("status"), str) else None,
                    "message": _error_text(error.get("message")),
                },
            )
        return ""

    def finish(self, model: str) -> TurnEnd:
        raw: list[dict[str, Any]] = []
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        completed_signatures = [
            step.get("signature")
            for step in self._completed_steps
            if step.get("type") == "thought" and step.get("signature")
        ]
        for index in sorted(self._steps):
            step = self._steps[index]
            if step.type == "model_output":
                start_text = "".join(
                    str(part.get("text", ""))
                    for part in step.data.get("content") or []
                    if isinstance(part, dict) and part.get("type") == "text"
                )
                text = start_text + "".join(step.text)
                text_parts.append(text)
                if text:
                    raw.append(
                        {"type": "model_output", "content": [{"type": "text", "text": text}]}
                    )
            elif step.type == "thought":
                signature = step.signature or step.data.get("signature")
                if not signature and completed_signatures:
                    signature = completed_signatures.pop(0)
                if signature:
                    raw.append({"type": "thought", "signature": signature})
            elif step.type == "function_call":
                arguments = _arguments(step)
                call = ToolCall(
                    id=str(step.data.get("id", "")),
                    name=str(step.data.get("name", "")),
                    arguments=arguments,
                )
                calls.append(call)
                raw.append(
                    {
                        "type": "function_call",
                        "id": call.id,
                        "name": call.name,
                        "arguments": arguments,
                    }
                )
        if not self._steps and self._completed_steps:
            # Поток без step-событий: берём итоговые шаги из interaction.completed.
            self.used_completed_steps = True
            for done in self._completed_steps:
                if done.get("type") == "model_output":
                    text = "".join(
                        str(part.get("text", ""))
                        for part in done.get("content") or []
                        if isinstance(part, dict)
                    )
                    text_parts.append(text)
                    raw.append(done)
                elif done.get("type") == "function_call":
                    args = done.get("arguments")
                    calls.append(
                        ToolCall(
                            id=str(done.get("id", "")),
                            name=str(done.get("name", "")),
                            arguments=args if isinstance(args, dict) else {},
                        )
                    )
                    raw.append(done)
                elif done.get("type") == "thought" and done.get("signature"):
                    raw.append({"type": "thought", "signature": done["signature"]})
        usage = self._usage
        output = _int(usage.get("total_output_tokens")) + _int(usage.get("total_thought_tokens"))
        stop = "tool_calls" if calls else ("max_tokens" if self.status == "incomplete" else "end")
        return TurnEnd(
            message=AssistantMessage(
                text="".join(text_parts), tool_calls=tuple(calls), raw=raw, provider="gemini"
            ),
            usage=TurnUsage(
                input_tokens=_int(usage.get("total_input_tokens")),
                output_tokens=output,
                cache_read_tokens=_int(usage.get("total_cached_tokens")),
            ),
            model=model,
            stop_reason=stop,
        )


def _error_text(value: Any) -> str | None:
    """Текст ошибки сервиса для лога: без ключей API, одной строкой, не длиннее 300."""
    if not isinstance(value, str) or not value.strip():
        return None
    return _KEY_PATTERN.sub("[ключ скрыт]", " ".join(value.split()))[:300]


def _arguments(step: _Step) -> dict[str, Any]:
    joined = "".join(step.arguments).strip()
    if joined:
        try:
            parsed = json.loads(joined)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    initial = step.data.get("arguments")
    return initial if isinstance(initial, dict) else {}


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def make_coach_sdk_client(api_key: str, config: AgentConfig) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            api_version=config.gemini.api_version,
            timeout=int(config.requests.request_timeout_sec * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


class GeminiCoachModel:
    provider: AgentProvider = "gemini"

    def __init__(
        self,
        *,
        client: Any,
        model: str,
        fallback_models: Sequence[str],
        config: AgentConfig,
        sleep: Callable[[float], None] | None = None,
        quota: ModelQuota | None = None,
    ) -> None:
        self.client = client
        self.quota = quota
        self._model = model
        self._models = [model, *[name for name in fallback_models if name != model]]
        self._config = config
        self._sleep = sleep
        # Сводка последнего вызова для coach_check.py: какие пути сработали.
        self.last_used_completed_steps = False

    @property
    def model(self) -> str:
        return self._model

    @property
    def models(self) -> list[str]:
        return list(self._models)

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
                config=self._config,
            )
            stream = self.client.interactions.create(**request, stream=True, timeout=timeout)
            accumulator = StreamAccumulator()
            try:
                for event in stream:
                    text = accumulator.feed(as_dict(event))
                    if text:
                        yield TextDelta(text)
            finally:
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
            end = accumulator.finish(model)
            self.last_used_completed_steps = accumulator.used_completed_steps
            yield end

        yield from stream_with_retries(
            service=SERVICE,
            models=self._models,
            open_stream=open_stream,
            to_error=lambda exc, model: _to_service_error(exc, ACTION, model=model),
            retry_after=server_retry_after,
            config=self._config.requests,
            sleep=self._sleep or time.sleep,
            budget_sec=budget_sec,
            quota=self.quota,
            daily_quota=is_daily_quota,
        )
