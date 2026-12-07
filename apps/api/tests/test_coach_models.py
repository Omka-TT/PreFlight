"""Клиенты модели тренера на подменных SDK: поток, вызов инструментов, повторы, история."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.agent_config import AgentConfig, load_agent_config
from app.services.agent.anthropic_coach import (
    OPENING_USER_TEXT,
    AnthropicCoachModel,
    history_to_messages,
)
from app.services.agent.gemini_coach import GeminiCoachModel, build_request, history_to_steps
from app.services.agent.model import (
    AssistantMessage,
    ModelEvent,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    TurnEnd,
    UserMessage,
)
from app.services.external import ExternalServiceError

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
TOOL = ToolSpec(
    name="get_report",
    description="Отчёт проверки",
    parameters={
        "type": "object",
        "properties": {"project_id": {"type": "string"}},
        "required": ["project_id"],
        "additionalProperties": False,
    },
)


@pytest.fixture
def config() -> AgentConfig:
    return load_agent_config(REPO_CONFIG_DIR)


class HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _collect(events: Iterator[ModelEvent]) -> tuple[str, TurnEnd]:
    text = ""
    end: TurnEnd | None = None
    for event in events:
        if isinstance(event, TextDelta):
            text += event.text
        else:
            end = event
    assert end is not None
    return text, end


# ---------- Gemini ----------


def _text_events(text: str) -> list[dict[str, Any]]:
    return [
        {"event_type": "interaction.created", "interaction": {"id": "i1", "status": "in_progress"}},
        {"event_type": "step.start", "index": 0, "step": {"type": "model_output"}},
        *(
            {"event_type": "step.delta", "index": 0, "delta": {"type": "text", "text": part}}
            for part in (text[:5], text[5:])
        ),
        {"event_type": "step.stop", "index": 0},
        {
            "event_type": "interaction.completed",
            "interaction": {
                "id": "i1",
                "status": "completed",
                "usage": {
                    "total_input_tokens": 1200,
                    "total_output_tokens": 80,
                    "total_thought_tokens": 20,
                },
            },
        },
    ]


TOOL_EVENTS: list[dict[str, Any]] = [
    {"event_type": "step.start", "index": 0, "step": {"type": "thought"}},
    {
        "event_type": "step.delta",
        "index": 0,
        "delta": {"type": "thought_signature", "signature": "c2lnbmF0dXJl"},
    },
    {"event_type": "step.stop", "index": 0},
    {
        "event_type": "step.start",
        "index": 1,
        "step": {"type": "function_call", "id": "call-1", "name": "get_report", "arguments": {}},
    },
    {
        "event_type": "step.delta",
        "index": 1,
        "delta": {"type": "arguments_delta", "arguments": '{"project_'},
    },
    {
        "event_type": "step.delta",
        "index": 1,
        "delta": {"type": "arguments_delta", "arguments": 'id": "p-1"}'},
    },
    {"event_type": "step.stop", "index": 1},
    {
        "event_type": "interaction.completed",
        "interaction": {
            "id": "i2",
            "status": "requires_action",
            "usage": {"total_input_tokens": 900},
        },
    },
]


@dataclass
class FakeInteractions:
    script: list[list[dict[str, Any]] | Exception]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def create(self, **request: Any) -> Iterator[dict[str, Any]]:
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return iter(item)


def _gemini(
    config: AgentConfig, script: list[Any], fallbacks: tuple[str, ...] = ()
) -> tuple[GeminiCoachModel, FakeInteractions]:
    interactions = FakeInteractions(script)
    model = GeminiCoachModel(
        client=SimpleNamespace(interactions=interactions),
        model="gemini-3.5-flash-lite",
        fallback_models=fallbacks,
        config=config,
        sleep=lambda _sec: None,
    )
    return model, interactions


def test_gemini_streams_text_and_counts_thinking_as_output(config: AgentConfig) -> None:
    model, interactions = _gemini(config, [_text_events("Привет, это тренер")])

    text, end = _collect(
        model.stream_turn(
            system="system",
            history=[UserMessage("Что исправить?")],
            tools=[TOOL],
            max_output_tokens=800,
        )
    )

    assert text == "Привет, это тренер"
    assert end.message.text == text
    assert end.stop_reason == "end"
    assert end.usage.input_tokens == 1200
    assert end.usage.output_tokens == 100
    request = interactions.requests[0]
    assert request["store"] is False
    assert request["stream"] is True
    assert request["tools"][0] == {
        "type": "function",
        "name": "get_report",
        "description": "Отчёт проверки",
        "parameters": TOOL.parameters,
    }
    assert request["generation_config"]["max_output_tokens"] == 800


def test_gemini_rebuilds_function_call_and_keeps_thought_signature(config: AgentConfig) -> None:
    model, _ = _gemini(config, [TOOL_EVENTS])

    _text, end = _collect(
        model.stream_turn(
            system="s", history=[UserMessage("отчёт")], tools=[TOOL], max_output_tokens=800
        )
    )

    assert end.stop_reason == "tool_calls"
    assert end.message.tool_calls == (
        ToolCall(id="call-1", name="get_report", arguments={"project_id": "p-1"}),
    )
    assert end.message.raw == [
        {"type": "thought", "signature": "c2lnbmF0dXJl"},
        {
            "type": "function_call",
            "id": "call-1",
            "name": "get_report",
            "arguments": {"project_id": "p-1"},
        },
    ]

    steps = history_to_steps(
        [
            UserMessage("отчёт"),
            end.message,
            ToolResultsMessage(
                (ToolResult(call_id="call-1", name="get_report", content='{"data": 1}'),)
            ),
        ]
    )
    assert [step["type"] for step in steps] == [
        "user_input",
        "thought",
        "function_call",
        "function_result",
    ]
    assert steps[-1] == {
        "type": "function_result",
        "call_id": "call-1",
        "name": "get_report",
        "result": '{"data": 1}',
    }


def test_gemini_retries_before_first_word_then_uses_fallback(config: AgentConfig) -> None:
    # 02.12.2026: один быстрый повтор при 503, дальше сразу запасная (было до 4 попыток).
    model, interactions = _gemini(
        config,
        [
            HttpError(503),
            HttpError(503),
            _text_events("Запасная ответила"),
        ],
        fallbacks=("gemini-3.1-flash-lite",),
    )

    text, end = _collect(
        model.stream_turn(system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100)
    )

    assert text == "Запасная ответила"
    assert end.model == "gemini-3.1-flash-lite"
    assert [request["model"] for request in interactions.requests][-1] == "gemini-3.1-flash-lite"
    assert "tools" not in interactions.requests[-1]


def test_gemini_timeout_goes_straight_to_fallback(config: AgentConfig) -> None:
    # Зависшая модель не повторяется: ответ должен уложиться в 30 с.
    model, interactions = _gemini(
        config,
        [TimeoutError("timed out"), _text_events("Запасная ответила")],
        fallbacks=("gemini-3.1-flash-lite",),
    )
    text, _end = _collect(
        model.stream_turn(system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100)
    )
    assert text == "Запасная ответила"
    assert [request["model"] for request in interactions.requests] == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]


def test_coach_speed_settings(config: AgentConfig) -> None:
    # Решение владельца 07.12.2026: первое слово за 1,5-4 с, весь ответ за 6-15 с;
    # попытка — 14 с, весь ответ — не дольше 22 с, размышление минимальное.
    assert config.requests.request_timeout_sec <= 14
    assert config.requests.total_time_budget_sec <= 22
    assert config.requests.retry_delays_sec == (1,)
    assert config.limits.answer_deadline_sec <= 22
    assert config.gemini.thinking_level == "minimal"
    assert 900 <= config.limits.max_output_tokens <= 1100


def test_thinking_level_per_model(config: AgentConfig) -> None:
    # gemini-3.8-flash не знает minimal (документация Google, 07.12.2026): ему low.
    assert config.gemini.thinking_level_for("gemini-3.8-flash") == "low"
    assert config.gemini.thinking_level_for("gemini-3.6-flash") == "minimal"
    assert config.gemini.thinking_level_for("gemini-3.5-flash-lite") == "minimal"
    for model, level in (("gemini-3.8-flash", "low"), ("gemini-3.6-flash", "minimal")):
        request = build_request(
            model=model,
            system="s",
            history=[UserMessage("?")],
            tools=[],
            max_output_tokens=100,
            config=config,
        )
        assert request["generation_config"]["thinking_level"] == level


def test_gemini_does_not_retry_after_text_was_shown(config: AgentConfig) -> None:
    broken = [*_text_events("Начало ответа")[:3], {"event_type": "error", "error": {"code": 503}}]
    model, interactions = _gemini(config, [broken, _text_events("второй раз")])

    shown: list[str] = []
    with pytest.raises(ExternalServiceError):
        for event in model.stream_turn(
            system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100
        ):
            if isinstance(event, TextDelta):
                shown.append(event.text)

    assert shown == ["Начал"]
    assert len(interactions.requests) == 1


def test_gemini_bad_key_is_not_retried(config: AgentConfig) -> None:
    model, interactions = _gemini(config, [HttpError(403)], fallbacks=("gemini-3.1-flash-lite",))

    with pytest.raises(ExternalServiceError) as error:
        _collect(
            model.stream_turn(
                system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100
            )
        )

    assert error.value.retryable is False
    assert len(interactions.requests) == 1


# ---------- Anthropic ----------


@dataclass
class FakeAnthropicStream:
    texts: list[str]
    final: Any

    def __iter__(self) -> Iterator[Any]:
        for text in self.texts:
            yield SimpleNamespace(type="text", text=text)
        yield SimpleNamespace(type="message_stop")

    def get_final_message(self) -> Any:
        return self.final


@dataclass
class FakeMessages:
    script: list[FakeAnthropicStream | Exception]
    requests: list[dict[str, Any]] = field(default_factory=list)

    @contextmanager
    def stream(self, **request: Any) -> Iterator[FakeAnthropicStream]:
        self.requests.append(request)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        yield item


def _final(blocks: list[dict[str, Any]], stop: str) -> Any:
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop,
        usage=SimpleNamespace(
            input_tokens=300,
            output_tokens=40,
            cache_read_input_tokens=2000,
            cache_creation_input_tokens=0,
        ),
    )


def test_anthropic_streams_text_tool_use_and_cache_usage(config: AgentConfig) -> None:
    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": "Смотрю отчёт"},
        {"type": "tool_use", "id": "toolu_1", "name": "get_report", "input": {"project_id": "p-1"}},
    ]
    messages = FakeMessages([FakeAnthropicStream(["Смотрю ", "отчёт"], _final(blocks, "tool_use"))])
    model = AnthropicCoachModel(
        client=SimpleNamespace(messages=messages),
        model="claude-haiku-5-5",
        config=config,
        sleep=lambda _sec: None,
    )

    text, end = _collect(
        model.stream_turn(
            system="правила", history=[UserMessage("?")], tools=[TOOL], max_output_tokens=800
        )
    )

    assert text == "Смотрю отчёт"
    assert end.message.tool_calls == (
        ToolCall(id="toolu_1", name="get_report", arguments={"project_id": "p-1"}),
    )
    assert end.usage.cache_read_tokens == 2000
    request = messages.requests[0]
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert request["tools"][0]["input_schema"] == TOOL.parameters
    assert request["max_tokens"] == 800


def test_anthropic_history_starts_with_user_and_carries_tool_results() -> None:
    raw = [{"type": "tool_use", "id": "toolu_1", "name": "get_report", "input": {}}]
    messages = history_to_messages(
        [
            AssistantMessage(text="План из трёх пунктов", provider=None),
            UserMessage("Перепиши хук"),
            AssistantMessage(text="", tool_calls=(), raw=raw, provider="anthropic"),
            ToolResultsMessage((ToolResult(call_id="toolu_1", name="get_report", content="{}"),)),
        ]
    )

    assert messages[0] == {"role": "user", "content": [{"type": "text", "text": OPENING_USER_TEXT}]}
    assert [message["role"] for message in messages] == [
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
    ]
    assert messages[-1]["content"][0]["type"] == "tool_result"
    assert messages[-1]["content"][0]["tool_use_id"] == "toolu_1"


def test_anthropic_overload_is_retried(config: AgentConfig) -> None:
    ok = FakeAnthropicStream(["Готово"], _final([{"type": "text", "text": "Готово"}], "end_turn"))
    messages = FakeMessages([HttpError(529), ok])
    model = AnthropicCoachModel(
        client=SimpleNamespace(messages=messages),
        model="claude-haiku-5-5",
        config=config,
        sleep=lambda _sec: None,
    )

    text, end = _collect(
        model.stream_turn(system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100)
    )

    assert text == "Готово"
    assert end.stop_reason == "end"
    assert len(messages.requests) == 2


def test_gemini_stream_error_keeps_code_and_reason_without_key(config: AgentConfig) -> None:
    error = {
        "code": 503,
        "status": "UNAVAILABLE",
        "message": "The model is overloaded. key AIzaSyA1234567890abcdefghijklmn",
    }
    broken = [*_text_events("Начало ответа")[:3], {"event_type": "error", "error": error}]
    model, _interactions = _gemini(config, [broken])

    with pytest.raises(ExternalServiceError) as caught:
        for _event in model.stream_turn(
            system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100
        ):
            pass

    details = caught.value.details
    assert details["http_status"] == 503
    assert details["status"] == "UNAVAILABLE"
    assert details["message"] is not None
    assert "overloaded" in str(details["message"])
    assert "AIza" not in str(details["message"])


def test_coach_skips_model_with_exhausted_daily_quota(config: AgentConfig, tmp_path: Any) -> None:
    from app.core.ai_config import ModelLimit, QuotaConfig
    from app.services.model_quota import ModelQuota

    quota = ModelQuota(
        QuotaConfig(
            reset_timezone="America/Los_Angeles",
            state_file="tmp/q.json",
            rpm_max_wait_sec=0,
            models={"gemini-3.5-flash-lite": ModelLimit(rpm=15, rpd=500)},
        ),
        tmp_path / "q.json",
    )
    daily = HttpError(429)
    daily.body = {"error": {"status": "RESOURCE_EXHAUSTED", "message": "limit 500 per day"}}  # type: ignore[attr-defined]
    model, _requests = _gemini(
        config, [daily, _text_events("Ответ запасной")], fallbacks=("gemini-3.1-flash-lite",)
    )
    model.quota = quota

    text, end = _collect(
        model.stream_turn(system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100)
    )

    assert text == "Ответ запасной"
    assert end.model == "gemini-3.1-flash-lite"
    assert quota.is_exhausted("gemini-3.5-flash-lite")
    # Следующий ответ (и после перезапуска API) к исчерпанной модели не идёт.
    again, again_requests = _gemini(
        config, [_text_events("Снова запасная")], fallbacks=("gemini-3.1-flash-lite",)
    )
    again.quota = ModelQuota(quota._config, tmp_path / "q.json")
    _collect(
        again.stream_turn(system="s", history=[UserMessage("?")], tools=[], max_output_tokens=100)
    )
    assert [r["model"] for r in again_requests.requests] == ["gemini-3.1-flash-lite"]
