"""Запросы и ответы API тренера (этап 6)."""

import datetime as dt
import uuid
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

QuickAction = Literal["priorities", "rewrite_hook", "caption", "compare"]
GreetingState = Literal["none", "needed", "pending", "ready"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Пусто — общий чат раздела «Тренер» (без отчёта).
    project_id: uuid.UUID | None = None
    message: str | None = Field(default=None, max_length=2000)
    quick_action: QuickAction | None = None
    # «Исправить с тренером» у совета: id совета из отчёта.
    advice_id: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_-]+$")

    @model_validator(mode="after")
    def _has_content(self) -> Self:
        if not (self.message or "").strip() and self.quick_action is None and not self.advice_id:
            raise ValueError("Пустое сообщение")
        if (self.quick_action or self.advice_id) and self.project_id is None:
            raise ValueError("Быстрые действия доступны только в проекте")
        return self


class GreetingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID


class ChatMessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant", "tool"]
    content: str
    # kind, advice_ids, timecodes (проверенные ссылки), actions (карточки), replaced.
    meta: dict[str, Any]
    created_at: dt.datetime | None


class CoachUsage(BaseModel):
    """Сообщения тренеру в текущем окне: оплаченный период или календарный месяц UTC."""

    used: int
    limit: int
    left: int
    # period — оплаченный период (тариф Creator/Pro), month — календарный месяц UTC (Free).
    window: Literal["month", "period"]
    # Когда лимит обновится: конец периода или начало следующего месяца (UTC).
    resets_at: dt.datetime
    # Лимит выключен переключателем разработки (LIMITS_DISABLED).
    unlimited: bool = False
    conversation_tokens: int
    conversation_limit: int


class ConversationOut(BaseModel):
    items: list[ChatMessageOut]
    usage: CoachUsage
    # Есть ли отчёт без приветствия (needed), пишется ли оно (pending), готово (ready).
    greeting: GreetingState
    has_report: bool


class ActionResultOut(BaseModel):
    id: uuid.UUID
    status: Literal["confirmed", "declined"]
    project_id: uuid.UUID
