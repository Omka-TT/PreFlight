"""Подменная модель тренера и фикстуры (подключены в conftest.py)."""

import datetime as dt
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from app.core.agent_config import AgentConfig, AgentProvider, load_agent_config
from app.core.ai_config import load_ai_config
from app.core.plans import get_plans
from app.main import app
from app.routers.agent import get_coach_deps
from app.services import jobs as jobs_service
from app.services.agent.guard import PromiseFilter
from app.services.agent.loop import CoachDeps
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
)

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
NOW = dt.datetime(2026, 11, 19, 10, 0, tzinfo=dt.UTC)


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(id=f"call-{name}", name=name, arguments=arguments)


@dataclass
class Turn:
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    error: Exception | None = None
    # Ошибка после показанного текста.
    error_after_text: bool = False
    # Шаг упёрся в предел выходных токенов (stop_reason=max_tokens).
    cut: bool = False


@dataclass
class ScriptedModel:
    script: list[Turn]
    provider: AgentProvider = "gemini"
    systems: list[str] = field(default_factory=list)
    histories: list[list[Message]] = field(default_factory=list)
    tools_seen: list[list[str]] = field(default_factory=list)

    @property
    def model(self) -> str:
        return "gemini-3.5-flash-lite"

    def stream_turn(
        self,
        *,
        system: str,
        history: Sequence[Message],
        tools: Sequence[ToolSpec],
        max_output_tokens: int,
        budget_sec: float | None = None,
    ) -> Iterator[ModelEvent]:
        self.systems.append(system)
        self.histories.append(list(history))
        self.tools_seen.append([tool.name for tool in tools])
        turn = self.script.pop(0) if self.script else Turn(text="Готово.")
        if turn.error is not None and not turn.error_after_text:
            raise turn.error
        for index in range(0, len(turn.text), 7):
            yield TextDelta(turn.text[index : index + 7])
        if turn.error is not None:
            raise turn.error
        yield TurnEnd(
            message=AssistantMessage(
                text=turn.text, tool_calls=turn.calls, raw=None, provider="gemini"
            ),
            usage=TurnUsage(input_tokens=1000, output_tokens=100),
            model=self.model,
            stop_reason="tool_calls" if turn.calls else ("max_tokens" if turn.cut else "end"),
        )

    def tool_results(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for history in self.histories:
            for message in history:
                if isinstance(message, ToolResultsMessage):
                    for result in message.results:
                        results.append({"name": result.name, **json.loads(result.content)})
        return results


@pytest.fixture
def agent_config() -> AgentConfig:
    return load_agent_config(REPO_CONFIG_DIR)


def _deps(model: ScriptedModel, config: AgentConfig) -> CoachDeps:
    patterns = (*load_ai_config(REPO_CONFIG_DIR).forbidden_phrases, *config.forbidden_phrases)
    return CoachDeps(
        model=model,
        config=config,
        plans=get_plans(),
        promise_filter=PromiseFilter(patterns),
        now=lambda: NOW,
    )


@pytest.fixture
def use_model(agent_config: AgentConfig) -> Iterator[Any]:
    def _install(*turns: Turn, model: ScriptedModel | None = None) -> ScriptedModel:
        if model is None:
            model = ScriptedModel(list(turns))
        app.dependency_overrides[get_coach_deps] = lambda: _deps(model, agent_config)
        return model

    # Те же часы, что у тренера: карточки создаются и подтверждаются в одном «времени»,
    # иначе результат зависел бы от того, когда запущены тесты.
    app.dependency_overrides[jobs_service.get_clock] = lambda: lambda: NOW
    yield _install
    app.dependency_overrides.pop(get_coach_deps, None)
    app.dependency_overrides.pop(jobs_service.get_clock, None)
