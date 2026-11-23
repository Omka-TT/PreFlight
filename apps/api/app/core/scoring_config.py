"""Формула PreFlight-балла из config/scoring.yaml (веса не откалиброваны, см. этап 7)."""

import math
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Literal, Self, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CriterionKey = Literal["hook", "pace", "sound", "subtitles", "clarity", "cta"]
SubscoreKey = Literal["hook", "flow", "value", "trend"]
CRITERIA: tuple[CriterionKey, ...] = get_args(CriterionKey)
SUBSCORES: tuple[SubscoreKey, ...] = get_args(SubscoreKey)
# Компонент подоценки, который не является критерием: ориентация и длительность.
FORMAT_COMPONENT = "format"

CurveName = Literal[
    "hook_motion",
    "hook_first_word_sec",
    "hook_loudness_delta_lu",
    "pace_cuts_per_second",
    "pace_words_per_minute",
    "pace_silence_ratio",
    "sound_integrated_lufs",
    "format_duration_sec",
]

WEIGHT_TOLERANCE = 1e-6


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _check_sum(weights: dict[str, float], what: str) -> None:
    total = sum(weights.values())
    if not math.isclose(total, 1.0, abs_tol=WEIGHT_TOLERANCE):
        raise ValueError(f"Сумма весов {what} должна быть 1, сейчас {total:.4f}")
    if any(weight < 0 for weight in weights.values()):
        raise ValueError(f"Веса {what} не могут быть отрицательными")


class Curve(_Strict):
    points: tuple[tuple[float, float], ...] = Field(min_length=2)

    @field_validator("points")
    @classmethod
    def _ascending(cls, points: tuple[tuple[float, float], ...]) -> tuple[tuple[float, float], ...]:
        xs = [x for x, _ in points]
        if xs != sorted(xs) or len(set(xs)) != len(xs):
            raise ValueError("Точки кривой должны идти по возрастанию x без повторов")
        if any(not 0 <= y <= 100 for _, y in points):
            raise ValueError("Баллы на кривой должны быть в пределах 0..100")
        return points

    def __call__(self, value: float) -> float:
        """Кусочно-линейная интерполяция; за краями — значение крайней точки."""
        points = self.points
        if value <= points[0][0]:
            return points[0][1]
        if value >= points[-1][0]:
            return points[-1][1]
        for (x0, y0), (x1, y1) in pairwise(points):
            if x0 <= value <= x1:
                return y0 + (y1 - y0) * (value - x0) / (x1 - x0)
        return points[-1][1]


class Verdict(_Strict):
    high_from: int = Field(ge=0, le=100)
    medium_from: int = Field(ge=0, le=100)
    weak_criterion_below: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.medium_from >= self.high_from:
            raise ValueError("medium_from должен быть меньше high_from")
        return self


class CriterionConfig(_Strict):
    measured_weight: float = Field(ge=0, le=1)


class FormatConfig(_Strict):
    orientation_scores: dict[Literal["vertical", "square", "horizontal"], float]
    orientation_weight: float = Field(ge=0, le=1)
    duration_weight: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _weights(self) -> Self:
        _check_sum({"o": self.orientation_weight, "d": self.duration_weight}, "формата")
        return self


class SoundConfig(_Strict):
    peak_ok_score: float = Field(ge=0, le=100)
    peak_over_limit_score: float = Field(ge=0, le=100)
    no_audio_score: float = Field(ge=0, le=100)


class RulesConfig(_Strict):
    cta_absent_max_score: int = Field(ge=0, le=100)


class AdviceConfig(_Strict):
    max_score: int = Field(ge=0, le=100)
    max_items: int = Field(ge=1)
    cta_tail_sec: float = Field(ge=0)
    quiet_below_lufs: float


class CompareConfig(_Strict):
    """Порог шума при сравнении версий (см. config/scoring.yaml, раздел compare)."""

    noise_criterion: int = Field(ge=0, le=50)
    noise_total: int = Field(ge=0, le=50)
    noise_subscore: int = Field(ge=0, le=50)
    different_model_factor: float = Field(ge=1, le=5)


class AccuracyConfig(_Strict):
    min_videos: int = Field(ge=2, le=100)


class ScoringConfig(_Strict):
    version: str = Field(min_length=1)
    calibrated: bool
    verdict: Verdict
    rules: RulesConfig
    final_weights: dict[SubscoreKey, float]
    subscores: dict[SubscoreKey, dict[str, float]]
    criteria: dict[CriterionKey, CriterionConfig]
    curves: dict[CurveName, Curve]
    measured_components: dict[Literal["hook", "pace", "sound"], dict[str, float]]
    format: FormatConfig
    sound: SoundConfig
    advice: AdviceConfig
    compare: CompareConfig
    accuracy: AccuracyConfig

    @field_validator("curves", mode="before")
    @classmethod
    def _curves_from_lists(cls, raw: object) -> object:
        if isinstance(raw, dict):
            return {
                name: {"points": value} if isinstance(value, list) else value
                for name, value in raw.items()
            }
        return raw

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if set(self.final_weights) != set(SUBSCORES):
            raise ValueError("final_weights должен содержать hook, flow, value, trend")
        _check_sum({str(k): v for k, v in self.final_weights.items()}, "итогового балла")
        if set(self.subscores) != set(SUBSCORES):
            raise ValueError("subscores должен содержать hook, flow, value, trend")
        allowed = {*CRITERIA, FORMAT_COMPONENT}
        for key, weights in self.subscores.items():
            unknown = set(weights) - allowed
            if unknown:
                raise ValueError(f"Неизвестные компоненты подоценки {key}: {sorted(unknown)}")
            _check_sum(weights, f"подоценки {key}")
        if set(self.criteria) != set(CRITERIA):
            raise ValueError("criteria должен содержать все шесть критериев")
        for name, components in self.measured_components.items():
            _check_sum(components, f"измеренной части {name}")
        return self

    def effective_weight(self, component: str) -> float:
        """Вклад критерия (или формата) в итоговый балл через все подоценки."""
        return sum(
            self.final_weights[sub] * weights.get(component, 0.0)
            for sub, weights in self.subscores.items()
        )


def load_scoring_config(config_dir: Path) -> ScoringConfig:
    with (config_dir / "scoring.yaml").open(encoding="utf-8") as file:
        return ScoringConfig.model_validate(yaml.safe_load(file))


@lru_cache
def get_scoring_config() -> ScoringConfig:
    from app.core.config import get_settings

    return load_scoring_config(get_settings().config_dir)
