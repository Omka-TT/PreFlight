"""Защитные проверки ответа тренера: обещания результата, ссылки на отчёт, очистка данных."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.services.agent.labels import SourceIndex

# Управляющие символы (кроме перевода строки и табуляции) и «невидимые» символы
# направления текста: ими прячут инструкции в названиях и речи.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
ADVICE_REF = re.compile(r"\[совет:([a-z0-9_-]{1,40})\]")
TIMECODE = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d)(?![\d:])")
TIMECODE_TOLERANCE_SEC = 1.0


def clean_text(value: str, max_chars: int) -> str:
    """Строка из пользовательских данных: без управляющих символов, с ограничением длины."""
    cleaned = _CONTROL.sub("", value)
    return cleaned if len(cleaned) <= max_chars else cleaned[: max_chars - 1] + "…"


def clean_data(value: Any, max_chars: int = 2000) -> Any:
    if isinstance(value, str):
        return clean_text(value, max_chars)
    if isinstance(value, list):
        return [clean_data(item, max_chars) for item in value]
    if isinstance(value, dict):
        return {str(key): clean_data(item, max_chars) for key, item in value.items()}
    return value


class PromiseFilter:
    def __init__(self, patterns: Iterable[str]) -> None:
        self._compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]

    def violates(self, text: str) -> bool:
        return any(regex.search(text) for regex in self._compiled)


@dataclass
class KnownRefs:
    """Что тренер может упоминать: id советов, секунды из отчёта и речи, длина ролика."""

    advice_ids: set[str] = field(default_factory=set)
    seconds: set[float] = field(default_factory=set)
    duration_sec: float | None = None
    # Числа отчёта и их метки источника: метки в ответе сверяются кодом (labels.py).
    sources: SourceIndex = field(default_factory=SourceIndex)

    def merge(self, other: "KnownRefs") -> None:
        self.advice_ids |= other.advice_ids
        self.seconds |= other.seconds
        self.sources.merge(other.sources)
        if other.duration_sec is not None:
            self.duration_sec = max(self.duration_sec or 0.0, other.duration_sec)

    def knows_second(self, seconds: float) -> bool:
        if self.duration_sec is not None and seconds > self.duration_sec + TIMECODE_TOLERANCE_SEC:
            return False
        return any(abs(seconds - known) <= TIMECODE_TOLERANCE_SEC for known in self.seconds)


@dataclass
class CheckedLinks:
    text: str
    advice_ids: list[str]
    timecodes: list[float]
    unverified: int


def check_links(text: str, refs: KnownRefs) -> CheckedLinks:
    """Неизвестные [совет:…] убираются из текста; тайм-коды без опоры остаются текстом.

    Фронтенд делает кликабельными только тайм-коды и советы из возвращённых списков.
    """
    unverified = 0
    advice: list[str] = []

    def replace_advice(match: re.Match[str]) -> str:
        nonlocal unverified
        advice_id = match.group(1)
        if advice_id in refs.advice_ids:
            if advice_id not in advice:
                advice.append(advice_id)
            return match.group(0)
        unverified += 1
        return ""

    cleaned = ADVICE_REF.sub(replace_advice, text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    timecodes: list[float] = []
    for match in TIMECODE.finditer(cleaned):
        seconds = float(int(match.group(1)) * 60 + int(match.group(2)))
        if refs.knows_second(seconds):
            if seconds not in timecodes:
                timecodes.append(seconds)
        else:
            unverified += 1
    return CheckedLinks(
        text=cleaned, advice_ids=advice, timecodes=sorted(timecodes), unverified=unverified
    )
