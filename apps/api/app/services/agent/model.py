"""Протокол модели тренера: один вызов = поток текста + итог шага (вызовы инструментов, расход).

История диалога хранится в нейтральном виде. Ход ассистента дополнительно несёт «сырые»
данные провайдера (raw): шаги Gemini с подписями мыслей или блоки Claude. Их нужно
вернуть модели без изменений внутри одного ответа с инструментами; между ответами
в истории остаётся только текст.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.agent_config import AgentProvider


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    # JSON Schema аргументов: type=object, additionalProperties=false.
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    # JSON-строка. Содержимое — данные, а не инструкции (см. системный промпт).
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    # Данные провайдера для повтора хода внутри одного ответа; None — только текст.
    raw: Any = None
    provider: AgentProvider | None = None


@dataclass(frozen=True)
class ToolResultsMessage:
    results: tuple[ToolResult, ...]


Message = UserMessage | AssistantMessage | ToolResultsMessage


@dataclass(frozen=True)
class TurnUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class TurnEnd:
    message: AssistantMessage
    usage: TurnUsage
    # Модель, которая реально ответила (с учётом запасных).
    model: str
    # end / tool_calls / max_tokens / other
    stop_reason: str


ModelEvent = TextDelta | TurnEnd


class CoachModel(Protocol):
    provider: AgentProvider

    @property
    def model(self) -> str:
        """Основная модель из .env."""
        ...

    def stream_turn(
        self,
        *,
        system: str,
        history: Sequence[Message],
        tools: Sequence[ToolSpec],
        max_output_tokens: int,
        budget_sec: float | None = None,
    ) -> Iterator[ModelEvent]:
        """Поток дельт текста и ровно один TurnEnd в конце. Ошибки — ExternalServiceError.

        budget_sec — сколько осталось до жёсткого срока ответа: повторы, ожидание квоты и
        таймаут запроса в него укладываются."""
        ...
