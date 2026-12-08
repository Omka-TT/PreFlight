"""Параметры ИИ-тренера из config/agent.yaml."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

AgentProvider = Literal["gemini", "anthropic"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentLimits(_Strict):
    max_steps: int = Field(ge=1, le=10)
    max_output_tokens: int = Field(ge=64, le=8192)
    max_input_tokens_per_answer: int = Field(ge=1000)
    max_tokens_per_conversation: int = Field(ge=1000)
    history_messages: int = Field(ge=2, le=100)
    message_max_chars: int = Field(ge=100, le=8000)
    transcript_excerpt_max_sec: float = Field(gt=0, le=180)
    history_reports_max: int = Field(ge=1, le=50)
    # Жёсткий срок одного ответа целиком (все шаги, повторы и переписывание).
    answer_deadline_sec: float = Field(gt=0, le=600)


class ActionsConfig(_Strict):
    ttl_minutes: float = Field(gt=0, le=1440)


class RequestsConfig(_Strict):
    request_timeout_sec: float = Field(gt=0)
    retry_delays_sec: tuple[float, ...]
    total_time_budget_sec: float = Field(gt=0)


ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class GeminiAgentConfig(_Strict):
    api_version: str
    thinking_level: ThinkingLevel
    # Модели, у которых нет уровня thinking_level (gemini-3.8-flash не знает minimal).
    thinking_level_overrides: dict[str, ThinkingLevel] = Field(default_factory=dict)

    def thinking_level_for(self, model: str) -> ThinkingLevel:
        return self.thinking_level_overrides.get(model, self.thinking_level)


class ModelPrice(_Strict):
    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float | None = Field(default=None, ge=0)
    cache_write: float | None = Field(default=None, ge=0)


class AgentConfig(_Strict):
    limits: AgentLimits
    actions: ActionsConfig
    requests: RequestsConfig
    gemini: GeminiAgentConfig
    prices: dict[str, ModelPrice]
    forbidden_phrases: tuple[str, ...]
    # Глаголы, с которых шаг в ответе начинаться не должен: шаг без действия.
    forbidden_step_verbs: tuple[str, ...] = Field(min_length=1)

    @field_validator("forbidden_phrases")
    @classmethod
    def _patterns_compile(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in patterns:
            re.compile(pattern)
        return patterns


def load_agent_config(config_dir: Path) -> AgentConfig:
    with (config_dir / "agent.yaml").open(encoding="utf-8") as file:
        return AgentConfig.model_validate(yaml.safe_load(file))


@lru_cache
def get_agent_config() -> AgentConfig:
    from app.core.config import get_settings

    return load_agent_config(get_settings().config_dir)
