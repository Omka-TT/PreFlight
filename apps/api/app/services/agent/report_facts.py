"""Факты отчёта для проверки ответа тренера: советы, порядок, громкость, числа, источники.

Всё берётся из сохранённого отчёта, а не из слов модели: секунда совета — evidence_sec,
порядок — report_priorities, метка источника — поле source/label отчёта.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from app.schemas.review import CriterionReport, ReviewReport

MEASURED = "измерено"
ESTIMATED = "измерено приблизительно"
AI = "по оценке ИИ"
# Метки отчёта → как они пишутся в ответе тренера.
REPORT_LABELS = {
    "измерено": MEASURED,
    "оценка": ESTIMATED,
    "по оценке ИИ": AI,
    "измерено + по оценке ИИ": "по измерениям и оценке ИИ",
}
LOUDNESS_ADVICE = "measured-loudness"

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
# Число не внутри слова («NFS2»), знак не важен.
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?(?![\w])|(?<=×)\d+|\d+(?=×)|\d+(?=%)")


def normal_number(value: str) -> str:
    """«23,90» и «23.9» — одно число."""
    return f"{float(value.replace(',', '.')):g}"


def numbers_in(text: str) -> set[str]:
    return {normal_number(match.group(0)) for match in NUMBER.finditer(_UUID.sub(" ", text))}


@dataclass(frozen=True)
class SourcedValue:
    """Число отчёта, по чему его узнать в тексте и откуда оно."""

    numbers: frozenset[str]
    # Начала слов названия («громк», «хук») и единицы («LUFS»).
    stems: tuple[str, ...]
    units: tuple[str, ...]
    label: str
    # Составное значение (1080×1920): достаточно всех чисел без названия.
    compound: bool = False


@dataclass(frozen=True)
class ReportFacts:
    """Один отчёт. Два разных отчёта в ответе — факты не применяются (guard.KnownRefs)."""

    evidence: dict[str, float] = field(default_factory=dict)
    priority: tuple[str, ...] = ()
    strong: tuple[str, ...] = ()
    loudness_text: str | None = None
    advice_texts: dict[str, str] = field(default_factory=dict)
    advice_titles: dict[str, str] = field(default_factory=dict)


def _stems(title: str) -> tuple[str, ...]:
    return tuple(word[:5].lower() for word in re.findall(r"[А-Яа-яЁёA-Za-zҢңӨөҮү]{3,}", title))


def _units(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"LUFS|dBTP|LU\b|слов/мин|words/min|%", value))


def sourced_values(parsed: ReviewReport) -> list[SourcedValue]:
    values: list[SourcedValue] = []
    for measured in parsed.measured:
        numbers = frozenset(numbers_in(measured.value))
        if numbers:
            values.append(
                SourcedValue(
                    numbers=numbers,
                    stems=_stems(measured.title),
                    units=_units(measured.value),
                    label=REPORT_LABELS[measured.label],
                    compound="×" in measured.value,
                )
            )
    for observation in parsed.observations:
        numbers = frozenset(numbers_in(observation.value))
        if numbers:
            values.append(SourcedValue(numbers, _stems(observation.title), (), AI))
    for criterion in parsed.criteria:
        values.append(
            SourcedValue(
                frozenset({str(criterion.score)}),
                _stems(criterion.title),
                (),
                REPORT_LABELS[criterion.source],
            )
        )
    return values


def report_numbers(parsed: ReviewReport) -> set[str]:
    """Все числа, которые есть в отчёте (тренер может называть только их)."""
    texts: list[str] = [str(parsed.score), "100"]
    texts += [f"{item.title} {item.value}" for item in parsed.measured]
    texts += [f"{item.title} {item.value}" for item in parsed.observations]
    texts += [str(item.score) for item in parsed.subscores]
    for criterion in parsed.criteria:
        texts += [str(criterion.score), criterion.reason, criterion.fix]
        if criterion.evidence_sec is not None:
            texts.append(str(criterion.evidence_sec))
    for advice in parsed.advice:
        texts.append(advice.text)
        if advice.evidence_sec is not None:
            texts.append(str(advice.evidence_sec))
    if parsed.main_weakness is not None:
        texts.append(parsed.main_weakness.text)
    return set().union(*(numbers_in(text) for text in texts))


def strong_criteria(parsed: ReviewReport, threshold: int) -> list[CriterionReport]:
    """Сильные стороны: балл от порога и нет совета по этому критерию. Звук не сильная
    сторона, пока в отчёте есть совет про громкость (у него критерий sound)."""
    advised = {item.criterion for item in parsed.advice}
    return [c for c in parsed.criteria if c.score >= threshold and c.key not in advised]


def build_facts(
    parsed: ReviewReport, priorities: list[dict[str, Any]], threshold: int
) -> ReportFacts:
    loudness = next((item.text for item in parsed.advice if item.id == LOUDNESS_ADVICE), None)
    return ReportFacts(
        evidence={
            item.id: item.evidence_sec for item in parsed.advice if item.evidence_sec is not None
        },
        priority=tuple(str(item["advice_id"]) for item in priorities),
        strong=tuple(c.title.lower() for c in strong_criteria(parsed, threshold)),
        loudness_text=loudness,
        advice_texts={item.id: item.text for item in parsed.advice},
        advice_titles={item.id: item.title for item in parsed.advice},
    )
