"""Метки источника в ответе тренера сверяются с отчётом кодом, а не доверяются модели.

В отчёте у каждого числа своя метка: «измерено» (посчитал код), «оценка» (код, но
приблизительно: склейки и длина плана) и «по оценке ИИ». Тренер пишет метку один раз
в конце абзаца (промпт, правило 3). Здесь для каждого абзаца берутся числа, которые есть
в отчёте; если все они из одного источника, а метка в абзаце другая, метка заменяется
правильной. Абзац с числами из разных источников не трогается (число случаев — в лог).

Там же дешёвая чистка опечаток: пробел перед знаком препинания убирается, а пары глаголов
«перезапиши или дополнить» (повелительное наклонение с инфинитивом) отмечаются в meta
ответа без перегенерации — проверка по словарю pymorphy3, если он установлен.
"""

import re
from dataclasses import dataclass, field
from typing import Any

MEASURED = "измерено"
ESTIMATED = "измерено приблизительно"
AI = "по оценке ИИ"
# Метки отчёта → как их пишет тренер.
REPORT_LABELS = {"измерено": MEASURED, "оценка": ESTIMATED, "по оценке ИИ": AI}

_LABEL = re.compile(r"измерено приблизительно|по оценке ИИ|измерено", re.IGNORECASE)
_TIMECODE = re.compile(r"(?<![\d:])\d{1,2}:[0-5]\d(?![\d:])")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_SPACE_BEFORE_PUNCT = re.compile(r"(?<=[^\s\d])[ \t]+([.,!?;:])(?=\s|$)")
_VERB_PAIR = re.compile(r"\b([а-яё]{4,})\s+(или|и)\s+([а-яё]{4,})\b", re.IGNORECASE)


def _number(value: str) -> str:
    return value.replace(",", ".")


@dataclass
class SourceIndex:
    """Числа отчёта и их метки (одно число может встречаться в нескольких местах)."""

    labels: dict[str, set[str]] = field(default_factory=dict)

    def add(self, text: str, label: str) -> None:
        canonical = REPORT_LABELS.get(label)
        if canonical is None:
            return
        for match in _NUMBER.finditer(text):
            self.labels.setdefault(_number(match.group(0)), set()).add(canonical)

    def merge(self, other: "SourceIndex") -> None:
        for number, labels in other.labels.items():
            self.labels.setdefault(number, set()).update(labels)


def index_report(report: dict[str, Any]) -> SourceIndex:
    """Индекс по ответу get_report: измерения, наблюдения и баллы критериев."""
    index = SourceIndex()
    for item in report.get("measured") or []:
        index.add(str(item.get("value", "")), str(item.get("report_label", item.get("source"))))
    for item in report.get("observations") or []:
        index.add(str(item.get("value", "")), AI)
    for item in report.get("criteria") or []:
        # «измерено + по оценке ИИ» — смешанный источник: такой балл не сверяем.
        index.add(str(item.get("score", "")), str(item.get("source", "")))
    return index


@dataclass
class LabelCheck:
    text: str
    fixed: int = 0
    mixed: int = 0


def fix_source_labels(text: str, index: SourceIndex) -> LabelCheck:
    if not index.labels:
        return LabelCheck(text)
    result = LabelCheck(text="")
    paragraphs = re.split(r"(\n+)", text)
    for position, paragraph in enumerate(paragraphs):
        if position % 2 == 1 or not _LABEL.search(paragraph):
            result.text += paragraph
            continue
        numbers = _NUMBER.findall(_TIMECODE.sub(" ", _LABEL.sub(" ", paragraph)))
        sources: set[str] = set()
        for number in numbers:
            sources |= index.labels.get(_number(number), set())
        if len(sources) > 1:
            result.mixed += 1
        if len(sources) != 1:
            result.text += paragraph
            continue
        (right,) = sources

        def replace(match: re.Match[str], right: str = right) -> str:
            if match.group(0).lower() == right.lower():
                return match.group(0)
            result.fixed += 1
            return right

        result.text += _LABEL.sub(replace, paragraph)
    return result


def tidy_punctuation(text: str) -> str:
    """«пример .» → «пример.»; тайм-коды и числа не трогаются."""
    return _SPACE_BEFORE_PUNCT.sub(r"\1", text)


def verb_mismatches(text: str, morph: Any) -> list[str]:
    """Пары «повелительное + инфинитив» через «и»/«или»: «перезапиши или дополнить»."""
    if morph is None:
        return []
    found: list[str] = []
    for match in _VERB_PAIR.finditer(text):
        first, second = match.group(1).lower(), match.group(3).lower()
        moods = []
        for word in (first, second):
            tags = {str(parse.tag.POS) + "|" + str(parse.tag.mood) for parse in morph.parse(word)}
            if any(tag.startswith("VERB|impr") for tag in tags):
                moods.append("impr")
            elif any(tag.startswith("INFN") for tag in tags):
                moods.append("infn")
            else:
                moods.append("other")
        if set(moods) == {"impr", "infn"}:
            found.append(match.group(0).lower())
    return found
